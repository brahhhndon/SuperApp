"""The career record with Notion as the record, through a fake client.

Nothing personal here: a role called Northwind with one made-up sentence.
"""

from __future__ import annotations

import pytest

from core import notion_hub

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

    def query(self, source, filter=None):
        for pid, props in list(self.pages.get(source, {}).items()):
            if filter:
                if (props.get("App id") or {}).get("number") != filter["number"]["equals"]:
                    continue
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
