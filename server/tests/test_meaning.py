"""Search by meaning, with a stand-in for Gemini's embeddings.

The stand-in turns text into a vector of the words it shares with a small
vocabulary of related words, so "taco" and "taqueria" land close, as a real
embedding would put them. What is pinned: the index sends only what changed,
paced; a failure part way keeps what landed; the nearest are added after the
word matches and never repeat one; a search without a key or with Gemini down
still answers.
"""

from __future__ import annotations

import math

import pytest

from core import llm
from server import meaning

GROUPS = [("taco", "taqueria", "tacos", "al pastor"), ("museum", "museo", "gallery", "frida"),
          ("sushi", "omakase", "japanese"), ("salmon", "fish", "rice"), ("jazz", "music", "show")]


def fake_vector(text: str):
    query = text.startswith("task: search result")
    text = text.lower()
    v = [float(any(word in text for word in group)) for group in GROUPS]
    # A little weight of its own, on a side queries and things do not share,
    # so two texts with none of the words are not each other's nearest.
    v += [0.0, 0.05] if query else [0.05, 0.0]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


@pytest.fixture
def index(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("LOCAL_EMBED_URL", raising=False)
    monkeypatch.setattr(meaning, "PACE_SECONDS", 0)
    monkeypatch.setattr(meaning, "_queries", {})
    monkeypatch.setattr(meaning, "refresh_soon", lambda: None)
    sent = []

    def embed(texts, config, timeout=None):
        sent.append(list(texts))
        return [fake_vector(t) for t in texts]

    monkeypatch.setattr(llm, "embed", embed)
    things = {
        "dining": [meaning.thing("dining", "restaurant", "Cosme", "Flatiron · Mexican", "restaurant", "Mexican")],
        "kitchen": [meaning.thing("kitchen", "recipe", "Salmon rice bowls", "Dinner", "recipe", "salmon")],
        "city": [],
        "trip": [meaning.thing("trip", "place", "Taqueria Orinoco", "Restaurants · Roma Norte", "Restaurants",
                               "Roma Norte", "tacos"),
                 meaning.thing("trip", "place", "Museo Frida Kahlo", "Museums · Coyoacán", "Museums")],
    }
    monkeypatch.setattr(meaning, "SOURCES", {k: (lambda personal=False, v=v: list(v)) for k, v in things.items()})
    return sent, things


class TestTheIndex:
    def test_sends_only_what_changed(self, index):
        sent, things = index
        assert meaning.refresh()["sent"] == 4
        assert meaning.refresh()["sent"] == 0
        things["dining"][0] = meaning.thing("dining", "restaurant", "Cosme", "Flatiron", "restaurant", "Mexican",
                                            "tacos")
        assert meaning.refresh() == {"sent": 1, "removed": 0, "total": 4}

    def test_paced_in_batches_under_the_free_tiers_minute(self, index, monkeypatch):
        sent, _ = index
        monkeypatch.setattr(meaning, "PER_MINUTE", 3)
        meaning.refresh()
        assert [len(batch) for batch in sent] == [3, 1]

    def test_a_quota_part_way_keeps_what_landed(self, index, monkeypatch):
        sent, _ = index
        monkeypatch.setattr(meaning, "PER_MINUTE", 2)
        calls = []

        def embed(texts, config, timeout=None):
            calls.append(texts)
            if len(calls) == 2:
                raise llm.ProviderError("quota", 429)
            return [fake_vector(t) for t in texts]

        monkeypatch.setattr(llm, "embed", embed)
        with pytest.raises(llm.ProviderError):
            meaning.refresh()
        monkeypatch.setattr(llm, "embed", lambda texts, config, timeout=None: [fake_vector(t) for t in texts])
        assert meaning.refresh()["sent"] == 2                 # only the two that did not land

    def test_a_thing_gone_from_its_section_leaves(self, index):
        _, things = index
        meaning.refresh()
        things["trip"].pop()
        assert meaning.refresh()["removed"] == 1

    def test_a_section_that_cannot_be_read_keeps_its_things(self, index, monkeypatch):
        meaning.refresh()

        def broken(personal=False):
            raise RuntimeError("the trip database is locked")

        monkeypatch.setitem(meaning.SOURCES, "trip", broken)
        assert meaning.refresh()["removed"] == 0


class TestNearest:
    def test_finds_what_the_words_would_not(self, index):
        meaning.refresh()
        found = meaning.nearest("taco place in Roma")
        assert found["ok"] and [h["title"] for h in found["hits"]["trip"]] == ["Taqueria Orinoco"]
        hit = found["hits"]["trip"][0]
        assert hit["how"] == "meaning" and hit["score"] > meaning.THRESHOLD

    def test_only_what_stands_clear_of_the_rest(self, index, monkeypatch):
        """The live index's scores are bunched (0.55-0.80): a hit must be
        within BAND of the best, not merely over the floor."""
        _, things = index
        things["dining"].append(meaning.thing("dining", "restaurant", "Tacos at the Met", "Upper East Side",
                                              "tacos", "museum"))
        meaning.refresh()
        monkeypatch.setattr(meaning, "BAND", 0.5)
        loose = meaning.nearest("tacos at the museum", threshold=0.1)["hits"]
        monkeypatch.setattr(meaning, "BAND", 0.01)
        meaning._queries.clear()
        tight = meaning.nearest("tacos at the museum", threshold=0.1)["hits"]
        assert sum(map(len, loose.values())) > sum(map(len, tight.values())) >= 1

    def test_something_unrelated_finds_nothing(self, index):
        meaning.refresh()
        assert meaning.nearest("plumbing supplies")["hits"] == {}

    def test_a_query_is_asked_once(self, index):
        sent, _ = index
        meaning.refresh()
        before = len(sent)
        meaning.nearest("the frida museum")
        meaning.nearest("The Frida museum")
        assert len(sent) == before + 1

    def test_without_a_key_or_with_gemini_down_it_says_so(self, index, monkeypatch):
        meaning.refresh()
        monkeypatch.setenv("GEMINI_API_KEY", "")
        assert meaning.nearest("tacos") == {"ok": False, "hits": {}, "note": "GEMINI_API_KEY is not set"}
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")

        def down(texts, config, timeout=None):
            raise llm.ProviderError("Gemini is down", 503)

        monkeypatch.setattr(llm, "embed", down)
        assert meaning.nearest("tacos al pastor")["ok"] is False

    def test_too_short_to_mean_anything(self, index):
        assert meaning.nearest("ta") == {"ok": True, "hits": {}, "note": ""}


def test_merge_puts_word_matches_first_and_never_twice():
    words = {"trip": [{"title": "Taqueria Orinoco", "how": None}], "dining": []}
    found = {"trip": [{"title": "taqueria orinoco"}, {"title": "El Califa"}, {"title": "Los Cocuyos"}],
             "dining": [{"title": "Cosme"}]}
    merged = meaning.merge(words, found, limit=1)
    assert [r["title"] for r in merged["trip"]] == ["Taqueria Orinoco", "El Califa"]
    assert [r["title"] for r in merged["dining"]] == ["Cosme"]


def test_a_things_words_are_its_public_fields_with_the_task_in_front():
    t = meaning.thing("trip", "place", "Nicos", "Restaurants · Azcapotzalco", "Restaurants", "Azcapotzalco", None)
    assert t["text"] == "title: Nicos | text: Restaurants · Azcapotzalco"


class TestTheOnServerEmbedder:
    """LOCAL_EMBED_URL set (the `embedder` service): nothing leaves the box,
    so personal words are indexed; Gemini is never its stand-in; an index one
    embedder built is never read with the other's vectors."""

    @pytest.fixture
    def local(self, index, monkeypatch):
        sent, things = index
        asked = []

        def tipped(personal=False):
            asked.append(personal)
            extra = ("ask for the corner booth",) if personal else ()
            return [meaning.thing("dining", "restaurant", "Cosme", "Flatiron · Mexican", "restaurant", "Mexican",
                                  *extra)]

        monkeypatch.setitem(meaning.SOURCES, "dining", tipped)
        monkeypatch.setenv("LOCAL_EMBED_URL", "http://embedder:8080")
        return sent, asked

    def test_personal_words_are_indexed_only_on_the_server(self, local, monkeypatch):
        sent, asked = local
        meaning.refresh()
        assert asked == [True] and "corner booth" in " ".join(sum(sent, []))
        monkeypatch.setenv("LOCAL_EMBED_URL", "")
        sent.clear()
        meaning.refresh()
        assert asked == [True, False] and "corner booth" not in " ".join(sum(sent, []))

    def test_a_move_between_embedders_starts_the_index_over(self, local, monkeypatch):
        sent, _ = local
        assert meaning.refresh()["sent"] == 4
        assert meaning.refresh()["sent"] == 0
        monkeypatch.setenv("LOCAL_EMBED_URL", "")          # back to Gemini: every vector is remade
        assert meaning.refresh()["sent"] == 4
        conn = meaning._connect()
        try:
            texts = [r[0] for r in conn.execute("SELECT id FROM things")]
        finally:
            conn.close()
        assert len(texts) == 4

    def test_an_index_the_other_embedder_built_is_not_read(self, local, monkeypatch):
        monkeypatch.setenv("LOCAL_EMBED_URL", "")
        meaning.refresh()                                    # Gemini's vectors
        monkeypatch.setenv("LOCAL_EMBED_URL", "http://embedder:8080")
        assert meaning.nearest("taco place in Roma") == {"ok": False, "hits": {},
                                                         "note": "the index is still being built"}
        meaning.refresh()
        assert meaning.nearest("taco place in Roma")["ok"] is True

    def test_a_fresh_index_from_the_other_embedder_is_rebuilt(self, local, monkeypatch):
        monkeypatch.setenv("LOCAL_EMBED_URL", "")
        meaning.refresh()                                    # fresh, and Gemini's
        started = []

        class Thread:
            def __init__(self, target, name, daemon):
                self.name = name

            def start(self):
                started.append(self.name)

        monkeypatch.setattr(meaning.threading, "Thread", Thread)
        monkeypatch.setattr(meaning, "_refreshing", meaning.threading.Event())
        monkeypatch.setattr(meaning, "_last_try", [0.0])
        _real_refresh_soon()
        assert started == []                                 # fresh and current: left alone
        monkeypatch.setenv("LOCAL_EMBED_URL", "http://embedder:8080")
        _real_refresh_soon()
        assert started == ["meaning-refresh"]

    def test_not_paced_like_the_free_tier(self, local, monkeypatch):
        sent, _ = local
        monkeypatch.setattr(meaning, "PACE_SECONDS", 3600)  # a sleep would hang the test
        monkeypatch.setattr(llm, "LOCAL_EMBED_BATCH", 3)
        meaning.refresh()
        assert [len(batch) for batch in sent] == [3, 1]

    def test_one_text_the_embedder_refuses_fails_alone(self, local, monkeypatch):
        """Second review Nov 20, #1: llama-server fails the whole request when
        one input is longer than a slot, and refresh raised out of its loop, so
        one long recipe kept it and every later chunk out of the index on
        every refresh."""
        monkeypatch.setattr(llm, "LOCAL_EMBED_BATCH", 32)
        calls = []

        def embed(texts, config, timeout=None):
            calls.append(list(texts))
            if any("Frida" in t for t in texts):
                raise llm.ProviderError("input (2101 tokens) is too large to process", 500)
            return [fake_vector(t) for t in texts]

        monkeypatch.setattr(llm, "embed", embed)
        assert meaning.refresh()["sent"] == 3
        assert len(calls) == 1 + 4                           # the batch, then each alone
        monkeypatch.setattr(llm, "embed", lambda texts, config, timeout=None: [fake_vector(t) for t in texts])
        assert meaning.refresh()["sent"] == 1                # the refused one is tried again

    def test_an_embedder_that_is_down_still_raises(self, local, monkeypatch):
        def down(texts, config, timeout=None):
            raise llm.ProviderError("connection refused")

        monkeypatch.setattr(llm, "embed", down)
        with pytest.raises(llm.ProviderError):
            meaning.refresh()

    def test_its_own_floor_and_band(self, local, monkeypatch):
        meaning.refresh()
        monkeypatch.setattr(meaning, "LOCAL_THRESHOLD", 0.999)
        assert meaning.nearest("taco place in Roma")["hits"] == {}
        monkeypatch.setattr(meaning, "LOCAL_THRESHOLD", 0.1)
        meaning._queries.clear()
        assert [h["title"] for h in meaning.nearest("taco place in Roma")["hits"]["trip"]] == ["Taqueria Orinoco"]

    def test_a_query_vector_is_kept_per_embedder(self, local, monkeypatch):
        sent, _ = local
        queries = lambda: sum(1 for batch in sent for t in batch if t.startswith("task: search result"))
        meaning.refresh()
        meaning.nearest("the frida museum")
        meaning.nearest("the frida museum")
        assert queries() == 1
        monkeypatch.setenv("LOCAL_EMBED_URL", "")
        meaning.refresh()
        meaning.nearest("the frida museum")                  # Gemini's vector, not the embedder's
        assert queries() == 2

    def test_career_is_indexed_only_on_the_server(self, monkeypatch):
        from apps.career import repo as career_repo

        monkeypatch.setattr(career_repo, "profile", lambda: {"roles": [
            {"company": "Zyntrax", "title": "Director of Growth", "started_on": "2024-01",
             "achievements": [{"body": "Grew paid signups 40% in two quarters"}, {"body": "old", "archived": True}]},
            {"company": "Gone Co", "title": "Analyst", "archived": True}]})
        assert meaning._career() == []
        things = meaning._career(personal=True)
        assert [(t["kind"], t["title"]) for t in things] == [
            ("role", "Zyntrax — Director of Growth"), ("achievement", "Grew paid signups 40% in two quarters")]
        assert things[1]["subtitle"] == "Zyntrax — Director of Growth"


_real_refresh_soon = meaning.refresh_soon


def test_a_things_words_are_cut_by_words_not_characters():
    """Review Nov 20, L5: a 1,200-character slice let long notes push a recipe's
    ingredients, the words "something with miso" is found by, out of the index."""
    notes = "a long note about weeknight cooking " * 60          # 360 words, ~2,100 characters
    item = meaning.thing("kitchen", "recipe", "Glazed cod", "", "Dinner", notes, "white miso, cod, mirin")
    assert "white miso" in item["text"]
    cut = meaning.thing("kitchen", "recipe", "Long", "", "word " * (meaning.MAX_WORDS + 50), "miso")
    assert len(cut["text"].split("text: ", 1)[1].split()) == meaning.MAX_WORDS
    assert "miso" not in cut["text"]


def test_a_things_text_fits_one_embedder_slot():
    """Second review Nov 20, #1: 1,200 words could pass the 2,048 tokens a slot
    holds. The word cut leaves room at Gemma's ~1.7 tokens a word, and the
    character ceiling catches long strings without spaces."""
    assert meaning.MAX_WORDS * 1.7 + 20 < 2048 * 0.9
    lines = meaning.thing("kitchen", "recipe", "Big", "", "2 ½ cups (300 g) flour, " * 400)
    assert len(lines["text"].split("text: ", 1)[1].split()) == meaning.MAX_WORDS
    unbroken = meaning.thing("kitchen", "recipe", "Pasted", "", "https://example.com/" + "x" * 20000)
    assert len(unbroken["text"]) == meaning.MAX_CHARS


def test_two_searches_evicting_at_once_do_not_collide(monkeypatch):
    """Review Nov 20: two threadpool requests could pop the same oldest query
    and one raised KeyError, losing that search's meaning hits."""
    import threading
    import time

    class SlowPop(dict):
        def pop(self, key, *default):
            time.sleep(0.05)                          # both threads are inside the eviction now
            return dict.pop(self, key, *default)

    monkeypatch.setattr(meaning, "_queries", SlowPop({"old": [0.0]}))
    monkeypatch.setattr(meaning, "_QUERIES_KEPT", 1)
    both = threading.Barrier(2)

    def embed(texts, config, timeout=None):
        both.wait(5)
        return [[1.0]]

    monkeypatch.setattr(llm, "embed", embed)
    errors = []

    def search(term):
        try:
            meaning._query_vector(term, llm.LLMConfig())
        except Exception as exc:                      # noqa: BLE001 — the point of the test
            errors.append(exc)

    threads = [threading.Thread(target=search, args=(t,)) for t in ("miso", "cod")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert errors == []

class TestTheMeasuredFloor:
    """The on-server floor and band, pinned to the scores they were set from (Nov 19, 4b7be36f).

    scripts/meaning-calibrate.py on the live index: four cookie recipes at 0.39-0.43 for "cookies",
    the trip's jazz clubs at 0.37-0.42 for "jazz show", nonsense at 0.31 and below. The first guess,
    0.45, showed nothing for either real query, and the mechanism test above passes at any value.
    Fixed vectors give each thing exactly its measured score: the query is [1, 0], a thing scoring s
    is [s, sqrt(1 - s^2)]."""

    @pytest.fixture
    def scored(self, index, monkeypatch):
        monkeypatch.setenv("LOCAL_EMBED_URL", "http://embedder:8080")
        monkeypatch.setattr(meaning, "_query_vector", lambda term, config: [1.0, 0.0])

        def build(query, scores):
            conn = meaning._connect()
            try:
                conn.execute("DELETE FROM things")
                for i, (title, s) in enumerate(scores):
                    conn.execute("INSERT INTO things VALUES (?, 'kitchen', 'recipe', ?, '', ?, ?)",
                                 (str(i), title, str(i), meaning._pack([s, math.sqrt(1 - s * s)])))
                conn.execute("INSERT OR REPLACE INTO meta VALUES ('backend', 'local')")
                conn.commit()
            finally:
                conn.close()
            got = meaning.nearest(query, limit=10)
            assert got["ok"], got
            return [h["title"] for h in got["hits"].get("kitchen", [])]

        return build

    def test_cookies_keep_all_four_recipes(self, scored):
        assert scored("cookies", [("Brown butter", 0.43), ("Oatmeal", 0.42), ("Shortbread", 0.40), ("Snickerdoodle", 0.39)]) == [
            "Brown butter", "Oatmeal", "Shortbread", "Snickerdoodle"]

    def test_jazz_show_finds_the_clubs(self, scored):
        assert scored("jazz show", [("Zinc Bar", 0.42), ("Smalls", 0.38), ("Mezzrow", 0.37)]) == ["Zinc Bar", "Smalls", "Mezzrow"]

    def test_nonsense_finds_nothing(self, scored):
        assert scored("purple elbow gravity", [("Anything", 0.31), ("Else", 0.28)]) == []
