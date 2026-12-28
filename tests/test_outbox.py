"""The app's edits on their way to Notion (phase 2.3): idempotency, Undo before
and after the push, and each conflict rule."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from core import mirror, outbox
from core.notion import NotionError, normalize_id

DINING = normalize_id("1" * 32)
CAREER = normalize_id("2" * 32)
PAGE = normalize_id("a" * 32)
ROLE = normalize_id("b" * 32)
TYPES = {"Name": "title", "Notes": "rich_text", "Status": "select", "Starred": "checkbox",
         "Rating": "rollup"}


def notion_props(name, notes="", status=None, starred=False):
    return {"Name": {"type": "title", "title": [{"plain_text": name}]},
            "Notes": {"type": "rich_text", "rich_text": [{"plain_text": notes}] if notes else []},
            "Status": {"type": "select", "select": {"name": status} if status else None},
            "Starred": {"type": "checkbox", "checkbox": starred},
            "Rating": {"type": "rollup", "rollup": {}}}


class FakeNotion:
    """Holds pages in Notion's own shapes and applies PATCHes as Notion does."""

    def __init__(self):
        self.pages = {}
        self.patches = []
        self.fail = 0

    def add(self, pid, source, **values):
        self.pages[pid] = {"object": "page", "id": pid, "in_trash": False,
                           "last_edited_time": "2026-10-22T10:00:00.000Z",
                           "parent": {"type": "data_source_id", "data_source_id": source},
                           "properties": notion_props(**values)}

    def edit_in_notion(self, pid, prop, value):
        """The owner typing in Notion."""
        current = self.pages[pid]["properties"]
        values = {"name": current["Name"]["title"][0]["plain_text"],
                  "notes": "".join(t["plain_text"] for t in current["Notes"]["rich_text"]),
                  "status": (current["Status"]["select"] or {}).get("name"),
                  "starred": current["Starred"]["checkbox"]}
        values[prop] = value
        self.pages[pid]["properties"] = notion_props(**values)
        self.pages[pid]["last_edited_time"] = "2026-10-22T11:00:00.000Z"

    def query(self, data_source_id, filter=None):
        return iter([p for p in self.pages.values() if p["parent"]["data_source_id"] == data_source_id
                     and not p["in_trash"]])

    def data_source(self, data_source_id):
        return {"properties": {k: {"type": v} for k, v in TYPES.items()}}

    def page(self, page_id):
        if self.fail:
            self.fail -= 1
            raise NotionError("Notion is having a moment", 502)
        return self.pages[page_id]

    def update_page(self, page_id, properties=None, in_trash=None):
        self.patches.append({"page": page_id, "properties": properties, "in_trash": in_trash})
        page = self.pages[page_id]
        for name, payload in (properties or {}).items():
            kind = TYPES[name]
            if kind == "title":
                payload = {"title": [{"plain_text": t["text"]["content"]} for t in payload["title"]]}
            if kind == "rich_text":
                payload = {"rich_text": [{"plain_text": t["text"]["content"]} for t in payload["rich_text"]]}
            page["properties"][name] = {"type": kind, **payload}
        if in_trash is not None:
            page["in_trash"] = in_trash
        page["last_edited_time"] = "2026-10-22T12:00:00.000Z"
        return page


class Clock:
    def __init__(self):
        self.at = datetime(2026, 10, 22, 20, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.at

    def wait(self, seconds):
        self.at += timedelta(seconds=seconds)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
    clock = Clock()
    monkeypatch.setattr(mirror, "now", clock)
    notion = FakeNotion()
    notion.add(PAGE, DINING, name="Contramar", notes="Tuna tostadas", status="Want to go")
    notion.add(ROLE, CAREER, name="Principal Architect", notes="Confirmed by the owner")
    mirror.sweep(notion, DINING, "dining / Restaurants")
    mirror.sweep(notion, CAREER, "career / Roles")
    return notion, clock


def shown(page_id):
    row = [r for r in mirror.since(0)["rows"] if r["page_id"] == page_id][-1]
    return row


def edit(key, patch, page=PAGE):
    return outbox.mutate(key, page, patch)


class TestMutate:
    def test_an_edit_shows_at_once_and_waits_for_the_undo_window(self, world):
        notion, clock = world
        out = edit("k1", {"Notes": "Go early"})
        assert out["entry"]["status"] == "pending" and out["seq"]
        assert shown(PAGE)["props"]["Notes"] == "Go early"
        assert outbox.push_due(notion)["pushed"] == 0
        assert notion.patches == []
        clock.wait(outbox.UNDO_SECONDS)
        assert outbox.push_due(notion)["pushed"] == 1
        assert notion.patches == [{"page": PAGE, "in_trash": None, "properties": {
            "Notes": {"rich_text": [{"type": "text", "text": {"content": "Go early"}}]}}}]

    def test_the_same_key_twice_is_one_edit(self, world):
        notion, clock = world
        first = edit("same", {"Notes": "Go early"})
        again = edit("same", {"Notes": "Go early"})
        assert again["repeat"] is True and again["entry"]["id"] == first["entry"]["id"]
        clock.wait(outbox.UNDO_SECONDS)
        outbox.push_due(notion)
        assert len(notion.patches) == 1

    def test_only_the_edited_property_is_sent(self, world):
        notion, clock = world
        edit("k1", {"Status": "Been"})
        clock.wait(outbox.UNDO_SECONDS)
        outbox.push_due(notion)
        assert list(notion.patches[0]["properties"]) == ["Status"]

    @pytest.mark.parametrize("patch,status", [
        ({"Nope": "x"}, 422),
        ({"Rating": 5}, 422),
        ({}, 422),
        ({"in_trash": "yes"}, 422),
    ])
    def test_edits_it_cannot_send_are_refused_up_front(self, world, patch, status):
        with pytest.raises(outbox.MutationError) as caught:
            edit("bad", patch)
        assert caught.value.status == status

    def test_an_unknown_page_is_a_404(self, world):
        with pytest.raises(outbox.MutationError) as caught:
            outbox.mutate("k", normalize_id("f" * 32), {"Notes": "x"})
        assert caught.value.status == 404

    def test_a_poll_during_the_undo_window_does_not_put_the_old_value_back(self, world):
        notion, clock = world
        edit("k1", {"Notes": "Go early"})
        notion.edit_in_notion(PAGE, "status", "Booked")       # some other property
        mirror.sweep(notion, DINING)
        props = shown(PAGE)["props"]
        assert props["Notes"] == "Go early" and props["Status"] == "Booked"


class TestUndo:
    def test_before_the_push_it_is_canceled_and_never_sent(self, world):
        notion, clock = world
        out = edit("k1", {"Notes": "Go early"})
        assert outbox.undo(out["entry"]["id"])["undone"] == "cancelled"
        assert shown(PAGE)["props"]["Notes"] == "Tuna tostadas"
        clock.wait(60)
        outbox.push_due(notion)
        assert notion.patches == []

    def test_undoing_one_edit_keeps_another_unsent_one(self, world):
        notion, clock = world
        first = edit("k1", {"Notes": "Go early"})
        edit("k2", {"Status": "Booked"})
        outbox.undo(first["entry"]["id"])
        props = shown(PAGE)["props"]
        assert props["Notes"] == "Tuna tostadas" and props["Status"] == "Booked"

    def test_after_the_push_the_old_value_is_sent_back(self, world):
        notion, clock = world
        out = edit("k1", {"Notes": "Go early"})
        clock.wait(outbox.UNDO_SECONDS)
        outbox.push_due(notion)
        back = outbox.undo(out["entry"]["id"])
        assert back["undone"] == "reversed"
        assert shown(PAGE)["props"]["Notes"] == "Tuna tostadas"
        outbox.push_due(notion)                               # the inverse goes at once
        assert notion.patches[-1]["properties"]["Notes"]["rich_text"][0]["text"]["content"] == "Tuna tostadas"
        with pytest.raises(outbox.MutationError):
            outbox.undo(out["entry"]["id"])                   # once is enough

    def test_a_delete_is_undone_by_taking_it_out_of_the_trash(self, world):
        notion, clock = world
        out = edit("del", {"in_trash": True})
        assert shown(PAGE)["deleted"] is True
        clock.wait(outbox.UNDO_SECONDS)
        outbox.push_due(notion)
        assert notion.pages[PAGE]["in_trash"] is True
        outbox.undo(out["entry"]["id"])
        assert shown(PAGE)["deleted"] is False
        outbox.push_due(notion)
        assert notion.patches[-1]["in_trash"] is False and notion.pages[PAGE]["in_trash"] is False


    def test_a_delete_not_sent_yet_is_undone_too(self, world):
        notion, clock = world
        out = edit("del", {"in_trash": True})
        assert outbox.undo(out["entry"]["id"])["undone"] == "cancelled"
        assert shown(PAGE)["deleted"] is False
        clock.wait(outbox.UNDO_SECONDS)
        outbox.push_due(notion)
        assert notion.patches == []

class TestConflicts:
    def test_career_notion_wins(self, world):
        notion, clock = world
        edit("k1", {"Notes": "Edited in the app"}, page=ROLE)
        notion.edit_in_notion(ROLE, "notes", "Edited in Notion")
        clock.wait(outbox.UNDO_SECONDS)
        outbox.push_due(notion)
        assert notion.patches == []
        assert shown(ROLE)["props"]["Notes"] == "Edited in Notion"
        assert outbox.open_conflicts() == []                  # settled by rule, nothing to ask

    def test_ephemeral_wins_against_a_real_change(self, world, monkeypatch):
        notion, clock = world
        monkeypatch.setattr(outbox, "EPHEMERAL", (("dining /", "Status"),))
        edit("k1", {"Status": "Been"})
        notion.edit_in_notion(PAGE, "status", "Booked")
        clock.wait(outbox.UNDO_SECONDS)
        assert outbox.push_due(notion)["pushed"] == 1
        assert notion.pages[PAGE]["properties"]["Status"]["select"]["name"] == "Been"

    def test_anything_else_asks_the_owner_and_sends_neither(self, world):
        notion, clock = world
        edit("k1", {"Status": "Been"})
        notion.edit_in_notion(PAGE, "status", "Booked")
        clock.wait(outbox.UNDO_SECONDS)
        assert outbox.push_due(notion)["conflicts"] == 1
        assert notion.patches == []
        waiting = outbox.open_conflicts()
        assert [(c["property"], c["ours"], c["theirs"], c["source"]) for c in waiting] == [
            ("Status", "Been", "Booked", "dining / Restaurants")]
        assert shown(PAGE)["props"]["Status"] == "Booked"     # Notion's value until he picks

    def test_choosing_ours_sends_it(self, world):
        notion, clock = world
        edit("k1", {"Status": "Been"})
        notion.edit_in_notion(PAGE, "status", "Booked")
        clock.wait(outbox.UNDO_SECONDS)
        outbox.push_due(notion)
        conflict = outbox.open_conflicts()[0]
        outbox.resolve(conflict["id"], "ours")
        clock.wait(outbox.UNDO_SECONDS)
        outbox.push_due(notion)
        assert notion.pages[PAGE]["properties"]["Status"]["select"]["name"] == "Been"
        assert outbox.open_conflicts() == []

    def test_choosing_theirs_sends_nothing(self, world):
        notion, clock = world
        edit("k1", {"Status": "Been"})
        notion.edit_in_notion(PAGE, "status", "Booked")
        clock.wait(outbox.UNDO_SECONDS)
        outbox.push_due(notion)
        outbox.resolve(outbox.open_conflicts()[0]["id"], "theirs")
        clock.wait(60)
        outbox.push_due(notion)
        assert notion.patches == [] and outbox.open_conflicts() == []

    def test_notion_changing_a_different_property_is_no_conflict(self, world):
        notion, clock = world
        edit("k1", {"Notes": "Go early"})
        notion.edit_in_notion(PAGE, "status", "Booked")
        clock.wait(outbox.UNDO_SECONDS)
        assert outbox.push_due(notion)["pushed"] == 1
        props = shown(PAGE)["props"]
        assert props["Notes"] == "Go early" and props["Status"] == "Booked"

    def test_notion_already_holding_our_value_is_no_conflict(self, world):
        notion, clock = world
        edit("k1", {"Status": "Booked"})
        notion.edit_in_notion(PAGE, "status", "Booked")
        clock.wait(outbox.UNDO_SECONDS)
        assert outbox.push_due(notion)["pushed"] == 1
        assert outbox.open_conflicts() == []


class TestFailures:
    def test_a_failed_push_is_retried_later_and_then_given_up(self, world):
        notion, clock = world
        edit("k1", {"Notes": "Go early"})
        notion.fail = 100
        for _ in range(outbox.MAX_ATTEMPTS - 1):
            clock.wait(3600)
            assert outbox.push_due(notion)["retrying"] == 1
        clock.wait(3600)
        assert outbox.push_due(notion)["failed"] == 1
        # The edit is not going: the app shows Notion's value again.
        assert shown(PAGE)["props"]["Notes"] == "Tuna tostadas"

    def test_a_retry_waits(self, world):
        notion, clock = world
        edit("k1", {"Notes": "Go early"})
        notion.fail = 1
        clock.wait(outbox.UNDO_SECONDS)
        assert outbox.push_due(notion)["retrying"] == 1
        assert outbox.push_due(notion) == {"pushed": 0, "conflicts": 0, "retrying": 0, "failed": 0}
        clock.wait(60)
        assert outbox.push_due(notion)["pushed"] == 1


class TestNeedsYouActions:
    def fail(self, notion, clock):
        edit("k1", {"Notes": "Go early"})
        notion.fail = 100
        for _ in range(outbox.MAX_ATTEMPTS):
            clock.wait(3600)
            outbox.push_due(notion)
        conn = mirror.connect()
        entry = conn.execute("SELECT id, status FROM outbox").fetchone()
        conn.close()
        assert entry["status"] == "failed"
        return entry["id"]

    def test_retry_sends_a_failed_edit_again(self, world):
        notion, clock = world
        entry = self.fail(notion, clock)
        notion.fail = 0
        outbox.retry(entry)
        assert shown(PAGE)["props"]["Notes"] == "Go early"      # shown again while it goes
        assert outbox.push_due(notion)["pushed"] == 1
        assert notion.pages[PAGE]["properties"]["Notes"]["rich_text"][0]["plain_text"] == "Go early"

    def test_drop_gives_it_up(self, world):
        notion, clock = world
        entry = self.fail(notion, clock)
        assert outbox.drop(entry) == {"dropped": entry}
        with pytest.raises(outbox.MutationError):
            outbox.retry(entry)
        with pytest.raises(outbox.MutationError):
            outbox.drop(entry)


class TestFromTheReview:
    def test_undo_never_sends_a_property_notion_kept(self, world):
        """Career: Notes changed in Notion meanwhile, so the app's Notes was
        dropped; Status went. Undo puts Status back and leaves Notes alone."""
        notion, clock = world
        out = edit("k1", {"Notes": "From the app", "Status": "Current"}, page=ROLE)
        notion.edit_in_notion(ROLE, "notes", "Typed in Notion")
        clock.wait(outbox.UNDO_SECONDS)
        outbox.push_due(notion)
        outbox.undo(out["entry"]["id"])
        outbox.push_due(notion)
        last = notion.patches[-1]["properties"]
        assert list(last) == ["Status"]
        assert notion.pages[ROLE]["properties"]["Notes"]["rich_text"][0]["plain_text"] == "Typed in Notion"

    def test_undo_with_nothing_sent_says_so(self, world):
        notion, clock = world
        out = edit("k1", {"Notes": "From the app"}, page=ROLE)
        notion.edit_in_notion(ROLE, "notes", "Typed in Notion")
        clock.wait(outbox.UNDO_SECONDS)
        outbox.push_due(notion)
        with pytest.raises(outbox.MutationError) as caught:
            outbox.undo(out["entry"]["id"])
        assert caught.value.status == 409

    def test_a_property_renamed_in_notion_fails_at_once_and_blocks_nothing(self, world):
        notion, clock = world
        edit("k1", {"Notes": "Go early"})
        edit("k2", {"Status": "Booked"})
        conn = mirror.connect()
        with conn:
            types = {k: v for k, v in TYPES.items() if k != "Notes"}
            mirror.save_schema(conn, DINING, {"properties": {k: {"type": v} for k, v in types.items()}})
        conn.close()
        clock.wait(outbox.UNDO_SECONDS)
        assert outbox.push_due(notion) == {"pushed": 1, "conflicts": 0, "retrying": 0, "failed": 1}
        assert notion.pages[PAGE]["properties"]["Status"]["select"]["name"] == "Booked"
        # Given up on, so Needs you can offer it, not tried again on every pass.
        assert outbox.push_due(notion) == {"pushed": 0, "conflicts": 0, "retrying": 0, "failed": 0}
        conn = mirror.connect()
        kept = {json.loads(r["patch_json"]).popitem()[0]: r["status"] for r in conn.execute("SELECT * FROM outbox")}
        conn.close()
        assert kept["Notes"] == "failed"


def test_times_carry_their_milliseconds():
    from datetime import datetime, timezone
    assert mirror.iso(datetime(2026, 10, 22, 13, 0, 0, 456789, tzinfo=timezone.utc)) == "2026-10-22T13:00:00.456Z"
