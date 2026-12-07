"""The weekly shopping list, pushed rather than opened.

The point of the test is the shape agreement: the job reads `items` and
`meals` off the route's own response, and a rename there should break this
rather than silently send an empty list that reads as a quiet week.
"""

from __future__ import annotations

import datetime

import pytest

from kitchen import main


def test_it_reads_the_shape_the_route_returns(monkeypatch):
    sent = {}
    monkeypatch.setattr(main, "_env_flag", lambda *a, **k: True)

    from core import notify
    from kitchen.routers import planner

    monkeypatch.setattr(notify, "send",
                        lambda title, body, **kw: sent.update(title=title, body=body) or True)
    monkeypatch.setattr(planner, "shopping_list", lambda **kw: {
        "start": "2026-09-25", "end": "2026-10-01", "meals": 3,
        "alreadyHave": 2, "withoutRecipe": [],
        "items": [{"item": "2 cups flour", "forMeals": ["Focaccia"]},
                  {"item": "anchovies", "forMeals": ["Puttanesca", "Caesar"]}],
    })

    message = main.run_weekly_shopping_list()

    assert "2 item(s)" in message and "3 planned meal(s)" in message
    assert "2 cups flour  (Focaccia)" in sent["body"]
    assert "anchovies  (Puttanesca, Caesar)" in sent["body"]


def test_nothing_to_buy_is_said_not_sent(monkeypatch):
    """A notification that arrives every Sunday saying "nothing" is one you
    stop reading — which is the one you needed on the week it mattered."""
    from core import notify
    from kitchen.routers import planner

    calls = []
    monkeypatch.setattr(notify, "send", lambda *a, **k: calls.append(a) or True)
    monkeypatch.setattr(planner, "shopping_list", lambda **kw: {
        "start": "2026-09-25", "end": "2026-10-01", "meals": 0,
        "alreadyHave": 0, "withoutRecipe": [], "items": [],
    })

    message = main.run_weekly_shopping_list()
    assert "nothing to buy" in message
    assert calls == []


def test_it_asks_for_the_week_it_is_shopping_for(monkeypatch):
    """Tomorrow through the following Sunday — the week you are buying for,
    not the one ending today."""
    asked = {}
    from kitchen.routers import planner
    from core import notify

    monkeypatch.setattr(notify, "send", lambda *a, **k: True)
    monkeypatch.setattr(planner, "shopping_list",
                        lambda **kw: asked.update(kw) or {
                            "start": kw["start"], "end": kw["end"], "meals": 0,
                            "alreadyHave": 0, "withoutRecipe": [], "items": []})

    # The day passed in, not date.today() read twice: the job and the test read it apart, and a run that
    # straddled midnight failed (review 2026-11-20).
    main.run_weekly_shopping_list(today=datetime.date(2026, 11, 20))

    first = datetime.date.fromisoformat(asked["start"])
    last = datetime.date.fromisoformat(asked["end"])
    assert first == datetime.date(2026, 11, 21)
    assert (last - first).days == 6


def test_a_renamed_key_breaks_loudly(monkeypatch):
    """Read as written, with no fallback. A fallback would paper over a rename
    and send an empty list that looks exactly like a quiet week."""
    from kitchen.routers import planner

    monkeypatch.setattr(planner, "shopping_list", lambda **kw: {"needed": [], "planned": 0})
    with pytest.raises(KeyError):
        main.run_weekly_shopping_list()
