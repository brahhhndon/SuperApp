"""Mexico City's texts and clocks, byte for byte, before and after the trip's own config.

Per-trip config (2026-11-11): the time zone, the home pin, the currency, the city
named in model prompts and searches, and the meal times now come from the trip's
row (`apps/trip/config.py`), with Mexico City's values as the defaults. Mexico
City's row has nothing set, so everything it says and does must be exactly what
it was. `test_golden.py` holds the plan and the other payloads; this holds what
that one does not: the prompts and search queries it sends, the weather and
exchange-rate requests it makes, the meal-time windows, the calendar's location
line, the time zone it writes to Notion, and the digest and alert text.

`golden/config_texts.json` was recorded on the code as it was before the change
(`GOLDEN_RECORD=1 pytest apps/trip/tests/test_config_golden.py` writes it; never
record it to make a failing run pass).
"""

from __future__ import annotations

import json
import os
from datetime import date

import httpx
import pytest

from apps.trip import alerts, calendar_sync, digest, edits, hours, menu, outside, plan, research, when
from apps.trip.tests.test_golden import TODAY, snapshot  # noqa: F401  (the fixture)

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "config_texts.json")

PHRASES = [
    "late afternoon", "late lunch", "late morning", "early evening", "nightcap", "late", "breakfast", "brunch",
    "morning", "midday", "lunch", "afternoon", "aperitivo", "sunset", "dusk", "evening", "dinner", "night",
    "~6:30pm", "7–11pm", "9:00", "After", "", "Alt.", "Dinner at 8",
]


def _texts() -> dict:
    out: dict = {}
    out["stop_windows"] = {p: [list(w) if w else None, exact] for p in PHRASES for w, exact in [hours.stop_window(p)]}

    # The hours and events research: the prompt and the searches, as the code sends them.
    asked, searched = [], []

    def search(query, limit):
        searched.append(query)
        return [{"title": "Hours", "url": "https://e.x/h", "snippet": "Opening hours: Mon-Sat 9am-5pm. Open 31 de octubre 2026 a las 18:00."}]

    def ask(prompt):
        asked.append(prompt)
        return "test", []

    saved = (research.SEARCH, research.FETCH, research.ASK)
    research.SEARCH, research.FETCH, research.ASK = search, (lambda url: None), ask
    try:
        research.check_place({"id": "p1", "name": "Los Danzantes", "hours": "Tue-Sun 13:00-22:00", "zone": "Coyoacán"}, [])
        research.check_place({"id": "p2", "name": "Café Avellaneda", "hours": "", "zone": None}, [])
        research.find_events(date(2026, 10, 23), date(2026, 11, 2),
                             [{"name": "Ofrenda tour", "kind": "Día de Muertos", "date": "2026-10-31", "time": "6pm"}])
    finally:
        research.SEARCH, research.FETCH, research.ASK = saved
    out["research_prompts"] = asked
    out["research_queries"] = searched

    # The menu prompt.
    seen = []

    def vision(prompt, image, mime, max_tokens, config, feature=None):
        seen.append(prompt)
        return "test", [], False

    real_vision = menu.llm.call_gemini_vision
    menu.llm.call_gemini_vision = vision
    try:
        menu.read(b"\xff\xd8\xff", "image/jpeg", config=object())
    finally:
        menu.llm.call_gemini_vision = real_vision
    out["menu_prompt"] = seen

    # What the weather and exchange-rate feeds are asked.
    requests = []

    def handler(request):
        requests.append(str(request.url))
        if "frankfurter" in str(request.url):
            return httpx.Response(200, json={"rate": 0.0543, "date": "2026-10-28"})
        return httpx.Response(200, json={"daily": {"time": ["2026-10-28"], "temperature_2m_max": [75],
                                                   "temperature_2m_min": [55], "precipitation_probability_max": [20]},
                                         "hourly": {"time": ["2026-10-28T09:00"], "temperature_2m": [66],
                                                    "precipitation_probability": [10], "precipitation": [0.0]}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    weather = outside._fetch_weather(client)
    rate = outside._fetch_rate(client)
    out["outside"] = {"requests": requests, "weather": weather, "rate": rate}

    # The calendar's location line, and the zone a time is written to Notion in.
    out["calendar_locations"] = [
        calendar_sync._location({"address": "Calle 1, Roma"}),
        calendar_sync._location({"places": [{"name": "Pujol", "neighborhood": "Polanco"}]}),
        calendar_sync._location({"places": [{"name": "Pujol", "neighborhood": ""}]}),
        calendar_sync._location({"places": [{"name": "Pujol", "address": "Tennyson 133"}]}),
        calendar_sync._location({}),
    ]
    out["edit_date_value"] = [edits._date_value(date(2026, 10, 28), 19 * 60 + 30), edits._date_value(date(2026, 10, 28), None)]

    # The clock.
    out["when"] = {
        "zone": when.zone_name(),
        "now_zone": str(when.now().tzinfo),
        "local_utc": [str(x) for x in when.local("2026-10-29T01:30:00.000Z")],
        "local_given": [str(x) for x in when.local("2026-10-29T19:30:00", "America/New_York")],
        "span": [str(x) for x in when.span({"start": "2026-10-29T01:30:00.000Z", "end": "2026-10-29T03:00:00.000Z"})],
        "bare": [str(x) for x in when.local("2026-10-29")],
    }

    # The digest and the alerts, from the plan.
    built = plan.build(TODAY)
    out["plan_timezone"] = built["trip"]["timezone"]
    out["digest"] = digest.compose(built, TODAY)
    out["digest_other_day"] = digest.compose(built, date(2026, 10, 29))
    # Every quarter hour of two days, keeping the ones where something is due.
    out["alerts"] = {"{} {}".format(d, m): due for d in (TODAY, date(2026, 10, 29)) for m in range(0, 1440, 15)
                     for due in [alerts.due(built, d, m)] if due}
    return json.loads(json.dumps(out, sort_keys=True, default=str))


def test_mexico_citys_texts_and_clocks_are_what_they_were(snapshot):  # noqa: F811
    got = _texts()
    if os.environ.get("GOLDEN_RECORD") == "1":
        os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
        with open(GOLDEN, "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False, sort_keys=True, indent=1)
            f.write("\n")
        pytest.skip("recorded " + GOLDEN)
    with open(GOLDEN, encoding="utf-8") as f:
        want = json.load(f)
    assert sorted(got) == sorted(want)
    for key in want:
        assert got[key] == want[key], key
    assert json.dumps(got, sort_keys=True) == json.dumps(want, sort_keys=True)
