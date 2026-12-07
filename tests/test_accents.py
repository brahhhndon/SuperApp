"""Section colors kept on the server (core/accents.py)."""

from __future__ import annotations

import pathlib
import re

import pytest

from core import accents

SWATCHES_JS = pathlib.Path(__file__).resolve().parents[1] / "web" / "src" / "shared" / "swatches.js"


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    return tmp_path


class TestTheListIsWrittenOnce:
    def test_the_ids_and_each_sections_own_match_swatches_js(self):
        """The image ships only the built frontend, so the server keeps its own
        copy of the list; a swatch only one side knew would paint nothing or be
        dropped on save."""
        text = SWATCHES_JS.read_text(encoding="utf-8")
        ids = tuple(re.findall(r"\{\s*id:\s*'([a-z]+)'", text))
        block = re.search(r"DEFAULT_SWATCH\s*=\s*\{([^}]*)\}", text).group(1)
        defaults = dict(re.findall(r"([a-z]+):\s*'([a-z]+)'", block))
        assert ids == accents.SWATCH_IDS
        assert defaults == accents.DEFAULTS


class TestKeeping:
    def test_nothing_chosen_is_an_empty_set_and_writes_no_file(self, data_dir):
        assert accents.get() == {}
        assert not (data_dir / "prefs.db").exists()

    def test_a_choice_is_kept(self):
        assert accents.put({"dining": "teal", "trip": "amber"}) == {"dining": "teal", "trip": "amber"}
        assert accents.get() == {"dining": "teal", "trip": "amber"}

    def test_a_whole_set_replaces_the_last(self):
        accents.put({"dining": "teal"})
        accents.put({"city": "sky"})
        assert accents.get() == {"city": "sky"}

    def test_a_sections_own_color_is_stored_as_absence(self):
        assert accents.put({"dining": "rose", "kitchen": "lime"}) == {"kitchen": "lime"}

    def test_unknown_sections_and_swatches_are_dropped_not_refused(self):
        """An older page that knows fewer swatches can still save the rest."""
        assert accents.put({"dining": "chartreuse", "garden": "teal", "city": "red"}) == {"city": "red"}

    def test_not_an_object_is_refused(self):
        with pytest.raises(ValueError):
            accents.put(["dining", "teal"])


SHARE_COLORS_JS = pathlib.Path(__file__).resolve().parents[1] / "web" / "src" / "shared" / "shareColors.js"


class TestMoneysShareColors:
    """The colors of mine / the partner's / joint (2026-11-11): each person's own, kept with the section colors."""

    def test_the_keys_and_choices_match_sharecolors_js(self):
        text = SHARE_COLORS_JS.read_text(encoding="utf-8")
        keys = tuple(re.findall(r"'(share-[a-z]+)'", re.search(r"SHARE_KEYS\s*=\s*\[([^\]]*)\]", text).group(1)))
        gray = re.search(r"SHARE_GRAY\s*=\s*'([a-z]+)'", text).group(1)
        assert keys == accents.SHARES and gray == accents.SHARE_GRAY
        assert accents.SHARE_CHOICES == accents.SWATCH_IDS + (gray,)

    def test_a_choice_is_kept_beside_the_section_colors(self):
        saved = accents.put({"dining": "teal", "share-me": "violet", "share-both": "gray"})
        assert saved == {"dining": "teal", "share-me": "violet", "share-both": "gray"}
        assert accents.get() == saved

    def test_a_share_with_no_choice_is_absence_for_both_people(self):
        """The default is the same for each of them: nothing is stored until someone picks."""
        assert accents.get(accents.ME) == {} and accents.get(accents.PARTNER) == {}
        accents.put({"dining": "teal"}, accents.PARTNER)
        assert not any(k in accents.get(accents.PARTNER) for k in accents.SHARES)

    def test_unknown_shares_and_choices_are_dropped_not_refused(self):
        assert accents.put({"share-me": "mauve", "share-nobody": "teal", "share-partner": "sky"}) == {"share-partner": "sky"}

    def test_two_shares_never_hold_one_color_the_first_keeps_it(self):
        assert accents.put({"share-me": "blue", "share-partner": "blue", "share-both": "gray"}) == {
            "share-me": "blue", "share-both": "gray"}

    def test_each_persons_choice_is_theirs_both_ways(self):
        accents.put({"share-me": "violet"}, accents.ME)
        assert accents.get(accents.PARTNER) == {}                                   # hers did not start from his
        accents.put({"share-partner": "amber", "share-both": "gray"}, accents.PARTNER)
        assert accents.get(accents.ME) == {"share-me": "violet"}                    # hers did not move his
        assert accents.get(accents.PARTNER) == {"share-partner": "amber", "share-both": "gray"}
        accents.put({}, accents.PARTNER)                                            # clearing hers clears only hers
        assert accents.get(accents.ME) == {"share-me": "violet"} and accents.get(accents.PARTNER) == {}

    def test_a_person_that_is_neither_is_refused(self):
        with pytest.raises(ValueError):
            accents.put({"share-me": "violet"}, "someone")
