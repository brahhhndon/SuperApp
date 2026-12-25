"""The career record with Notion as the record, through a fake client.

Nothing personal here: a role called Northwind with one made-up sentence.
"""

from __future__ import annotations

import pytest

from core import notion_hub
from core.notion import NotionError

from apps.career import backups
from apps.career import db as career_db
from apps.career import notion_sync, repo


def _rt(value):
    return [{"type": "text", "plain_text": value, "text": {"content": value}}]


def _stored(properties):
    out = {}
    for name, prop in properties.items():
        (kind, value), = prop.items()
        if kind in ("title", "rich_text"):
            value = [{"plain_text": p["text"]["content"]} for p in value]
        out[name] = {"type": kind, kind: value}
    return out


TITLES = {"Title", "Achievement", "Institution", "Phrase"}


def notion_row(pid, **fields):
    props = {}
    for name, value in fields.items():
        if name in TITLES:
            props[name] = {"type": "title", "title": _rt(value)}
        elif name == "Role":
            props[name] = {"type": "relation", "relation": [{"id": v} for v in value]}
        elif isinstance(value, bool):
            props[name] = {"type": "checkbox", "checkbox": value}
        elif isinstance(value, (int, float)):
            props[name] = {"type": "number", "number": value}
        elif isinstance(value, tuple):
            props[name] = {"type": "select", "select": {"name": value[0]} if value[0] else None}
        elif isinstance(value, dict):
            props[name] = {"type": "date", "date": value}
        else:
            props[name] = {"type": "rich_text", "rich_text": _rt(value)}
    return pid, props


class FakeClient:
    """Five databases keyed by data source id: ds-Roles, ds-Achievements…"""

    def __init__(self, rows=None):
        self.pages = {k: dict(v) for k, v in (rows or {}).items()}
        self.created = []
        self.updated = []
        self.trashed = []

    def query(self, source, filter=None, archived=False):
        for pid, props in list(self.pages.get(source, {}).items()):
            if filter:
                if (props.get("App id") or {}).get("number") != filter["number"]["equals"]:
                    continue
            # Notion sends every column on every row, empty or not.
            props = {"App id": {"type": "number", "number": None}, **props}
            yield {"object": "page", "id": pid, "url": "u", "last_edited_time": "t", "properties": props}

    def create_page(self, source, properties, children=None):
        table = self.pages.setdefault(source, {})
        pid = "{}-{}".format(source, len(table) + 1)
        table[pid] = _stored(properties)
        self.created.append((source, properties))
        return {"id": pid}

    def update_page(self, page_id, properties=None, in_trash=None):
        for table in self.pages.values():
            if page_id in table:
                if in_trash:
                    self.trashed.append(page_id)
                    table.pop(page_id)
                elif properties:
                    table[page_id].update(_stored(properties))
                break
        if properties:
            self.updated.append((page_id, properties))
        return {"id": page_id}

    def close(self):
        pass


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(career_db, "DB_PATH", str(tmp_path / "career.db"))
    monkeypatch.setattr(career_db, "IMPORT_PATH", str(tmp_path / "absent.json"))
    monkeypatch.setattr(career_db, "_booted", False)
    monkeypatch.setattr(backups, "_scheduler", None)
    monkeypatch.setenv("BACKUP_ENABLED", "false")
    monkeypatch.setenv("CAREER_REVIEW_ENABLED", "false")
    monkeypatch.setenv("CAREER_NOTION_SYNC_ENABLED", "false")
    monkeypatch.delenv("NOTION_TOKEN", raising=False)
    monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)
    career_db.boot()
    monkeypatch.setattr(repo, "after_write", lambda *a, **k: None)
    return tmp_path


class TestExportAndPull:
    def test_the_first_run_exports_with_relations_intact(self, store):
        role = repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01",
                              "scope": "Alliances", "team_direct": 4})
        ach = repo.add_achievement(role, {"body": "Grew the partner pipeline.", "confidence": "remembered"})
        repo.add_talk({"title": "On alliances", "kind": "keynote", "happened_on": "2025-06", "times": 3})
        repo.add_education({"institution": "A College", "credential": "BA", "started_on": "2004-09", "ended_on": "2008-05"})
        repo.add_exclusion({"phrase": "rockstar", "reason": "never", "active": 1})
        fake = FakeClient()
        counts = notion_sync.sync(notion_hub.Hub(fake))
        assert counts["exported"] == 5 and counts["refused"] == []
        by_source = {}
        for source, props in fake.created:
            by_source.setdefault(source, []).append(props)
        role_props = by_source["ds-Roles"][0]
        assert role_props["Started"]["date"]["start"] == "2026-01-01"
        assert role_props["Ended"]["date"] is None
        assert role_props["Team direct"]["number"] == 4
        assert role_props["App id"]["number"] == role
        ach_props = by_source["ds-Achievements"][0]
        assert ach_props["Role"]["relation"] == [{"id": "ds-Roles-1"}]
        assert ach_props["Confidence"]["select"] == {"name": "remembered"}
        assert ach_props["App id"]["number"] == ach
        assert by_source["ds-Talks"][0]["Times"]["number"] == 3
        assert by_source["ds-Education"][0]["Ended"]["date"]["start"] == "2008-05-01"
        assert by_source["ds-Exclusions"][0]["Active"]["checkbox"] is True
        again = notion_sync.sync(notion_hub.Hub(fake))
        assert (again["pulled"], again["imported"], again["exported"]) == (0, 0, 0)

    def test_what_is_typed_in_notion_comes_back(self, store):
        role = repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01"})
        ach = repo.add_achievement(role, {"body": "Old sentence."})
        fake = FakeClient({
            "ds-Roles": dict([notion_row("r1", **{"Title": "Global Field Architect", "Company": "Northwind", "App id": role,
                                                 "Started": {"start": "2026-01-01"}, "Ended": {"start": "2026-09-01"},
                                                 "Scope": "Two regions", "Archived": False, "Sort": 0})]),
            "ds-Achievements": dict([notion_row("a1", **{"Achievement": "New sentence, documented.", "App id": ach,
                                                        "Role": ["r1"], "Confidence": ("documented",),
                                                        "Sensitivity": ("public",), "Archived": False, "Sort": 2})]),
        })
        counts = notion_sync.sync(notion_hub.Hub(fake))
        assert counts["pulled"] == 2
        profile = repo.profile()
        assert profile["roles"][0]["ended_on"] == "2026-09"
        assert profile["roles"][0]["scope"] == "Two regions"
        assert profile["roles"][0]["achievements"][0]["body"] == "New sentence, documented."
        assert profile["roles"][0]["achievements"][0]["sort"] == 2

    def test_a_row_added_in_notion_is_created_here_with_its_role(self, store):
        role = repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01"})
        fake = FakeClient({
            "ds-Roles": dict([notion_row("r1", **{"Title": "Global Field Architect", "Company": "Northwind", "App id": role,
                                                 "Started": {"start": "2026-01-01"}})]),
            "ds-Achievements": dict([notion_row("a9", **{"Achievement": "Typed on the train.", "Role": ["r1"],
                                                        "Confidence": ("estimated",)})]),
            "ds-Talks": dict([notion_row("t9", **{"Title": "A podcast", "Kind": ("podcast",), "Happened": "2024"})]),
        })
        counts = notion_sync.sync(notion_hub.Hub(fake))
        assert counts["imported"] == 2
        profile = repo.profile()
        new = profile["roles"][0]["achievements"][0]
        assert (new["body"], new["confidence"]) == ("Typed on the train.", "estimated")
        assert profile["talks"][0]["happened_on"] == "2024"
        written = {pid: props for pid, props in fake.updated}
        assert written["a9"]["App id"]["number"] == new["id"]
        assert written["t9"]["App id"]["number"] == profile["talks"][0]["id"]

    def test_a_value_the_schema_refuses_is_reported_not_guessed(self, store, monkeypatch):
        role = repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01"})
        fake = FakeClient({
            "ds-Roles": dict([notion_row("r1", **{"Title": "Global Field Architect", "Company": "Northwind", "App id": role,
                                                 "Started": {"start": "2026-01-01"}, "Ended": {"start": "2025-01-01"}})]),
        })
        counts = notion_sync.sync(notion_hub.Hub(fake))
        assert len(counts["refused"]) == 1 and "Roles" in counts["refused"][0]
        assert repo.profile()["roles"][0]["ended_on"] == "", "the bad end date stayed in Notion only"
        monkeypatch.setenv("CAREER_NOTION_SYNC_ENABLED", "true")
        monkeypatch.setenv("NOTION_TOKEN", "secret_test")
        monkeypatch.setenv("NOTION_SUPERAPP_PAGE", "4c0ffee0-1234-4abc-8def-0123456789ab")
        monkeypatch.setattr(notion_hub, "Client", lambda: fake)
        with pytest.raises(notion_sync.SyncIncomplete, match="refused"):
            notion_sync.run_sync_job()

    def test_an_achievement_without_a_known_role_is_refused(self, store):
        fake = FakeClient({"ds-Achievements": dict([notion_row("a9", **{"Achievement": "Orphan.", "Role": []})])})
        counts = notion_sync.sync(notion_hub.Hub(fake))
        assert counts["imported"] == 0 and "names no role" in counts["refused"][0]


class TestWriteBack:
    @pytest.fixture
    def hooked(self, store, monkeypatch):
        fake = FakeClient()
        monkeypatch.setenv("CAREER_NOTION_SYNC_ENABLED", "true")
        monkeypatch.setenv("NOTION_TOKEN", "secret_test")
        monkeypatch.setenv("NOTION_SUPERAPP_PAGE", "4c0ffee0-1234-4abc-8def-0123456789ab")
        monkeypatch.setattr(notion_hub, "Client", lambda: fake)
        monkeypatch.setattr(notion_sync, "inline", True)
        notion_sync.install()
        return fake

    def test_an_edit_here_reaches_notion_as_it_is_made(self, hooked):
        role = repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01"})
        assert hooked.created[-1][0] == "ds-Roles"
        ach = repo.add_achievement(role, {"body": "One sentence."})
        source, props = hooked.created[-1]
        assert source == "ds-Achievements" and props["Role"]["relation"] == [{"id": "ds-Roles-1"}]
        repo.edit_achievement(ach, {"body": "One better sentence."})
        assert hooked.updated[-1][1]["Achievement"]["title"][0]["text"]["content"] == "One better sentence."
        repo.drop_role(role)
        assert set(hooked.trashed) == {"ds-Roles-1", "ds-Achievements-1"}, "the cascade reaches Notion too"

    def test_a_pull_does_not_write_back_what_it_just_read(self, hooked):
        role = repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01"})
        hooked.pages["ds-Roles"]["ds-Roles-1"].update(_stored({"Scope": {"rich_text": _rt("Typed in Notion")}}))
        before = len(hooked.updated)
        notion_sync.sync(notion_hub.Hub(hooked))
        assert repo.profile()["roles"][0]["scope"] == "Typed in Notion"
        assert len(hooked.updated) == before, "the pull's own update must not echo to Notion"
        assert role

    def test_without_a_token_nothing_happens(self, store, monkeypatch):
        monkeypatch.delenv("NOTION_TOKEN", raising=False)
        notion_sync.install()
        repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01"})   # no error


class FlakyClient(FakeClient):
    """Refuses page writes while `down` is set, as Notion does in an outage."""

    down = False

    def update_page(self, page_id, properties=None, in_trash=None):
        if self.down:
            from core.notion import NotionError
            raise NotionError("rate limited", status=429)
        return super().update_page(page_id, properties, in_trash)

    def create_page(self, source, properties, children=None):
        if self.down:
            from core.notion import NotionError
            raise NotionError("rate limited", status=429)
        return super().create_page(source, properties, children)


class TestAnEditHereIsNeverUndoneByThePull:
    """Review (Nov 15): every write-back was its own unordered thread carrying
    a snapshot, and a failed one was only logged; the hourly pull then wrote
    Notion's older copy over the newer edit. And a delete did not stick in
    either direction."""

    @pytest.fixture
    def flaky(self, store, monkeypatch, tmp_path):
        fake = FlakyClient()
        monkeypatch.setenv("CAREER_NOTION_SYNC_ENABLED", "true")
        monkeypatch.setenv("NOTION_TOKEN", "secret_test")
        monkeypatch.setenv("NOTION_SUPERAPP_PAGE", "4c0ffee0-1234-4abc-8def-0123456789ab")
        monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
        monkeypatch.setattr(notion_hub, "Client", lambda: fake)
        monkeypatch.setattr(notion_sync, "inline", True)
        notion_sync.install()
        return fake

    def _scope(self, fake, role):
        return flatten_scope(fake.pages["ds-Roles"], role)

    def test_a_failed_write_is_kept_and_the_pull_does_not_revert_it(self, flaky):
        from core import sync_notes
        role = repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01",
                              "scope": "One region"})
        flaky.down = True
        repo.edit_role(role, {"scope": "Two regions"})
        assert [n["key"] for n in sync_notes.open_notes()] == [notion_sync.PENDING_NOTE]
        # Notion still holds the old copy; a pull while it is still down keeps the app's.
        notion_sync.sync(notion_hub.Hub(flaky))
        assert repo.profile()["roles"][0]["scope"] == "Two regions"
        # Back up: the pull sends the waiting edit first, then reads Notion's.
        flaky.down = False
        notion_sync.sync(notion_hub.Hub(flaky))
        assert repo.profile()["roles"][0]["scope"] == "Two regions"
        assert self._scope(flaky, role) == "Two regions"
        assert notion_sync._pending() == []
        assert sync_notes.open_notes() == []

    def test_writes_are_sent_as_the_record_is_at_send_time(self, flaky, monkeypatch):
        role = repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01"})
        ach = repo.add_achievement(role, {"body": "First."})
        monkeypatch.setattr(notion_sync, "inline", False)
        monkeypatch.setattr(notion_sync, "_start_worker", lambda: None)
        before = len(flaky.updated)
        repo.edit_achievement(ach, {"body": "Second."})
        repo.edit_achievement(ach, {"confidence": "remembered"})
        assert len(notion_sync._pending()) == 1, "two edits of one record are one write"
        notion_sync.drain()
        sent = flaky.updated[before:]
        assert len(sent) == 1
        props = sent[0][1]
        assert props["Achievement"]["title"][0]["text"]["content"] == "Second."
        assert props["Confidence"]["select"] == {"name": "remembered"}

    def test_a_delete_whose_trash_failed_is_not_imported_again(self, flaky):
        role = repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01"})
        repo.add_achievement(role, {"body": "A claim to withdraw."})
        notion_sync.sync(notion_hub.Hub(flaky))
        flaky.down = True
        repo.drop_role(role)
        # The queue is lost too (a restart before the worker ran).
        conn = career_db.connect()
        conn.execute("DELETE FROM notion_pending")
        conn.commit()
        conn.close()
        flaky.down = False
        counts = notion_sync.sync(notion_hub.Hub(flaky))
        assert repo.profile()["roles"] == []
        assert counts["imported"] == 0
        assert flaky.pages.get("ds-Roles") == {} and flaky.pages.get("ds-Achievements") == {}

    def test_a_row_deleted_in_notion_is_deleted_here_not_exported_again(self, flaky):
        repo.add_talk({"title": "On alliances", "kind": "keynote", "happened_on": "2025-06"})
        repo.add_talk({"title": "On pipelines", "kind": "panel", "happened_on": "2025-07"})
        repo.add_talk({"title": "On regions", "kind": "panel", "happened_on": "2025-08"})
        notion_sync.sync(notion_hub.Hub(flaky))
        gone = next(pid for pid, props in flaky.pages["ds-Talks"].items()
                    if props["Title"]["title"][0]["plain_text"] == "On pipelines")
        flaky.pages["ds-Talks"].pop(gone)
        counts = notion_sync.sync(notion_hub.Hub(flaky))
        assert counts["deleted"] == 1 and counts["exported"] == 0
        assert sorted(t["title"] for t in repo.profile()["talks"]) == ["On alliances", "On regions"]
        assert len(flaky.pages["ds-Talks"]) == 2

    def test_a_table_emptied_in_notion_is_reported_not_wiped_here(self, flaky):
        for n in range(4):
            repo.add_talk({"title": "Talk {}".format(n), "kind": "panel", "happened_on": "2025-06"})
        notion_sync.sync(notion_hub.Hub(flaky))
        flaky.pages["ds-Talks"] = {}
        counts = notion_sync.sync(notion_hub.Hub(flaky))
        assert len(repo.profile()["talks"]) == 4
        assert any("missing from Notion" in r for r in counts["refused"])


def flatten_scope(pages, app_id):
    for props in pages.values():
        if (props.get("App id") or {}).get("number") == app_id:
            return "".join(p["plain_text"] for p in props["Scope"]["rich_text"])
    return None


class TestTheJob:
    def test_boot_registers_the_hourly_sync_with_its_own_switch(self, tmp_path, monkeypatch):
        monkeypatch.setattr(career_db, "DB_PATH", str(tmp_path / "career.db"))
        monkeypatch.setattr(career_db, "IMPORT_PATH", str(tmp_path / "absent.json"))
        monkeypatch.setattr(career_db, "_booted", False)
        monkeypatch.setattr(backups, "_scheduler", None)
        monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
        monkeypatch.setenv("BACKUP_ENABLED", "true")
        monkeypatch.delenv("CAREER_NOTION_SYNC_ENABLED", raising=False)
        monkeypatch.delenv("NOTION_TOKEN", raising=False)
        career_db.boot()
        try:
            job = backups._scheduler.jobs["career_notion_sync"]
            assert job.trigger == "interval"
            assert "NOTION_TOKEN" in backups._scheduler.run_now("career_notion_sync")["message"]
        finally:
            backups._scheduler.shutdown()
            backups._scheduler = None
        monkeypatch.setattr(career_db, "_booted", False)
        monkeypatch.setenv("CAREER_NOTION_SYNC_ENABLED", "false")
        career_db.boot()
        try:
            assert "career_notion_sync" not in backups._scheduler.jobs
        finally:
            backups._scheduler.shutdown()
            backups._scheduler = None


class TestEveryWriteReachesNotion:
    """A correction accepted from a comparison, a new order and a promoted
    note never told Notion, so the next sync put the old value back: 28%
    corrected to 35% was 28% an hour later (Dec 23)."""

    @pytest.fixture
    def told(self, store, monkeypatch):
        role = repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01"})
        bullets = [repo.add_achievement(role, {"body": b, "sort": i}) for i, b in enumerate(("One.", "Two.", "Three."))]
        seen = []
        monkeypatch.setattr(repo, "after_write", lambda table, row_id, deleted=False: seen.append((table, row_id)))
        return role, bullets, seen

    def _claim(self):
        conn = career_db.connect()
        try:
            conn.execute("PRAGMA foreign_keys = OFF")
            cur = conn.execute("INSERT INTO import_claims (import_id, text) VALUES (1, 'Two, better.')")
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def test_an_accepted_comparison(self, told):
        role, bullets, seen = told
        repo.accept_comparison(self._claim(), "Two, better.", replace_id=bullets[1])
        assert seen == [("achievements", bullets[1])]
        made = repo.accept_comparison(self._claim(), "Four.", role_id=role)
        assert seen[1:] == [("achievements", made["achievement_id"])]

    def test_a_promoted_note(self, told):
        role, _, seen = told
        note = repo.add_note({"body": "rough"})
        seen.clear()
        made = repo.promote_note(note, role, "Four.")
        assert seen == [("achievements", made)]

    def test_a_new_order_sends_the_ones_that_moved(self, told):
        role, (one, two, three), seen = told
        repo.reorder_achievements(role, [two, one, three])
        assert seen == [("achievements", two), ("achievements", one)]


class TestATitleClearedInNotion:
    """The blank row was skipped before its App id was noted, so the role read
    as deleted in Notion and went, with every achievement, in both (Dec 23)."""

    def test_the_role_and_its_achievements_stay_and_it_is_said(self, store):
        fake = FakeClient()
        role = repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01"})
        for body in ("One.", "Two."):
            repo.add_achievement(role, {"body": body})
        notion_sync.sync(notion_hub.Hub(fake))
        (page,) = fake.pages["ds-Roles"]
        fake.pages["ds-Roles"][page].update(_stored({"Title": {"title": []}}))
        for _ in range(2):
            counts = notion_sync.sync(notion_hub.Hub(fake))
            assert (counts["deleted"], counts["trashed"], counts["exported"]) == (0, 0, 0) and fake.trashed == []
            assert len(counts["refused"]) == 1 and "Global Field Architect" in counts["refused"][0]
        (kept,) = repo.profile()["roles"]
        assert kept["title"] == "Global Field Architect" and len(kept["achievements"]) == 2


class Workspace(FakeClient):
    """Notion with page ids shaped like its own, creation times, a trash pages
    can come back from, and answers that can fail."""

    def __init__(self):
        super().__init__()
        self.made = {}
        self.bin = {}
        self.fail_query = set()          # data sources that do not answer
        self.fail_write = 0              # refuse this many page writes
        self.on_write = None

    def _new_id(self):
        n = len(self.made) + 1
        self.made["{:08x}-0000-4000-8000-000000000000".format(n)] = "2026-12-01T{:02d}:{:02d}:00.000Z".format(n // 60, n % 60)
        return "{:08x}-0000-4000-8000-000000000000".format(n)

    def query(self, source, filter=None, archived=False):
        for n, page in enumerate(super().query(source, filter)):
            if source in self.fail_query and n == 1:
                raise NotionError("Notion answered 503", 503)      # after the first row: a read that stops half way
            yield dict(page, created_time=self.made[page["id"]])

    def create_page(self, source, properties, children=None):
        pid = self._new_id()
        self.pages.setdefault(source, {})[pid] = _stored(properties)
        self.created.append((source, properties))
        return {"id": pid}

    def update_page(self, page_id, properties=None, in_trash=None):
        if self.fail_write:
            self.fail_write -= 1
            raise NotionError("Notion answered 503", 503)
        if self.on_write:
            hook, self.on_write = self.on_write, None
            hook()
        if in_trash:
            for source, table in self.pages.items():
                if page_id in table:
                    self.bin[page_id] = (source, table[page_id])
        return super().update_page(page_id, properties, in_trash)

    # What a person does in Notion.

    def find(self, source, text):
        (pid,) = [pid for pid, props in self.pages["ds-" + source].items() if self.text(props) == text]
        return pid

    def text(self, props):
        (title,) = [v for k, v in props.items() if k in TITLES and v["type"] == "title"]
        return "".join(part["plain_text"] for part in title["title"])

    def texts(self, source):
        return sorted(self.text(p) for p in self.pages.get("ds-" + source, {}).values())

    def point(self, text, role_page):
        self.pages["ds-Achievements"][self.find("Achievements", text)]["Role"] = {
            "type": "relation", "relation": [{"id": role_page}] if role_page else []}

    def delete(self, source, text):
        pid = self.find(source, text)
        self.bin[pid] = ("ds-" + source, self.pages["ds-" + source].pop(pid))
        return pid

    def restore(self, pid):
        source, props = self.bin.pop(pid)
        self.pages[source][pid] = props

    def type_row(self, source, **fields):
        pid = self._new_id()
        self.pages.setdefault("ds-" + source, {})[pid] = notion_row(pid, **fields)[1]
        return pid

    def duplicate(self, source, text):
        import copy
        pid = self._new_id()
        self.pages["ds-" + source][pid] = copy.deepcopy(self.pages["ds-" + source][self.find(source, text)])
        return pid


@pytest.fixture
def notion(store, monkeypatch, tmp_path):
    fake = Workspace()
    monkeypatch.setenv("CAREER_NOTION_SYNC_ENABLED", "true")
    monkeypatch.setenv("NOTION_TOKEN", "secret_test")
    monkeypatch.setenv("NOTION_SUPERAPP_PAGE", "4c0ffee0-1234-4abc-8def-0123456789ab")
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    monkeypatch.setattr(notion_hub, "Client", lambda: fake)
    monkeypatch.setattr(notion_sync, "inline", True)
    notion_sync.install()
    return fake


def run(fake):
    return notion_sync.sync(notion_hub.Hub(fake))


def record():
    """{role title: [achievement text]} as the History tab has it."""
    return {r["title"]: sorted(a["body"] for a in r["achievements"]) for r in repo.profile()["roles"]}


def ids():
    return {a["body"]: a["id"] for r in repo.profile()["roles"] for a in r["achievements"]}


def quiet(counts):
    return {k: v for k, v in counts.items() if v} == {}


@pytest.fixture
def career(notion):
    """Three roles; Alpha has four achievements, Beta three, Gamma two."""
    for title, bullets in (("Alpha", 4), ("Beta", 3), ("Gamma", 2)):
        role = repo.add_role({"company": "Northwind", "title": title, "started_on": "2020-01"})
        for n in range(bullets):
            repo.add_achievement(role, {"body": "{} {}".format(title, n + 1)})
    assert quiet(run(notion))
    return notion


ALPHA = ["Alpha 1", "Alpha 2", "Alpha 3", "Alpha 4"]
BETA = ["Beta 1", "Beta 2", "Beta 3"]


class TestRolesMergedInNotion:
    """Alpha's achievements were given to Beta in Notion and Alpha deleted. The
    roles were read first, so all four went with Alpha, here and in Notion, and
    the run said it had succeeded (Dec 24)."""

    def _merge(self, fake, bullets=ALPHA):
        beta = fake.find("Roles", "Beta")
        for text in bullets:
            fake.point(text, beta)
        return fake.delete("Roles", "Alpha")

    def test_the_moved_achievements_are_kept_in_both_places(self, career):
        before = ids()
        self._merge(career)
        counts = run(career)
        assert record() == {"Beta": sorted(ALPHA + BETA), "Gamma": ["Gamma 1", "Gamma 2"]}
        assert career.trashed == [] and career.texts("Achievements") == sorted(before)
        assert ids() == before, "the same records, so tags and saved résumés still name them"
        assert (counts["pulled"], counts["deleted"], counts["refused"]) == (4, 1, [])
        assert quiet(run(career))

    def test_a_role_made_in_notion_can_be_the_one_they_move_to(self, career):
        fresh = career.type_row("Roles", Title="Delta", Company="Northwind", Started={"start": "2021-01-01"})
        for text in ALPHA:
            career.point(text, fresh)
        career.delete("Roles", "Alpha")
        assert run(career)["refused"] == []
        assert record()["Delta"] == ALPHA and "Alpha" not in record()
        assert quiet(run(career))

    def test_moved_with_the_old_role_kept(self, career):
        for text in ALPHA:
            career.point(text, career.find("Roles", "Beta"))
        assert run(career)["deleted"] == 0
        assert record() == {"Alpha": [], "Beta": sorted(ALPHA + BETA), "Gamma": ["Gamma 1", "Gamma 2"]}
        assert quiet(run(career))

    def test_an_edit_in_the_app_before_the_sync_does_not_undo_the_move(self, career):
        self._merge(career)
        repo.edit_achievement(ids()["Alpha 1"], {"body": "Alpha 1, better"})
        assert run(career)["refused"] == []
        assert record()["Beta"] == sorted(["Alpha 1, better"] + ALPHA[1:] + BETA)
        assert career.texts("Achievements") == sorted(["Alpha 1, better"] + ALPHA[1:] + BETA + ["Gamma 1", "Gamma 2"])

    def test_one_with_an_edit_still_waiting_follows_too(self, career):
        self._merge(career)
        career.fail_write = 2                              # the edit, and its second try at the sync
        repo.edit_achievement(ids()["Alpha 1"], {"body": "Alpha 1, better"})
        assert run(career)["refused"] == []
        assert "Alpha 1, better" in record()["Beta"] and "Alpha" not in record()
        run(career)
        assert "Alpha 1, better" in career.texts("Achievements")

    def test_the_old_role_deleted_in_the_app_instead(self, career):
        """The app still showed the four under Alpha, so its delete took them."""
        before = ids()
        for text in ALPHA:
            career.point(text, career.find("Roles", "Beta"))
        repo.drop_role(next(r["id"] for r in repo.profile()["roles"] if r["title"] == "Alpha"))
        run(career)
        assert record() == {"Beta": sorted(ALPHA + BETA), "Gamma": ["Gamma 1", "Gamma 2"]}
        assert ids() == before and career.texts("Achievements") == sorted(before)
        assert quiet(run(career))


    def test_one_that_names_both_roles_stays_with_the_other(self, career):
        both = [career.find("Roles", "Alpha"), career.find("Roles", "Beta")]
        page = career.find("Achievements", "Alpha 1")
        career.pages["ds-Achievements"][page]["Role"] = {"type": "relation", "relation": [{"id": r} for r in both]}
        repo.drop_role(next(r["id"] for r in repo.profile()["roles"] if r["title"] == "Alpha"))
        run(career)
        assert page not in career.trashed and record()["Beta"] == ["Alpha 1"] + BETA
        assert quiet(run(career))


class TestARoleDeletedInNotion:
    def test_with_its_achievements_all_go(self, career):
        career.delete("Roles", "Gamma")
        for text in ("Gamma 1", "Gamma 2"):
            career.delete("Achievements", text)
        counts = run(career)
        assert (counts["deleted"], counts["trashed"], counts["refused"]) == (3, 0, [])
        assert record() == {"Alpha": ALPHA, "Beta": BETA}
        assert quiet(run(career))

    @pytest.mark.parametrize("cleared", [False, True])
    def test_with_achievements_left_under_it_nothing_goes_and_it_is_said(self, career, cleared):
        """They still name the deleted role, or no role: moved next, or meant to go? Not ours to guess."""
        before = record()
        if cleared:
            career.point("Gamma 1", None)
            career.point("Gamma 2", None)
        page = career.delete("Roles", "Gamma")
        for _ in range(2):
            counts = run(career)
            assert record() == before and career.trashed == []
            assert (counts["deleted"], counts["exported"], len(counts["refused"])) == (0, 0, 1)
            assert "'Gamma' was deleted in Notion with 2 achievements still under it" in counts["refused"][0]
        with pytest.raises(notion_sync.SyncIncomplete, match="Gamma"):
            notion_sync.run_sync_job()                     # what Needs you shows
        # Each way out ends it: moved a sync later, restored, or deleted in the app.
        if cleared:
            career.restore(page)
            assert quiet(run(career)) and record() == before
            repo.drop_role(next(r["id"] for r in repo.profile()["roles"] if r["title"] == "Gamma"))
        else:
            for text in ("Gamma 1", "Gamma 2"):
                career.point(text, career.find("Roles", "Beta"))
            assert run(career)["refused"] == []
            assert record() == {"Alpha": ALPHA, "Beta": BETA + ["Gamma 1", "Gamma 2"]}
        run(career)
        assert "Gamma" not in record() and quiet(run(career))


class TestAPageRestoredFromNotionsTrash:
    @pytest.fixture(autouse=True)
    def later(self, monkeypatch):
        monkeypatch.setattr(notion_sync, "SETTLE_MINUTES", 0)

    def test_deleted_in_notion_comes_back_as_the_same_record(self, career):
        before = ids()
        page = career.delete("Achievements", "Beta 2")
        run(career)
        assert "Beta 2" not in ids()
        career.restore(page)
        assert run(career)["imported"] == 1
        assert ids() == before and career.trashed == []
        assert quiet(run(career))

    def test_deleted_in_the_app_is_not_trashed_a_second_time(self, career):
        before = ids()
        repo.drop_achievement(before["Beta 2"])
        (page,) = career.trashed
        assert quiet(run(career))
        career.restore(page)
        counts = run(career)
        assert (counts["trashed"], counts["imported"]) == (0, 1)
        assert ids() == before and "Beta 2" in career.texts("Achievements")
        assert quiet(run(career))

    def test_a_role_deleted_in_the_app_with_its_achievements(self, career):
        before = ids()
        repo.drop_role(next(r["id"] for r in repo.profile()["roles"] if r["title"] == "Gamma"))
        assert len(career.trashed) == 3 and quiet(run(career))
        for page in list(career.trashed):
            career.restore(page)
        run(career)
        assert record()["Gamma"] == ["Gamma 1", "Gamma 2"] and ids() == before
        assert len(career.trashed) == 3 and quiet(run(career))

    def test_a_page_trashed_a_moment_ago_is_not_read_as_restored(self, career, monkeypatch):
        monkeypatch.setattr(notion_sync, "SETTLE_MINUTES", 10)
        repo.drop_achievement(ids()["Beta 2"])
        career.restore(career.trashed[0])                  # Notion's query has not caught up yet
        assert quiet(run(career)) and "Beta 2" not in ids()


class TestAReadThatDidNotFinish:
    @pytest.mark.parametrize("source", ["Roles", "Achievements", "Exclusions"])
    def test_changes_nothing_and_the_next_run_does_it_all(self, career, source):
        for phrase in ("rockstar", "ninja"):
            repo.add_exclusion({"phrase": phrase, "reason": "", "active": 1})
        run(career)
        before, there = record(), career.texts("Achievements")
        TestRolesMergedInNotion()._merge(career)
        career.fail_query = {"ds-" + source}
        for _ in range(2):
            with pytest.raises(NotionError):
                run(career)
            assert record() == before and career.texts("Achievements") == there and career.trashed == []
        career.fail_query = set()
        run(career)
        assert record()["Beta"] == sorted(ALPHA + BETA) and "Alpha" not in record()
        assert quiet(run(career))

    def test_a_row_the_list_missed_is_asked_for_before_it_is_deleted(self, career, monkeypatch):
        skipped = career.find("Achievements", "Beta 2")
        real = Workspace.query

        def query(self, source, filter=None, archived=False):
            return (p for p in real(self, source, filter) if filter or p["id"] != skipped)

        monkeypatch.setattr(Workspace, "query", query)
        assert quiet(run(career)) and "Beta 2" in ids()

    def test_an_emptied_database_of_one_or_two_rows_is_not_read_as_deleted(self, career):
        repo.add_education({"institution": "A College", "credential": "BA"})
        run(career)
        there, career.pages["ds-Education"] = career.pages["ds-Education"], {}
        for _ in range(2):                                 # and still so on the next run
            counts = run(career)
            assert (counts["deleted"], counts["exported"]) == (0, 0) and "missing from Notion" in counts["refused"][0]
        assert len(repo.profile()["education"]) == 1
        career.pages["ds-Education"] = there
        assert quiet(run(career))


class TestARowDuplicatedInNotion:
    def test_becomes_a_record_of_its_own(self, career):
        """Its copy carries the original's App id: editing the copy rewrote the original."""
        before = ids()
        copy = career.duplicate("Achievements", "Beta 1")
        career.pages["ds-Achievements"][copy]["Achievement"] = {"type": "title", "title": _rt("Beta 1, for another job")}
        # Notion promises no order: the copy first, here.
        table = career.pages["ds-Achievements"]
        career.pages["ds-Achievements"] = {copy: table[copy], **table}
        assert run(career)["imported"] == 1
        assert {k: ids()[k] for k in before} == before
        assert record()["Beta"] == ["Beta 1", "Beta 1, for another job", "Beta 2", "Beta 3"]
        assert len({(p["App id"]["number"]) for p in table.values()}) == len(table)
        assert quiet(run(career))

    def test_until_then_an_edit_here_goes_to_the_original(self, career):
        copy = career.duplicate("Achievements", "Beta 1")
        table = career.pages["ds-Achievements"]
        career.pages["ds-Achievements"] = {copy: table[copy], **table}
        original = next(p for p in table if p != copy and career.text(table[p]) == "Beta 1")
        repo.edit_achievement(ids()["Beta 1"], {"body": "Beta 1, better"})
        assert career.text(career.pages["ds-Achievements"][original]) == "Beta 1, better"
        assert career.text(career.pages["ds-Achievements"][copy]) == "Beta 1"


class TestAnImportThatFails:
    def test_an_id_that_did_not_reach_its_page_makes_no_second_record(self, career):
        career.type_row("Talks", Title="A podcast", Kind=("podcast",))
        career.fail_write = 1
        with pytest.raises(NotionError):
            run(career)
        assert repo.profile()["talks"] == []
        assert run(career)["imported"] == 1
        assert [t["title"] for t in repo.profile()["talks"]] == ["A podcast"] and career.texts("Talks") == ["A podcast"]
        assert quiet(run(career))

    def test_a_new_row_never_takes_an_id_a_page_further_on_has(self, notion):
        """The new row is read first, and the page after it cannot come in this time (no role yet)."""
        role = repo.add_role({"company": "Northwind", "title": "Alpha", "started_on": "2020-01"})
        notion.type_row("Achievements", **{"Achievement": "Typed first.", "Role": [notion.find("Roles", "Alpha")]})
        waiting = notion.type_row("Achievements", **{"Achievement": "Its role comes later.", "Role": [], "App id": 1})
        assert "names no role" in run(notion)["refused"][0]
        notion.point("Its role comes later.", notion.find("Roles", "Alpha"))
        run(notion)
        assert ids() == {"Typed first.": 2, "Its role comes later.": 1} and role
        assert notion.pages["ds-Achievements"][waiting]["App id"]["number"] == 1
        assert quiet(run(notion))

    def test_a_renamed_app_id_column_stops_the_pass_before_it_writes(self, career, monkeypatch):
        real = Workspace.query

        def renamed(self, source, filter=None, archived=False):
            for page in real(self, source, filter):
                props = dict(page["properties"])
                if source == "ds-Roles":
                    props["Key"] = props.pop("App id")
                yield dict(page, properties=props)

        monkeypatch.setattr(Workspace, "query", renamed)
        before = record()
        for _ in range(2):
            with pytest.raises(NotionError, match="no 'App id' column"):
                run(career)
        assert record() == before and career.trashed == []

    def test_into_an_empty_database_stopped_half_way_keeps_every_record(self, notion):
        for n in range(6, 0, -1):
            notion.type_row("Talks", **{"Title": "Talk {}".format(n), "Kind": ("panel",), "App id": n})
        notion.type_row("Talks", Title="Typed since", Kind=("panel",))
        notion.fail_write = 1
        with pytest.raises(NotionError):
            run(notion)
        run(notion)
        talks = {t["title"]: t["id"] for t in repo.profile()["talks"]}
        assert talks == {"Typed since": 7, **{"Talk {}".format(n): n for n in range(1, 7)}}
        assert quiet(run(notion))


class TestTheRest:
    def test_a_phrase_added_in_notion_is_never_said_from_then_on(self, career):
        page = career.type_row("Exclusions", Phrase="rockstar", Active=False)
        run(career)
        assert [(e["phrase"], e["active"]) for e in repo.profile()["exclusions"]] == [("rockstar", 1)]
        assert career.pages["ds-Exclusions"][page]["Active"]["checkbox"] is True
        # Unticked after that, it is off: Notion's to say.
        career.pages["ds-Exclusions"][page]["Active"]["checkbox"] = False
        run(career)
        assert repo.profile()["exclusions"][0]["active"] == 0

    def test_a_second_edit_while_the_first_is_on_its_way_is_sent_too(self, career, monkeypatch):
        beta = ids()["Beta 1"]
        monkeypatch.setattr(notion_sync, "inline", False)
        monkeypatch.setattr(notion_sync, "_start_worker", lambda: None)
        repo.edit_achievement(beta, {"body": "First."})
        career.on_write = lambda: repo.edit_achievement(beta, {"body": "Second."})
        notion_sync.drain()
        assert "Second." in career.texts("Achievements") and "First." not in career.texts("Achievements")
        assert quiet(run(career)) and ids()["Second."] == beta

    def test_an_edit_made_while_notion_is_being_read_is_not_put_back(self, career, monkeypatch):
        beta, real = ids()["Beta 1"], Workspace.query
        edits = [lambda: repo.edit_achievement(beta, {"body": "Edited meanwhile."})]
        # Notion's row has something to bring in, so the pass has a reason to write this one.
        career.pages["ds-Achievements"][career.find("Achievements", "Beta 1")]["As of"] = {"type": "rich_text", "rich_text": _rt("2026-01-02")}

        def query(self, source, filter=None, archived=False):
            rows = list(real(self, source, filter))
            if source == "ds-Talks" and not filter and edits:
                import threading                           # another request, on its own thread
                other = threading.Thread(target=edits.pop())
                other.start()
                other.join()
            return iter(rows)

        monkeypatch.setattr(Workspace, "query", query)
        run(career)
        assert edits == [], "the edit was made during the pass"
        assert "Edited meanwhile." in ids() and "Edited meanwhile." in career.texts("Achievements")

    def test_switched_off_nothing_is_sent_and_nothing_is_lost(self, career, monkeypatch):
        monkeypatch.setenv("CAREER_NOTION_SYNC_ENABLED", "false")
        repo.edit_achievement(ids()["Beta 1"], {"body": "Edited while paused."})
        assert "Edited while paused." not in career.texts("Achievements")
        monkeypatch.setenv("CAREER_NOTION_SYNC_ENABLED", "true")
        run(career)
        assert "Edited while paused." in career.texts("Achievements") and "Edited while paused." in ids()


def test_an_archived_page_is_not_a_deleted_one(store, monkeypatch):
    """Notion leaves archived rows out of a query unless asked (review, Dec 24 2026)."""
    role = repo.add_role({"company": "Northwind", "title": "Architect", "started_on": "2026-01"})
    fake = FakeClient()
    notion_sync.sync(notion_hub.Hub(fake))
    real, asked = fake.query, []

    def put_away(source, filter=None, archived=False):
        asked.append(archived)
        for page in real(source, filter):
            yield dict(page, is_archived=True)

    monkeypatch.setattr(fake, "query", put_away)
    counts = notion_sync.sync(notion_hub.Hub(fake))
    assert all(asked) and (counts["deleted"], counts["exported"], counts["imported"]) == (0, 0, 0)
    conn = career_db.connect()
    try:
        assert [r[0] for r in conn.execute("SELECT id FROM roles")] == [role]
    finally:
        conn.close()
