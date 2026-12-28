"""The field-by-field rule every two-way Notion sync uses, and the notes it leaves."""

from __future__ import annotations

import pytest

from core import sync_notes, two_way


@pytest.fixture(autouse=True)
def _paths(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))


FIELDS = ("a", "b", "c", "d")


class TestMerge:
    def test_each_case_of_the_table(self):
        base = {"a": 1, "b": 1, "c": 1, "d": 1}
        app = {"a": 1, "b": 1, "c": 2, "d": 2}
        notion = {"a": 1, "b": 3, "c": 1, "d": 4}
        to_app, to_notion, conflicts = two_way.merge(base, app, notion, FIELDS)
        assert to_app == {"b": 3, "d": 4}
        assert to_notion == {"c": 2}
        assert conflicts == [("d", 2, 4)]

    def test_both_making_the_same_edit_is_no_edit(self):
        assert two_way.merge({"a": 1}, {"a": 2}, {"a": 2}, ("a",)) == ({}, {}, [])

    def test_without_a_base_the_app_wins(self):
        assert two_way.merge(None, {"a": 1}, {"a": 2}, ("a",)) == ({}, {"a": 1}, [])

    def test_empty_and_missing_are_one_value(self):
        assert two_way.same("", None) and two_way.same("  x \r\n", "x") and two_way.same(3.0, 3)
        assert two_way.merge({"a": None}, {"a": ""}, {"a": None}, ("a",)) == ({}, {}, [])


class TestBase:
    def test_kept_between_passes_and_dropped(self):
        base = two_way.Base("kitchen", "recipes")
        base.set("r1", {"title": " Adobo ", "rating": 5.0})
        base.save()
        again = two_way.Base("kitchen", "recipes")
        assert again.get("r1") == {"title": "Adobo", "rating": 5}
        assert two_way.Base("kitchen", "week").get("r1") is None
        again.drop("r1")
        again.save()
        assert two_way.Base("kitchen", "recipes").get("r1") is None


class TestNotes:
    def test_one_note_per_key_and_cleared(self):
        sync_notes.note("k1", "kitchen", "First", "detail")
        sync_notes.note("k1", "kitchen", "Second", "detail", level="today")
        notes = sync_notes.open_notes()
        assert [(n["key"], n["title"], n["level"]) for n in notes] == [("k1", "Second", "today")]
        sync_notes.clear("k1")
        assert sync_notes.open_notes() == []

    def test_old_notes_expire(self, monkeypatch):
        sync_notes.note("k1", "kitchen", "Old")
        monkeypatch.setattr(sync_notes, "KEEP_DAYS", -1)
        assert sync_notes.open_notes() == []

    def test_a_level_must_be_one_needs_you_knows(self):
        with pytest.raises(ValueError):
            sync_notes.note("k1", "kitchen", "x", level="now")

    def test_needs_you_shows_them(self):
        from server import attention
        sync_notes.note("kitchen:check:r1", "kitchen", "Quick chicken fails a check", "No 165°F.",
                        "/kitchen?open=r1")
        items = attention.sync_notes()
        assert items == [attention.item("note:kitchen:check:r1", "fyi", "kitchen", "Quick chicken fails a check",
                                        "No 165°F.", [{"label": "Open", "href": "/kitchen?open=r1"}],
                                        items[0]["at"])]


class TestTheAiLog:
    def test_recent_and_a_weeks_summary(self, monkeypatch, tmp_path):
        monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
        from core import ai_log
        ai_log.record("capture", "claude-haiku-5-5", "p", "r", 900, "ok")
        ai_log.record("capture", "claude-haiku-5-5", "p", "r", 1500, "error")
        ai_log.record("capture", "claude-haiku-5-5", "p", "r", 1100, "ok")
        ai_log.record("gist", "claude-haiku-5-5", "p", "r", 700, "ok")
        assert [r["feature"] for r in ai_log.recent()][:1] in (["gist"], ["capture"])
        by = {s["feature"]: s for s in ai_log.summary()}
        assert (by["capture"]["calls"], by["capture"]["failed"], by["capture"]["typical_ms"]) == (3, 1, 1100)
        assert by["gist"]["calls"] == 1

    def test_a_log_line_never_fails_the_call(self, monkeypatch):
        from core import ai_log, records

        def broken():
            raise RuntimeError("disk full")

        monkeypatch.setattr(records, "connect", broken)
        ai_log.record("capture", "m", "p", "r", 1, "ok")      # no raise


class TestTooManyToHaveBeenDeletedByHand:
    @pytest.mark.parametrize("missing,agreed,lost", ((2, 2, False), (3, 6, False), (3, 5, True), (3, 3, True)))
    def test_wholesale(self, missing, agreed, lost):
        assert two_way.wholesale(missing, agreed) is lost

    @pytest.mark.parametrize("new,lost,anew", ((0, 4, False), (1, 4, False), (2, 4, True), (7, 7, True)))
    def test_replan(self, new, lost, anew):
        assert two_way.replan(new, lost) is anew


class TestIds:
    def test_the_first_page_with_an_id_is_the_original(self):
        assert two_way.originals([(1, "a"), (None, "x"), (2, "b"), (1, "c"), ("", "y")]) == {1: "a", 2: "b"}

    def test_the_top_id_is_never_lowered(self):
        assert two_way.top_id("s", "k") == 0
        assert two_way.top_id("s", "k", 4, None, 9) == 9
        assert two_way.top_id("s", "k", 3) == 9 and two_way.top_id("s", "other") == 0
        assert two_way.known("s", "k") == 0             # not a row anyone agreed on
