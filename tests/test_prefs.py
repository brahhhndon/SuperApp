"""Saved searches and sent arrangements (core/prefs.py)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from core import accents, prefs


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    return tmp_path


def search(sid, name, **value):
    return {"id": sid, "name": name, "value": value}


class TestSavedSearches:
    def test_nothing_saved_reads_empty_and_writes_no_file(self, data_dir):
        assert prefs.searches() == {}
        assert not (data_dir / "prefs.db").exists()

    def test_they_share_the_table_with_the_section_colors_without_disturbing_them(self):
        accents.put({"dining": "teal"})
        prefs.put_searches("dining", [search("a", "Weeknight Thai", cuisine="Thai")])
        assert accents.get() == {"dining": "teal"}
        assert prefs.searches() == {"dining": [search("a", "Weeknight Thai", cuisine="Thai")]}

    def test_saving_one_section_leaves_the_others(self):
        prefs.put_searches("dining", [search("a", "Thai", cuisine="Thai")])
        prefs.put_searches("city", [search("b", "Free this weekend", freeOnly=True)])
        prefs.put_searches("dining", [])
        assert prefs.searches() == {"city": [search("b", "Free this weekend", freeOnly=True)]}

    def test_malformed_ones_are_dropped_and_duplicates_kept_once(self):
        kept = prefs.put_searches("kitchen", [
            search("a", "  Quick   vegetarian ", cat="Vegetarian"),
            search("b", "quick vegetarian", cat="Other"),       # same name
            search("a", "Another", cat="Other"),                # same id
            {"id": "c", "name": "", "value": {}},               # no name
            {"id": "d", "name": "Not filters", "value": "x"},   # value not an object
            search("e", "Huge", q="x" * 3000),                  # not a handful of filters
        ])
        assert kept == [search("a", "Quick vegetarian", cat="Vegetarian")]

    def test_at_most_twelve(self):
        kept = prefs.put_searches("dining", [search(str(n), f"S{n}") for n in range(20)])
        assert [s["id"] for s in kept] == [str(n) for n in range(12)]

    def test_a_section_without_searches_is_refused(self):
        with pytest.raises(ValueError):
            prefs.put_searches("nonsense", [])
        with pytest.raises(ValueError):
            prefs.put_searches("dining", {"a": 1})


class TestSentLayouts:
    def test_kept_with_who_sent_it_and_when(self):
        at = datetime(2026, 11, 2, 9, 30, tzinfo=timezone.utc)
        prefs.send_layout("home", ["kitchen", "dining", "city"], ["city"], "iPhone", now=at)
        assert prefs.layouts() == {"home": {"order": ["kitchen", "dining", "city"], "hidden": ["city"],
                                            "from": "iPhone", "at": "2026-11-02T09:30:00+00:00"}}

    def test_a_later_send_replaces_only_its_own_scope(self):
        prefs.send_layout("home", ["a", "b"], [], "Mac")
        prefs.send_layout("money:overview", ["safe", "recent"], [], "iPhone")
        prefs.send_layout("home", ["b", "a"], [], "iPhone")
        layouts = prefs.layouts()
        assert layouts["home"]["order"] == ["b", "a"]
        assert layouts["money:overview"]["from"] == "iPhone"

    def test_hidden_must_be_in_the_order_and_ids_must_be_plain(self):
        entry = prefs.send_layout("home", ["a", "a", "B!", "b"], ["b", "zzz"], "Mac")
        assert (entry["order"], entry["hidden"]) == (["a", "b"], ["b"])

    @pytest.mark.parametrize("scope", ["", "Home", "../x", "a" * 41, None])
    def test_a_scope_that_is_not_a_plain_name_is_refused(self, scope):
        with pytest.raises(ValueError):
            prefs.send_layout(scope, ["a"], [], "Mac")

    def test_an_empty_order_is_refused(self):
        with pytest.raises(ValueError):
            prefs.send_layout("home", [], [], "Mac")


class TestDeviceName:
    @pytest.mark.parametrize("ua,name", [
        ("Mozilla/5.0 (iPhone; CPU iPhone OS 27_0 like Mac OS X)", "iPhone"),
        ("Mozilla/5.0 (Macintosh; Intel Mac OS X 15_0)", "Mac"),
        ("Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Windows computer"),
        ("", "A device"),
        (None, "A device"),
    ])
    def test_named_from_the_user_agent(self, ua, name):
        assert prefs.device_name(ua) == name


class TestEachPersonHasAProfile:
    """2026-11-11: the owner's partner signs in, and what she hides, arranges or
    colors is hers. Every read and write is for one person, `me` or `partner`."""

    def test_what_one_saves_the_other_never_sees_and_never_overwrites(self):
        accents.put({"dining": "teal"}, "me")
        accents.put({"dining": "amber", "city": "blue"}, "partner")
        assert accents.get("me") == {"dining": "teal"}
        assert accents.get("partner") == {"dining": "amber", "city": "blue"}

        prefs.put_searches("dining", [search("a", "Hers", cuisine="Thai")], "partner")
        assert prefs.searches("me") == {}
        prefs.put_searches("dining", [search("b", "His", cuisine="Ramen")], "me")
        assert prefs.searches("partner") == {"dining": [search("a", "Hers", cuisine="Thai")]}
        prefs.put_searches("dining", [], "partner")                 # she clears hers
        assert prefs.searches("me") == {"dining": [search("b", "His", cuisine="Ramen")]}

        prefs.send_layout("home", ["a", "b"], ["b"], "iPhone", person="partner")
        assert prefs.layouts("me") == {}
        prefs.send_layout("home", ["b", "a"], [], "Mac", person="me")
        assert prefs.layouts("partner")["home"]["order"] == ["a", "b"]
        assert prefs.layouts("me")["home"]["order"] == ["b", "a"]

    def test_a_person_that_is_neither_is_refused_not_read_as_the_owner(self):
        for bad in ("owner", "both", "", None, "ME", "me ", "partner;--"):
            with pytest.raises(ValueError):
                accents.get(bad)
            with pytest.raises(ValueError):
                accents.put({}, bad)
            with pytest.raises(ValueError):
                prefs.searches(bad)
            with pytest.raises(ValueError):
                prefs.put_searches("dining", [], bad)
            with pytest.raises(ValueError):
                prefs.layouts(bad)
            with pytest.raises(ValueError):
                prefs.send_layout("home", ["a"], [], "Mac", person=bad)

    def test_a_partner_read_writes_no_file(self, data_dir):
        assert accents.get("partner") == {} and prefs.layouts("partner") == {}
        assert not (data_dir / "prefs.db").exists()


class TestBeforeThereWerePeople:
    """The table had one row per key. It is brought to one row per person and
    key, and every row that was there is the owner's, value for value."""

    def seed_old_table(self, data_dir, rows):
        import sqlite3

        conn = sqlite3.connect(str(data_dir / "prefs.db"))
        conn.execute("CREATE TABLE prefs (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.executemany("INSERT INTO prefs (key, value) VALUES (?, ?)", rows)
        conn.commit()
        conn.close()

    ROWS = [
        ("accents", '{"dining": "teal", "money": "indigo"}'),
        ("saved-searches", '{"dining": [{"id": "a", "name": "Thai", "value": {"cuisine": "Thai"}}]}'),
        ("layouts", '{"home": {"order": ["kitchen", "dining"], "hidden": ["dining"], "from": "iPhone", '
                    '"at": "2026-11-02T10:00:00+00:00"}}'),
    ]

    def test_his_values_are_what_they_were_and_hers_start_empty(self, data_dir):
        self.seed_old_table(data_dir, self.ROWS)
        assert accents.get("me") == {"dining": "teal", "money": "indigo"}
        assert prefs.searches("me") == {"dining": [search("a", "Thai", cuisine="Thai")]}
        assert prefs.layouts("me")["home"] == {"order": ["kitchen", "dining"], "hidden": ["dining"],
                                               "from": "iPhone", "at": "2026-11-02T10:00:00+00:00"}
        assert accents.get("partner") == {} and prefs.searches("partner") == {} and prefs.layouts("partner") == {}

    def test_the_table_is_migrated_once_and_not_by_a_read_alone_of_a_missing_file(self, data_dir):
        import sqlite3

        self.seed_old_table(data_dir, self.ROWS)
        accents.get("me")
        accents.get("me")                                                   # a second open does nothing more
        conn = sqlite3.connect(str(data_dir / "prefs.db"))
        assert [r[1] for r in conn.execute("PRAGMA table_info(prefs)")] == ["person", "key", "value"]
        assert conn.execute("SELECT person, key FROM prefs ORDER BY key").fetchall() == [
            ("me", "accents"), ("me", "layouts"), ("me", "saved-searches")]
        assert not conn.execute("SELECT name FROM sqlite_master WHERE name = 'prefs_before_people'").fetchall()

    def test_a_write_after_the_migration_lands_under_the_right_person(self, data_dir):
        self.seed_old_table(data_dir, self.ROWS)
        accents.put({"city": "blue"}, "partner")
        accents.put({"dining": "green"}, "me")
        assert accents.get("partner") == {"city": "blue"}
        assert accents.get("me") == {"dining": "green"}
        assert prefs.searches("me")["dining"][0]["name"] == "Thai"          # the other keys are untouched
