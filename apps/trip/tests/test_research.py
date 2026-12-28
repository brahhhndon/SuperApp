"""Research: hours re-checked online, and Día de Muertos events.

Search, page fetches and the model are all replaced — nothing here reaches a
network. What is under test is what happens *around* the model: that a
finding stands only on words really in its source, that last year's events do
not pass for this year's, and that what is found is weighed against the plan.
"""

import json
import time
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.trip import db as trip_db
from apps.trip import hours, plan, research
from apps.trip.routes import api_router

TUE, SAT = date(2026, 10, 27), date(2026, 10, 31)
TODAY = date(2026, 10, 13)

TAVERNA_NOTION = ("Sources conflict. Chilango (Dec 2023): Tue-Wed 13:30-00:00, Thu-Sat "
                  "13:30-01:00, Sun 13:30-19:00. AAA: Mon-Sat 14:00-23:00. · Closed: unknown")
TAVERNA_PAGE = ("Taverna es un restaurante mediterráneo en la colonia Juárez. "
                "Horario: martes a sábado de 13:30 a 23:30 hrs, domingo de 13:30 a 19:00 hrs. "
                "Reservaciones por OpenTable.")
TAVERNA_QUOTE = "Horario: martes a sábado de 13:30 a 23:30 hrs, domingo de 13:30 a 19:00 hrs"


class World:
    """A fake internet: search results, pages, and one scripted model."""

    def __init__(self, results=(), pages=None, answers=()):
        self.results = list(results)
        self.pages = pages or {}
        self.answers = list(answers)
        self.searched, self.fetched, self.prompts = [], [], []

    def search(self, query, limit):
        self.searched.append(query)
        return self.results[:limit]

    def fetch(self, url):
        self.fetched.append(url)
        return self.pages.get(url)

    def ask(self, prompt):
        self.prompts.append(prompt)
        return "groq", self.answers.pop(0) if self.answers else []


@pytest.fixture
def world(monkeypatch):
    def install(**kwargs):
        w = World(**kwargs)
        monkeypatch.setattr(research, "SEARCH", w.search)
        monkeypatch.setattr(research, "FETCH", w.fetch)
        monkeypatch.setattr(research, "ASK", w.ask)
        return w
    return install


TAVERNA = {"id": "p-taverna", "name": "Taverna", "zone": "Juárez", "priority": "🥇 Must",
           "hours": TAVERNA_NOTION}
DINNER_TUE = [{"date": TUE, "time": "Dinner", "stop": "Taverna"}]


class TestTheQuoteCheck:
    def test_accents_dashes_and_spacing_do_not_matter(self):
        assert research.quoted("lunes a sabado, 13:00-23:00",
                               "Abrimos de Lunes a sábado,  13:00–23:00 todo el año.")

    def test_words_that_are_not_there_are_not_a_quote(self):
        assert not research.quoted("lunes a domingo, 9:00-18:00",
                                   "Abrimos de lunes a sábado, 13:00–23:00.")

    def test_a_scrap_is_not_a_quote(self):
        """'13:00' appears in half the pages on the internet."""
        assert not research.quoted("13:00", "Abre a las 13:00.")


class TestBookingPlatformPages:
    def test_a_platform_page_uses_none_of_the_page_fetches(self, world):
        """Resy and Tock pages are refused by the fetch (no platform request from
        here), but each still used one of the PAGES_PER_PLACE slots, so the
        place's own site lower down went unread (second review of 2026-11-20,
        L2). Their snippets still count."""
        w = world(results=[
            {"title": "Taverna — Tock", "url": "https://www.exploretock.com/taverna", "snippet": "Book on Tock."},
            {"title": "Taverna — Resy", "url": "https://resy.com/cities/mx/taverna", "snippet": "Book on Resy."},
            {"title": "Taverna — Time Out", "url": "https://timeout.example/taverna", "snippet": ""},
            {"title": "Taverna — Chilango", "url": "https://chilango.example/taverna", "snippet": ""},
            {"title": "Taverna", "url": "https://taverna.example/", "snippet": ""},
        ], pages={"https://taverna.example/": TAVERNA_PAGE})
        sources = research._gather(["taverna horario"], lambda line: True, 10, research.PAGES_PER_PLACE, 8)
        assert w.fetched == ["https://timeout.example/taverna", "https://chilango.example/taverna",
                             "https://taverna.example/"]
        assert any("martes a sábado" in s.text for s in sources)
        assert any(s.url == "https://www.exploretock.com/taverna" and "Book on Tock" in s.text for s in sources)


class TestHours:
    def test_a_conflicting_note_is_settled_by_a_source(self, world):
        w = world(results=[{"title": "Taverna — Time Out", "url": "https://timeout.example/taverna",
                            "snippet": "Mediterráneo en la Juárez."}],
                  pages={"https://timeout.example/taverna": TAVERNA_PAGE},
                  answers=[[{"hours": "Tue-Sat 13:30-23:30; Sun 13:30-19:00 · Closed: Mon",
                             "source": 1, "quote": TAVERNA_QUOTE, "as_of": None}]])
        finding = research.check_place(TAVERNA, DINNER_TUE)
        assert finding["status"] == "resolves"
        assert finding["source_url"] == "https://timeout.example/taverna"
        assert finding["quote"] == TAVERNA_QUOTE
        # The model was shown the page, and told to use nothing else.
        assert "martes a sábado" in w.prompts[0]
        assert "ONLY the numbered sources" in w.prompts[0]

    def test_hours_the_model_invented_are_thrown_away(self, world):
        """The finding this whole module exists to refuse: plausible hours,
        attributed to a real source, that the source does not contain."""
        world(results=[{"title": "Taverna", "url": "https://timeout.example/taverna", "snippet": ""}],
              pages={"https://timeout.example/taverna": TAVERNA_PAGE},
              answers=[[{"hours": "Mon-Sun 12:00-22:00", "source": 1,
                         "quote": "Horario: lunes a domingo de 12:00 a 22:00 hrs"}]])
        finding = research.check_place(TAVERNA, DINNER_TUE)
        assert finding["status"] == "unsupported"
        assert finding["source_url"] is None

    def test_a_real_quote_credited_to_the_wrong_source_is_thrown_away(self, world):
        world(results=[{"title": "A", "url": "https://a.example", "snippet": "Horario: lunes 9 a 5"},
                       {"title": "B", "url": "https://b.example", "snippet": ""}],
              pages={"https://b.example": TAVERNA_PAGE},
              answers=[[{"hours": "Tue-Sat 13:30-23:30", "source": 1, "quote": TAVERNA_QUOTE}]])
        assert research.check_place(TAVERNA, DINNER_TUE)["status"] == "unsupported"

    def test_a_source_that_has_it_shut_on_the_day_is_a_problem(self, world):
        world(results=[{"title": "T", "url": "https://t.example", "snippet": ""}],
              pages={"https://t.example": "Horario: miércoles a domingo de 14:00 a 23:00 hrs."},
              answers=[[{"hours": "Wed-Sun 14:00-23:00 · Closed: Mon, Tue", "source": 1,
                         "quote": "Horario: miércoles a domingo de 14:00 a 23:00 hrs"}]])
        finding = research.check_place(TAVERNA, DINNER_TUE)
        assert finding["status"] == "problem"
        assert "Tue Oct 27" in json.loads(finding["detail"])["why"]

    def test_no_results_at_all_is_not_nothing_found(self, world):
        """search_web returns [] when its hourly budget is spent, as it does
        for a query with no answer. 'Nothing found online' for a place that
        was never searched is a false negative that then sticks for days."""
        w = world(results=[])
        finding = research.check_place(TAVERNA, DINNER_TUE)
        assert finding["status"] == "no-results"
        assert w.prompts == []

    def test_nothing_that_looks_like_hours_means_no_model_call(self, world):
        w = world(results=[{"title": "T", "url": "https://t.example", "snippet": "A lovely bar."}],
                  pages={"https://t.example": "Great cocktails and a warm room."})
        assert research.check_place(TAVERNA, DINNER_TUE)["status"] == "not-found"
        assert w.prompts == []

    def test_the_model_saying_nothing_is_not_found(self, world):
        world(results=[{"title": "T", "url": "https://t.example", "snippet": "Horario: lunes 9 a 18 hrs"}],
              answers=[[]])
        assert research.check_place(TAVERNA, DINNER_TUE)["status"] == "not-found"

    def test_maps_and_social_are_not_fetched(self, world):
        w = world(results=[{"title": "M", "url": "https://www.google.com/maps/place/x", "snippet": ""},
                           {"title": "I", "url": "https://www.instagram.com/x", "snippet": ""}])
        research.check_place(TAVERNA, DINNER_TUE)
        assert w.fetched == []

    def test_unreadable_found_hours(self):
        assert research.compare(TAVERNA_NOTION, "whenever they feel like it", DINNER_TUE)[0] == "unreadable"

    def test_agreement(self):
        status, _ = research.compare("Mon-Sat 13:00-23:00", "Mon-Sat 13:00-23:30", DINNER_TUE)
        assert status == "agrees"


DESFILE_PAGE = ("Programa Día de Muertos 2026 en la CDMX. El Gran Desfile de Día de Muertos 2026 "
                "será el sábado 31 de octubre a las 14:00 horas, de la Estela de Luz al Zócalo. "
                "La Mega Procesión de Catrinas 2026 saldrá el 25 de octubre a las 18:00 horas.")
OLD_PAGE = ("El Gran Desfile de Día de Muertos 2025 fue el sábado 1 de noviembre a las 14:00 horas.")

STOPS = [
    {"name": "Gran Desfile de Día de Muertos", "date": "2026-10-31", "time": "12:00 → 2pm",
     "kind": "Día de Muertos"},
    {"name": "Mega Procesión de Catrinas", "date": "2026-10-25", "time": "~6pm", "kind": "Día de Muertos"},
    {"name": "Contramar", "date": "2026-10-27", "time": "~2pm", "kind": "Eat"},
]


class TestEvents:
    def test_the_parade_time_the_plan_was_unsure_of(self, world):
        """The itinerary note says sources disagree on 12:00 vs 14:00. A dated
        2026 source settles it — and the plan says 12:00."""
        world(results=[{"title": "Programa 2026", "url": "https://cdmx.example/2026", "snippet": ""}],
              pages={"https://cdmx.example/2026": DESFILE_PAGE},
              answers=[[
                  {"name": "Gran Desfile de Día de Muertos", "date": "2026-10-31", "time": "14:00",
                   "place": "Estela de Luz → Zócalo", "source": 1,
                   "quote": "será el sábado 31 de octubre a las 14:00 horas"},
                  {"name": "Mega Procesión de Catrinas", "date": "2026-10-25", "time": "18:00",
                   "source": 1, "quote": "saldrá el 25 de octubre a las 18:00 horas"},
              ]])
        events = {e["name"]: e for e in research.find_events(date(2026, 10, 23), date(2026, 11, 2), STOPS)}
        assert events["Gran Desfile de Día de Muertos"]["status"] == "time-differs"
        assert events["Mega Procesión de Catrinas"]["status"] == "on-plan"

    def test_last_years_program_never_reaches_the_model(self, world):
        w = world(results=[{"title": "Desfile", "url": "https://old.example/desfile", "snippet": ""}],
                  pages={"https://old.example/desfile": OLD_PAGE})
        assert research.find_events(date(2026, 10, 23), date(2026, 11, 2), STOPS) == []
        assert w.prompts == []

    def test_an_event_outside_the_trip_or_unquoted_is_dropped(self, world):
        world(results=[{"title": "P", "url": "https://cdmx.example/2026", "snippet": ""}],
              pages={"https://cdmx.example/2026": DESFILE_PAGE},
              answers=[[
                  {"name": "Noche de Brujas", "date": "2026-10-20", "source": 1,
                   "quote": "Programa Día de Muertos 2026 en la CDMX"},
                  {"name": "Concierto en el Zócalo", "date": "2026-11-01", "time": "20:00",
                   "source": 1, "quote": "concierto gratuito el 1 de noviembre a las 20:00"},
              ]])
        assert research.find_events(date(2026, 10, 23), date(2026, 11, 2), STOPS) == []

    def test_an_event_not_on_the_plan(self, world):
        world(results=[{"title": "P", "url": "https://cdmx.example/2026", "snippet": ""}],
              pages={"https://cdmx.example/2026": DESFILE_PAGE + " Alebrijes Monumentales: "
                     "desfile el 24 de octubre de 2026 a las 12:00."},
              answers=[[{"name": "Desfile de Alebrijes Monumentales", "date": "2026-10-24",
                         "time": "12:00", "source": 1,
                         "quote": "desfile el 24 de octubre de 2026 a las 12:00"}]])
        [event] = research.find_events(date(2026, 10, 23), date(2026, 11, 2), STOPS)
        assert event["status"] == "not-planned"

    @pytest.mark.parametrize("name,expected", [
        ("Gran Desfile de Día de Muertos", "Gran Desfile de Día de Muertos"),
        ("Desfile de Día de Muertos (Gran)", "Gran Desfile de Día de Muertos"),
        ("Catrinas mega procession", "Mega Procesión de Catrinas"),
        ("Festival de Alebrijes", None),
    ])
    def test_matching_to_the_plan(self, name, expected):
        stop = research.match_stop(name, STOPS)
        assert (stop["name"] if stop else None) == expected


# ── Runs, end to end through the database ────────────────────────────────────

def _seed(conn):
    def page(source, pid, props):
        conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES (?, ?, NULL, NULL, ?)",
                     (source, pid, json.dumps(props, ensure_ascii=False)))
    page("places", "p-taverna", {"Name": "Taverna", "Hours": TAVERNA_NOTION, "Priority": "🥇 Must",
                                 "Zone": "Juárez"})
    page("places", "p-contramar", {"Name": "Contramar", "Hours": "Mon-Fri 12:00-20:00; Sat-Sun 11:00-20:00",
                                   "Priority": "🥇 Must"})
    page("places", "p-gone", {"Name": "Yesterday's lunch", "Hours": "", "Priority": ""})
    page("itinerary", "s1", {"Stop": "Taverna", "Date": {"start": "2026-10-27"}, "Time": "Dinner",
                             "Place": ["p-taverna"], "Booking": "To book"})
    page("itinerary", "s2", {"Stop": "Contramar", "Date": {"start": "2026-10-27"}, "Time": "~2pm",
                             "Place": ["p-contramar"], "Booking": "To book"})
    page("itinerary", "s3", {"Stop": "Already happened", "Date": {"start": "2026-10-01"},
                             "Time": "Lunch", "Place": ["p-gone"], "Booking": "Booked"})
    conn.execute("INSERT INTO syncs (finished_at, ok, trip_name, missing_properties) "
                 "VALUES ('2026-10-13T10:00:00Z', 1, 'Mexico City', '[]')")
    conn.commit()


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    trip_db.boot()
    conn = trip_db.connect()
    _seed(conn)
    conn.close()
    research._running.clear()
    return tmp_path


class TestRuns:
    def test_worst_first_and_past_visits_skipped(self, seeded):
        conn = trip_db.connect()
        names = [p["name"] for p, _ in research.hours_candidates(conn, TODAY)]
        conn.close()
        # Taverna's note conflicts, so it goes first; the October 1 lunch is over.
        assert names == ["Taverna", "Contramar"]

    def test_a_run_stores_findings_and_the_plan_shows_them(self, seeded, world):
        world(results=[{"title": "Taverna — Time Out", "url": "https://timeout.example/taverna", "snippet": ""}],
              pages={"https://timeout.example/taverna": TAVERNA_PAGE},
              answers=[[{"hours": "Tue-Sat 13:30-23:30; Sun 13:30-19:00 · Closed: Mon", "source": 1,
                         "quote": TAVERNA_QUOTE}], []])
        run = research.start("hours", today=TODAY, background=False)
        assert run["state"] == "done"
        assert run["total"] == 2 and run["done"] == 2

        result = plan.build(TODAY)
        taverna = next(s for d in result["days"] for s in d["stops"] if s["name"] == "Taverna")
        assert taverna["places"][0]["finding"]["status"] == "resolves"

    def test_a_place_the_search_never_reached_is_retried(self, seeded, world):
        world(results=[])
        research.start("hours", today=TODAY, background=False)
        conn = trip_db.connect()
        assert len(research.hours_candidates(conn, TODAY)) == 2
        conn.close()

    @pytest.mark.sqlite_clock          # a finding's created_at is SQLite's; "recent" is Python's
    def test_a_recent_check_is_not_repeated_unless_forced(self, seeded, world):
        world(results=[{"title": "T", "url": "https://t.example", "snippet": "Horario: lunes 9 a 18 hrs"}],
              answers=[[], [], [], []])
        research.start("hours", today=TODAY, background=False)
        conn = trip_db.connect()
        assert research.hours_candidates(conn, TODAY) == []
        assert len(research.hours_candidates(conn, TODAY, force=True)) == 2
        conn.close()

    def test_a_problem_found_online_joins_hours_to_check(self, seeded, world):
        world(results=[{"title": "C", "url": "https://c.example", "snippet": ""}],
              pages={"https://c.example": "Horario: miércoles a domingo de 12:00 a 18:00 hrs."},
              answers=[[{"hours": "Wed-Sun 12:00-18:00 · Closed: Mon, Tue", "source": 1,
                         "quote": "Horario: miércoles a domingo de 12:00 a 18:00 hrs"}]] * 2)
        research.start("hours", today=TODAY, background=False)
        issues = plan.build(TODAY)["issues"]
        assert ("Contramar", "research") in [(i["stop"], i["status"]) for i in issues]

    def test_a_stop_moved_to_an_open_day_leaves_the_problem_behind(self, seeded, world):
        """ "Closed that day" followed the stop to a day the source has it open."""
        world(results=[{"title": "C", "url": "https://c.example", "snippet": ""}],
              pages={"https://c.example": "Horario: miércoles a domingo de 12:00 a 18:00 hrs."},
              answers=[[{"hours": "Wed-Sun 12:00-18:00 · Closed: Mon, Tue", "source": 1,
                         "quote": "Horario: miércoles a domingo de 12:00 a 18:00 hrs"}]] * 2)
        research.start("hours", today=TODAY, background=False)

        def move(day):
            conn = trip_db.connect()
            row = conn.execute("SELECT id, props FROM pages WHERE id = 's2'").fetchone()
            conn.execute("UPDATE pages SET props = ? WHERE id = ?",
                         (json.dumps({**json.loads(row["props"]), "Date": {"start": day}}), row["id"]))
            conn.commit()
            conn.close()
            return [i["detail"] for i in plan.build(TODAY)["issues"] if (i["stop"], i["status"]) == ("Contramar", "research")]

        assert move("2026-10-28") == []                 # a Wednesday
        [said] = move("2026-11-02")                     # another Monday: said for that day, not the first
        assert "Mon Nov 2" in said and "Oct 27" not in said

    def test_one_place_failing_does_not_end_the_run(self, seeded, world, monkeypatch):
        world()

        def boom(place, visits, cfg=None):
            if place["name"] == "Taverna":
                raise RuntimeError("socket closed")
            return {"kind": "hours", "subject": place["id"], "name": place["name"], "status": "not-found"}

        monkeypatch.setattr(research, "check_place", boom)
        run = research.start("hours", today=TODAY, background=False)
        assert run["state"] == "done"
        conn = trip_db.connect()
        statuses = sorted(r["status"] for r in conn.execute("SELECT status FROM findings"))
        conn.close()
        assert statuses == ["error", "not-found"]

    def test_a_run_that_failed_says_so(self, seeded, monkeypatch):
        def broken(*a, **k):
            raise RuntimeError("the database is locked")

        monkeypatch.setitem(research.RUNNERS, "events", broken)
        run = research.start("events", today=TODAY, background=False)
        assert run["state"] == "failed"
        assert "locked" in run["error"]

    def test_a_run_left_running_by_a_restart_is_marked_interrupted(self, seeded, monkeypatch):
        conn = trip_db.connect()
        conn.execute("INSERT INTO research_runs (kind) VALUES ('hours')")
        conn.commit()
        conn.close()
        monkeypatch.setattr(trip_db, "_booted", False)
        trip_db.boot()
        assert research.status()["hours"]["state"] == "interrupted"


class TestRoutes:
    @pytest.fixture
    def client(self, seeded):
        app = FastAPI()
        app.include_router(api_router, prefix="/api/trip")
        return TestClient(app)

    def test_unknown_research_is_a_404(self, client):
        assert client.post("/api/trip/research/flights").status_code == 404

    def test_research_that_cannot_run_says_why(self, client, monkeypatch):
        monkeypatch.setattr(research, "available", lambda: {
            "ok": False, "search": [], "models": ["groq"],
            "reasons": ["no web search backend is configured (SearXNG, Brave or Tavily)"]})
        response = client.post("/api/trip/research/hours")
        assert response.status_code == 409
        assert "web search" in response.json()["detail"]

    def test_research_before_any_sync_is_refused(self, tmp_path, monkeypatch):
        monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "empty.db"))
        monkeypatch.setattr(trip_db, "_booted", False)
        trip_db.boot()
        app = FastAPI()
        app.include_router(api_router, prefix="/api/trip")
        response = TestClient(app).post("/api/trip/research/hours")
        assert response.status_code == 409
        assert "Sync" in response.json()["detail"]

    def test_the_plan_reports_whether_research_can_run(self, client, monkeypatch):
        monkeypatch.setattr(research, "available", lambda: {"ok": True, "search": ["brave"],
                                                            "models": ["groq"], "reasons": []})
        body = client.get("/api/trip/plan?today=2026-10-13").json()
        assert body["research"]["available"]["search"] == ["brave"]
        assert set(body["research"]["runs"]) == {"hours", "events"}


class TestWhatASourceMayMakeItSay:
    """Review, Dec 24: pages and a model's answer about them are somebody else's words."""

    def test_a_real_quote_must_say_the_hours_it_is_given_for(self, world):
        world(results=[{"title": "T", "url": "https://t.example", "snippet": ""}],
              pages={"https://t.example": TAVERNA_PAGE},
              answers=[[{"hours": "Mon-Sun 09:00-23:30", "source": 1, "quote": TAVERNA_QUOTE}]])
        finding = research.check_place(TAVERNA, DINNER_TUE)
        assert finding["status"] == "unsupported" and "does not say those hours" in finding["detail"]

    @pytest.mark.parametrize("found, quote, ok", [
        ("Mon-Sat 13:00-23:00", "Lunes a sábado, 1 a 11 pm", True),
        ("Mon-Sat 13:00-23:00", "Mon to Sat 1-11", True),
        ("Daily 12:00-00:00", "Open daily noon to midnight", True),
        ("Daily 00:00-24:00", "Open 24 hours every day", True),
        ("Mon-Fri 08:30-17:00", "Mon-Fri 8.30am - 5pm", True),
        ("Mon-Fri 08:30-17:00", "Mon-Fri 8h30 - 17h", True),
        ("Closed: Mon", "Closed on Mondays", True),
        ("Mon-Fri 08:00-17:00", "Mon-Fri 8pm - 5am", False),
        ("Mon-Fri 10:00-18:00", "Open Monday to Friday", False),
    ])
    def test_the_times_a_quote_names(self, found, quote, ok):
        assert research.supported(found, quote) is ok

    def test_a_trip_over_new_year_keeps_its_january(self, world):
        w = world(results=[{"title": "Fêtes", "url": "https://paris.example/fetes", "snippet": ""}],
                  pages={"https://paris.example/fetes": "Fireworks on December 31, 2026. "
                                                        "The New Year parade is on January 2, 2027."},
                  answers=[[{"name": "Fireworks", "date": "2026-12-31", "source": 1,
                             "quote": "Fireworks on December 31, 2026"},
                            {"name": "New Year parade", "date": "2027-01-02", "source": 1,
                             "quote": "parade is on January 2, 2027"}]])
        found = research.find_events(date(2026, 12, 29), date(2027, 1, 4), [])
        assert [(e["name"], e["as_of"]) for e in found] == [("Fireworks", "2026"), ("New Year parade", "2027")]
        assert "2026 or 2027" in w.prompts[0]

    def test_odd_values_in_an_event_are_left_out_and_the_rest_kept(self, world):
        quote = "será el sábado 31 de octubre a las 14:00 horas"
        world(results=[{"title": "P", "url": "https://cdmx.example/2026", "snippet": ""}],
              pages={"https://cdmx.example/2026": DESFILE_PAGE},
              answers=[["nonsense", {"name": ["x"], "date": 7},
                        {"name": "Feria", "date": "2026-10-31", "end_date": {"a": 1}, "place": ["Zócalo"],
                         "time": "see https://pay.example", "source": 1, "quote": quote},
                        {"name": "Ofrenda", "date": "2026-10-31", "end_date": "2026-10-01", "time": "9:30",
                         "place": "Zócalo", "source": 1, "quote": quote}]])
        events = [json.loads(e["detail"])["event"]
                  for e in research.find_events(date(2026, 10, 23), date(2026, 11, 2), [])]
        assert events == [
            {"name": "Feria", "date": "2026-10-31", "end_date": None, "time": None, "place": None},
            {"name": "Ofrenda", "date": "2026-10-31", "end_date": None, "time": "9:30", "place": "Zócalo"}]

    @pytest.mark.parametrize("unit", ["lunes ", "open ", "mon", "mon 1", "1 ", "Mon-Tue & ", "1pm-2pm, ", ". a", " ",
                                      "Daily 1pm", "closed mon "])
    def test_a_line_without_end_does_not_hold_the_server(self, unit):
        text = "Google Maps: " + unit * (1_000_000 // len(unit))
        began = time.process_time()
        research._says_hours(text)
        hours.parse(text)
        hours.stop_window(text)
        assert time.process_time() - began < 2
