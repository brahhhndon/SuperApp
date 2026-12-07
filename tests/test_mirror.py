"""The mirror (phase 2.2): sweep, poll, webhook hints, and what a device reads."""

import json

import pytest

from core import mirror
from core.notion import NotionError, normalize_id

DS = normalize_id("11111111111111111111111111111111")
OTHER = normalize_id("22222222222222222222222222222222")


def page(pid, name, edited="2026-10-22T10:00:00.000Z", source=DS, trashed=False):
    return {"object": "page", "id": pid, "last_edited_time": edited, "in_trash": trashed,
            "parent": {"type": "data_source_id", "data_source_id": source},
            "properties": {"Name": {"type": "title", "title": [{"plain_text": name}]}}}


class FakeNotion:
    def __init__(self, pages=None):
        self.pages = {p["id"]: p for p in (pages or [])}
        self.filters = []
        self.missing = set()

    def query(self, data_source_id, filter=None):
        self.filters.append(filter)
        rows = [p for p in self.pages.values() if p["parent"]["data_source_id"] == data_source_id
                and not p["in_trash"]]
        if filter:
            since = filter["last_edited_time"]["on_or_after"]
            rows = [p for p in rows if p["last_edited_time"] >= since]
        return iter(rows)

    def page(self, page_id):
        if page_id in self.missing:
            raise NotionError("gone", 404)
        return self.pages[page_id]


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))


def ids(n):
    return normalize_id("{:032x}".format(n))


def test_a_first_poll_sweeps_and_every_row_gets_a_change_number():
    notion = FakeNotion([page(ids(1), "Contramar"), page(ids(2), "Rosetta")])
    out = mirror.poll(notion, DS, "trip / Places")
    assert out["swept"] == 1 and out["changed"] == 2
    got = mirror.since(0)
    assert [r["props"]["Name"] for r in got["rows"]] == ["Contramar", "Rosetta"]
    assert got["latest"] == got["next"] == 2
    assert mirror.status()[0]["label"] == "trip / Places"


def test_reading_unchanged_rows_again_costs_no_change_number():
    notion = FakeNotion([page(ids(1), "Contramar")])
    mirror.sweep(notion, DS)
    assert mirror.sweep(notion, DS)["changed"] == 0
    assert mirror.since(0)["latest"] == 1


def test_the_poll_asks_from_a_minute_before_the_newest_edit():
    notion = FakeNotion([page(ids(1), "Contramar", edited="2026-10-22T10:00:00.000Z")])
    mirror.sweep(notion, DS)
    notion.pages[ids(2)] = page(ids(2), "Lardo", edited="2026-10-22T10:05:00.000Z")
    out = mirror.poll(notion, DS)
    assert notion.filters[-1] == {"timestamp": "last_edited_time",
                                  "last_edited_time": {"on_or_after": "2026-10-22T09:59:00.000Z"}}
    assert out["changed"] == 1
    assert [r["props"]["Name"] for r in mirror.since(1)["rows"]] == ["Lardo"]
    # The cursor moved to the new edit.
    assert mirror.status()[0]["newest_edit"] == "2026-10-22T10:05:00.000Z"


def test_an_edit_in_notion_comes_through_with_a_new_number():
    notion = FakeNotion([page(ids(1), "Contramar")])
    mirror.sweep(notion, DS)
    notion.pages[ids(1)] = page(ids(1), "Contramar (closed Mon)", edited="2026-10-22T11:00:00.000Z")
    mirror.poll(notion, DS)
    got = mirror.since(1)
    assert got["rows"][0]["props"]["Name"] == "Contramar (closed Mon)" and got["rows"][0]["seq"] == 2


def test_the_sweep_notices_a_row_deleted_in_notion():
    notion = FakeNotion([page(ids(1), "Contramar"), page(ids(2), "Rosetta")])
    mirror.sweep(notion, DS)
    del notion.pages[ids(2)]
    assert mirror.sweep(notion, DS)["trashed"] == 1
    tomb = mirror.since(2)["rows"]
    assert tomb == [{"page_id": ids(2), "data_source": DS, "seq": 3, "deleted": True, "props": None}]
    assert mirror.status()[0]["rows"] == 1


def test_a_sweep_leaves_other_sources_alone():
    notion = FakeNotion([page(ids(1), "Contramar"), page(ids(9), "A recipe", source=OTHER)])
    mirror.sweep(notion, DS)
    mirror.sweep(notion, OTHER)
    del notion.pages[ids(1)]
    mirror.sweep(notion, DS)
    assert [r["page_id"] for r in mirror.since(0)["rows"] if not r["deleted"]] == [ids(9)]


def test_since_pages_through_with_more():
    notion = FakeNotion([page(ids(n), "Place {}".format(n)) for n in range(1, 6)])
    mirror.sweep(notion, DS)
    first = mirror.since(0, limit=2)
    assert len(first["rows"]) == 2 and first["more"] and first["next"] == 2
    rest = mirror.since(first["next"], limit=10)
    assert len(rest["rows"]) == 3 and not rest["more"]


class TestHints:
    def test_a_hinted_page_in_a_kept_source_is_fetched_and_kept(self):
        notion = FakeNotion([page(ids(1), "Contramar")])
        mirror.sweep(notion, DS)
        notion.pages[ids(1)] = page(ids(1), "Contramar!", edited="2026-10-22T12:00:00.000Z")
        assert mirror.add_hints([ids(1)]) == 1
        out = mirror.drain_hints(notion, lambda s: s == DS)
        assert out == {"fetched": 1, "changed": 1, "ignored": 0, "failed": 0}
        assert mirror.since(1)["rows"][0]["props"]["Name"] == "Contramar!"

    def test_a_page_from_elsewhere_is_ignored(self):
        notion = FakeNotion([page(ids(3), "Someone's notes", source=OTHER)])
        mirror.add_hints([ids(3)])
        assert mirror.drain_hints(notion, lambda s: s == DS)["ignored"] == 1
        assert mirror.since(0)["rows"] == []

    def test_a_hinted_page_notion_says_is_gone_is_marked_trashed(self):
        notion = FakeNotion([page(ids(1), "Contramar")])
        mirror.sweep(notion, DS)
        notion.missing.add(ids(1))
        mirror.add_hints([ids(1)])
        mirror.drain_hints(notion, lambda s: s == DS)
        assert mirror.since(1)["rows"][0]["deleted"] is True

    def test_a_trashed_page_then_restored_says_so(self):
        notion = FakeNotion([page(ids(1), "Contramar")])
        mirror.sweep(notion, DS)
        notion.pages[ids(1)] = page(ids(1), "Contramar", edited="2026-10-22T12:00:00.000Z", trashed=True)
        mirror.add_hints([ids(1)])
        mirror.drain_hints(notion, lambda s: s == DS)
        notion.pages[ids(1)] = page(ids(1), "Contramar", edited="2026-10-22T12:01:00.000Z")
        mirror.add_hints([ids(1)])
        mirror.drain_hints(notion, lambda s: s == DS)
        conn = mirror.connect()
        ops = [r["op"] for r in conn.execute("SELECT op FROM changes ORDER BY seq")]
        conn.close()
        assert ops == ["upsert", "trash", "restore"]

    def test_the_same_page_hinted_twice_is_fetched_once(self):
        notion = FakeNotion([page(ids(1), "Contramar")])
        mirror.add_hints([ids(1), ids(1)])
        mirror.add_hints([ids(1)])
        assert mirror.drain_hints(notion, lambda s: True)["fetched"] == 1


def test_the_mirror_and_the_vitals_share_one_migrated_file():
    from core import vitals
    conn = vitals._connect()
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    conn.close()
    assert {"vitals", "usage", "rows", "changes", "outbox", "conflicts", "sync_cursors", "hints",
            "ai_log", "source_schemas"} <= tables
    empty = json.loads(json.dumps(mirror.since(0)))
    assert empty.pop("now").endswith("Z")
    assert empty == {"rows": [], "next": 0, "latest": 0, "more": False, "scope": None}


class TestTheSchedule:
    def test_one_source_failing_does_not_stop_the_others(self, monkeypatch):
        from core import mirror_jobs

        notion = FakeNotion([page(ids(1), "Contramar")])
        notion.close = lambda: None

        def query(data_source_id, filter=None):
            if data_source_id == OTHER:
                raise NotionError("Could not find database", 404)
            return FakeNotion.query(notion, data_source_id, filter)

        notion.query = query
        monkeypatch.setattr(mirror_jobs, "Client", lambda: notion)
        monkeypatch.setattr(mirror_jobs.mirror_sources, "resolve", lambda client: [
            {"data_source": DS, "label": "trip / Places"},
            {"data_source": OTHER, "label": "kitchen / Recipes"},
            {"label": "career / Talks", "error": "not shared"},
        ])
        # The good source is kept, and the run fails, naming both (review Nov 15 F6:
        # it used to return normally and read as a clean run on /schedules).
        with pytest.raises(mirror_jobs.MirrorJobError) as failed:
            mirror_jobs.run_poll_job()
        assert "2 of 3 sources failed" in str(failed.value)
        assert "Could not find database" in str(failed.value) and "not shared" in str(failed.value)
        assert [s["rows"] for s in mirror.status() if s["data_source"] == DS] == [1]
        broken = [s for s in mirror.status() if s["data_source"] == OTHER][0]
        assert broken["error"] == "Could not find database"

    def test_off_switch_and_no_token_start_nothing(self, monkeypatch):
        from core import mirror_jobs

        monkeypatch.setattr(mirror_jobs, "_scheduler", None)
        monkeypatch.setenv("MIRROR_SYNC_ENABLED", "false")
        assert mirror_jobs.start_scheduler() is None
        monkeypatch.setenv("MIRROR_SYNC_ENABLED", "true")
        monkeypatch.delenv("NOTION_TOKEN", raising=False)
        assert mirror_jobs.start_scheduler() is None


class TestWhatThePartnerMayRead:
    """`since(partner=True)`: only the sources core/mirror_partner.py names. Career's are not hers, and a
    source with no label is no one's but the owner's (default no). The full review is test_mirror_partner.py."""

    CAREER = normalize_id("33333333333333333333333333333333")
    NOLABEL = normalize_id("44444444444444444444444444444444")

    @pytest.fixture
    def three(self, monkeypatch):
        from core import mirror_partner

        monkeypatch.setitem(mirror_partner.READERS, "trips", lambda: {
            "trip_sources": frozenset(), "private_sources": frozenset(), "default_private": False})
        monkeypatch.setitem(mirror_partner.READERS, "surprises", lambda: frozenset())
        mirror_partner.forget()
        notion = FakeNotion([page(ids(1), "Contramar"), page(ids(2), "Zyntrax role", source=self.CAREER),
                             page(ids(3), "Unlabeled", source=self.NOLABEL), page(ids(4), "Rosetta")])
        mirror.sweep(notion, DS, "dining / Restaurants")
        mirror.sweep(notion, self.CAREER, "career / Roles")
        mirror.sweep(notion, self.NOLABEL)
        yield notion
        mirror_partner.forget()

    def names(self, got):
        return [r["props"]["Name"] for r in got["rows"]]

    def test_the_owner_reads_every_source_and_the_partner_hers(self, three):
        assert sorted(self.names(mirror.since(0))) == ["Contramar", "Rosetta", "Unlabeled", "Zyntrax role"]
        assert self.names(mirror.since(0, partner=True)) == ["Contramar", "Rosetta"]

    def test_a_caught_up_read_is_at_her_newest_change_so_it_does_not_ask_again(self, three):
        got = mirror.since(0, partner=True)
        assert got["next"] == got["latest"] == mirror.latest(partner=True) and got["more"] is False
        assert mirror.since(got["next"], partner=True)["rows"] == []

    def test_paging_through_her_rows_reaches_the_end_and_skips_what_is_not_hers(self, three):
        first = mirror.since(0, limit=1, partner=True)
        assert self.names(first) == ["Contramar"] and first["more"] is True and first["next"] == first["rows"][-1]["seq"]
        second = mirror.since(first["next"], limit=1, partner=True)
        assert self.names(second) == ["Rosetta"] and second["more"] is False

    def test_the_owner_has_no_scope_and_she_has_one(self, three):
        assert mirror.since(0)["scope"] is None
        assert isinstance(mirror.since(0, partner=True)["scope"], str)
