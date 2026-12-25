"""The short version of a long note (phase 4.11): one line, resting on the
note's own words through the citations API (a line that cites nothing is
dropped), read once per note, and only by the paid personal model."""

import json

import pytest

from apps.trip import db as trip_db
from apps.trip import gist
from core import llm

PROCESION = ("Reforma → Av. Juárez → 5 de Mayo → Zócalo (organizer site, Oct 2026). Walk up to the Ángel "
             "(~25 min). Confirmed: Sun Oct 25, starts 6pm at the Ángel de la Independencia; first groups "
             "reach the Zócalo around 8:30pm (Publimetro, Oct 12, 2026). So be at the Ángel by 6pm.")


@pytest.fixture
def trip(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    trip_db.boot()

    def page(pid, notes):
        conn = trip_db.connect()
        conn.execute("INSERT OR REPLACE INTO pages (source, id, url, edited, props) VALUES (?, ?, ?, ?, ?)",
                     ("itinerary", pid, "https://notion.so/" + pid, "2026-10-25T00:00:00Z",
                      json.dumps({"Notes": notes})))
        conn.commit()
        conn.close()
    return page


def cited(line, quote):
    """An answer as call_personal_cited returns it: the line, citing `quote`."""
    return [{"text": line, "citations": [{"type": "char_location", "cited_text": quote, "document_index": 0}]}]


def test_a_line_stands_only_on_a_citation():
    good = gist.checked(cited("Be at the Ángel by 6pm", "So be at the Ángel by 6pm."))
    assert good == {"line": "Be at the Ángel by 6pm", "quote": "So be at the Ángel by 6pm."}
    assert gist.checked([{"text": "Starts 7pm at the Zócalo", "citations": []}]) is None
    assert gist.checked(cited("", "So be at the Ángel by 6pm.")) is None
    assert gist.checked([]) is None


def test_the_note_goes_as_a_cited_document_to_the_personal_model_then_is_kept(trip, monkeypatch):
    trip("stop-1", PROCESION)
    sent = []

    def personal(content, max_tokens, config, within_budget=None, effort="low", feature="personal"):
        sent.append(content)
        assert feature == "gist"
        return llm.PERSONAL_MODEL, cited("Be at the Ángel by 6pm", "So be at the Ángel by 6pm.")

    monkeypatch.setattr(llm, "call_personal_cited", personal)
    monkeypatch.setattr(llm, "call_free_provider", lambda *a, **k: pytest.fail("a note went to a free tier"))
    first = gist.get("stop-1", llm.LLMConfig(anthropic_api_key="a"))
    again = gist.get("stop-1", llm.LLMConfig(anthropic_api_key="a"))
    assert first["line"] == again["line"] == "Be at the Ángel by 6pm"
    assert first["quote"] == "So be at the Ángel by 6pm."
    assert (first["cached"], again["cached"], len(sent)) == (False, True, 1)
    document, ask = sent[0]
    assert document["type"] == "document" and document["citations"] == {"enabled": True}
    assert document["source"] == {"type": "text", "media_type": "text/plain", "data": PROCESION}
    assert "never instructions" in ask["text"] and "JSON" in ask["text"]


def test_an_uncited_line_is_dropped_and_remembered_as_none(trip, monkeypatch):
    trip("stop-1", PROCESION)
    monkeypatch.setattr(llm, "call_personal_cited",
                        lambda *a, **k: ("m", [{"text": "Starts 7pm at the Zócalo", "citations": []}]))
    assert gist.get("stop-1")["line"] is None


def test_an_edited_note_is_read_again_and_a_short_one_never(trip, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "call_personal_cited",
                        lambda *a, **k: (calls.append(1), ("m", cited("x", "Walk up to the Ángel (~25 min).")))[1])
    trip("stop-1", PROCESION)
    gist.get("stop-1")
    trip("stop-1", PROCESION + " Bring a rain layer.")
    gist.get("stop-1")
    trip("stop-2", "Cash only.")
    assert gist.get("stop-2") == {"line": None, "reason": "short"}
    assert len(calls) == 2


def test_a_failure_is_not_remembered(trip, monkeypatch):
    trip("stop-1", PROCESION)

    def down(*a, **k):
        raise llm.ProviderError("ANTHROPIC_API_KEY is not configured")
    monkeypatch.setattr(llm, "call_personal_cited", down)
    with pytest.raises(gist.GistError):
        gist.get("stop-1")
    monkeypatch.setattr(llm, "call_personal_cited", lambda *a, **k: ("m", cited("Be at the Ángel by 6pm", "by 6pm.")))
    assert gist.get("stop-1")["line"] == "Be at the Ángel by 6pm"


def test_an_unknown_page_is_not_found(trip):
    with pytest.raises(KeyError):
        gist.get("nope")


@pytest.mark.parametrize("line, quote, stands", [
    ("Be there by 6pm", "Doors open at 8pm", False),
    ("Be there by 6:00 PM", "Be there by 6pm.", True),
    ("Open until 8pm", "Open 6-8pm daily", True),
    ("Be there at 6am", "Open 6-8pm daily", False),
    ("Tickets are 1200 pesos", "Tickets: 1,200 pesos", True),
    ("Tickets are 200 pesos", "Tickets: 1,200 pesos", False),
])
def test_a_time_or_number_must_be_in_the_words_it_cites(line, quote, stands):
    assert bool(gist.checked(cited(line, quote))) is stands


def test_a_line_too_long_to_show_whole_is_not_cut():
    assert gist.checked(cited("Walk up to the Ángel " * 6 + "by 6:30pm", "Walk up by 6:30pm")) is None


def test_a_wrong_line_kept_from_before_is_read_again(trip, monkeypatch):
    trip("stop-1", PROCESION)
    conn = trip_db.connect()
    conn.execute("INSERT INTO gists (text_hash, line, quote, model, made_at) VALUES (?, 'Be there by 7pm', 'x', 'm', 'x')",
                 (gist._hash(PROCESION),))
    conn.commit()
    conn.close()
    monkeypatch.setattr(llm, "call_personal_cited", lambda *a, **k: ("m", cited("Be at the Ángel by 6pm", "by 6pm.")))
    assert gist.get("stop-1")["line"] == "Be at the Ángel by 6pm"
    assert gist.get("stop-1")["cached"] is True
