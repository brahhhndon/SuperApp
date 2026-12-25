"""Reading a menu photo (phase 4.10): the model's rows tidied to four fields,
prices only when they are numbers, and the photo never kept."""

import pytest

from apps.trip import menu
from core import llm


def test_rows_keep_four_fields_and_prices_only_as_numbers():
    rows = menu.tidy([
        {"original": "Tacos al pastor", "english": "Spit-roasted pork tacos", "price": 85,
         "section": "Tacos", "ask": "", "extra": "dropped"},
        {"original": "Pescado a la talla", "english": "Grilled fish, red and green", "price": "$520.00",
         "ask": "sold by weight"},
        {"original": "Huachinango", "english": "Red snapper", "price": "market price"},
        {"english": "no name, not a dish"},
        "not a row",
        {"original": "  Mezcal   Espadín  ", "price": True},
    ])
    assert [r["original"] for r in rows] == ["Tacos al pastor", "Pescado a la talla", "Huachinango", "Mezcal Espadín"]
    assert [r["price"] for r in rows] == [85.0, 520.0, None, None]
    assert set(rows[0]) == {"original", "english", "price", "section", "ask"}
    assert rows[1]["ask"] == "sold by weight"


def test_a_photo_that_is_not_one_is_refused_before_any_call(monkeypatch):
    called = []
    monkeypatch.setattr(llm, "call_gemini_vision", lambda *a, **k: called.append(1))
    with pytest.raises(menu.MenuError, match="photo"):
        menu.read(b"%PDF", "application/pdf", llm.LLMConfig(gemini_api_key="g"))
    with pytest.raises(menu.MenuError, match="over 8 MB"):
        menu.read(b"x" * (menu.MAX_BYTES + 1), "image/jpeg", llm.LLMConfig(gemini_api_key="g"))
    assert called == []


def test_a_read_returns_the_rows_and_which_model(monkeypatch):
    monkeypatch.setattr(llm, "call_gemini_vision",
                        lambda prompt, image, mime, max_tokens, config, feature="vision": ("gemini-3.8-flash",
                                                                        [{"original": "Sopa de lima", "price": 120}], False))
    out = menu.read(b"\xff\xd8jpeg", "image/jpeg", llm.LLMConfig(gemini_api_key="g"))
    assert out["model"] == "gemini-3.8-flash"
    assert out["items"][0]["original"] == "Sopa de lima" and out["items"][0]["price"] == 120.0


def test_a_model_failure_says_so(monkeypatch):
    def down(*a, **k):
        raise llm.ProviderError("Gemini is down", 503)
    monkeypatch.setattr(llm, "call_gemini_vision", down)
    with pytest.raises(menu.MenuError, match="could not be read just now"):
        menu.read(b"\xff\xd8jpeg", "image/jpeg", llm.LLMConfig(gemini_api_key="g"))


@pytest.mark.parametrize("count, cut, partial", [(2, False, False), (2, True, True), (menu.MAX_ITEMS + 1, False, True)])
def test_a_list_that_stops_partway_says_so(monkeypatch, count, cut, partial):
    monkeypatch.setattr(llm, "call_gemini_vision",
                        lambda *a, **k: ("m", [{"original": "Dish {}".format(n)} for n in range(count)], cut))
    out = menu.read(b"\xff\xd8jpeg", "image/jpeg", llm.LLMConfig(gemini_api_key="g"))
    assert out["partial"] is partial and len(out["items"]) == min(count, menu.MAX_ITEMS)
