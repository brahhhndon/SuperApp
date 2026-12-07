"""Two gates and a date range that nothing executed.

Found by listing every function no test runs rather than by reading the biggest
uncovered blocks — which is how `_skint_extract` was missed, and how it went
three days failing on every search.

`_rate_limited` decides whether a request is served at all. `_jwt_subject`
names the directory a person's saved digests live in, so getting it wrong
either loses somebody's digests or hands them someone else's.
"""

from __future__ import annotations

import base64
import json
import time

import pytest

import city as app


def replay_run(coro):
    """Drive a coroutine to completion on a fresh loop."""
    import asyncio

    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _clean_limiter(monkeypatch):
    monkeypatch.setattr(app, "_rate_hits", {})
    monkeypatch.setattr(app, "RATE_LIMIT_MAX", 3)
    monkeypatch.setattr(app, "RATE_LIMIT_WINDOW", 60)


class TestRateLimiting:
    def test_lets_a_normal_run_of_requests_through(self):
        assert [app._rate_limited("1.2.3.4") for _ in range(3)] == [False, False, False]

    def test_refuses_the_one_after_the_limit(self):
        for _ in range(3):
            app._rate_limited("1.2.3.4")
        assert app._rate_limited("1.2.3.4") is True

    def test_one_address_cannot_spend_anothers_allowance(self):
        for _ in range(3):
            app._rate_limited("1.2.3.4")
        assert app._rate_limited("5.6.7.8") is False

    def test_the_window_rolls_forward(self, monkeypatch):
        for _ in range(3):
            app._rate_limited("1.2.3.4")
        assert app._rate_limited("1.2.3.4") is True

        later = time.time() + 61
        monkeypatch.setattr(app._time, "time", lambda: later)
        assert app._rate_limited("1.2.3.4") is False, (
            "hits older than the window must stop counting")

    def test_the_bookkeeping_is_bounded(self, monkeypatch):
        # Otherwise a scan of many addresses grows the dict forever, in a
        # process that is meant to run for months.
        for i in range(600):
            app._rate_limited("10.0.%d.%d" % (i // 256, i % 256))
        assert len(app._rate_hits) <= 600
        later = time.time() + 61
        monkeypatch.setattr(app._time, "time", lambda: later)
        app._rate_limited("1.1.1.1")
        assert len(app._rate_hits) < 600, "stale addresses were never dropped"


def a_token(claims: dict) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return "header.%s.signature" % body


class TestJwtSubject:
    def test_reads_the_sub_claim(self):
        assert app._jwt_subject(a_token({"sub": "abc123"})) == "abc123"

    def test_restores_stripped_base64_padding(self):
        # Real tokens arrive unpadded; without restoring it the decode raises
        # and everyone silently falls back to a per-browser cookie, losing the
        # digests they had.
        for sub in ["a", "ab", "abc", "abcd", "abcde"]:
            assert app._jwt_subject(a_token({"sub": sub})) == sub

    @pytest.mark.parametrize("token", [
        "", "not-a-token", "a.b", "a.!!!!.c", "a..c", "....",
    ])
    def test_a_malformed_token_yields_nothing_rather_than_raising(self, token):
        # This runs on every request that carries a header. Raising would turn
        # a bad header into a 500.
        assert app._jwt_subject(token) == ""

    def test_a_token_without_a_sub_yields_nothing(self):
        assert app._jwt_subject(a_token({"email": "x@example.test"})) == ""

    def test_it_never_decides_admission(self):
        # The docstring is explicit that this must not gate entry. If a caller
        # ever starts using it that way, an unverified signature becomes an
        # authentication bypass.
        import inspect
        source = inspect.getsource(app._current_user_key)
        assert "_jwt_subject" in source, "the only caller moved — recheck the docstring"

        # The derivation used to be inline here and is now `user_key_for`,
        # because something without a request — the scheduled roundup — needs
        # the same folder key and a fourth copy of one hash was the wrong
        # answer. The property this guards is unchanged: whatever the subject
        # reaches must only ever produce a directory name.
        assert "return user_key_for(sub)" in source, (
            "the subject must only ever name a directory")

        key_source = inspect.getsource(app.user_key_for)
        assert "hashlib.sha256" in key_source and "return" in key_source, (
            "user_key_for stopped being a pure derivation")
        for decision in ("if ", "raise", "True", "False", "admit", "allow"):
            assert decision not in key_source.split('"""')[-1], (
                "user_key_for grew a branch — it names a directory, it does not "
                "decide anything")


class TestWeekendRange:
    """Which four days a "this weekend" search covers.

    Returns datetimes, not dates — worth saying, because assuming otherwise is
    what these tests got wrong first.
    """

    def day(self, pair):
        return [d.strftime("%Y-%m-%d") for d in pair]

    @pytest.mark.parametrize("given,friday", [
        ("2026-09-02", "2026-09-04"),   # Wednesday — the weekend coming up
        ("2026-09-03", "2026-09-04"),   # Thursday
        ("2026-09-04", "2026-09-04"),   # Friday itself
        ("2026-09-05", "2026-09-04"),   # Saturday — the weekend it is in
        ("2026-09-06", "2026-09-04"),   # Sunday
        ("2026-09-07", "2026-09-04"),   # Monday — the weekend just gone
    ])
    def test_every_day_resolves_to_the_right_friday(self, given, friday):
        assert self.day(app._weekend_range(given))[0] == friday

    def test_a_monday_looks_back_rather_than_forward(self):
        # Deliberate: Monday belongs to the long weekend behind it, not the one
        # four days ahead. Someone searching on a Monday means the weekend they
        # are in the tail of.
        fri, _mon = app._weekend_range("2026-09-07")
        assert fri.strftime("%Y-%m-%d") == "2026-09-04"

    def test_the_span_is_four_days(self):
        # search_events_free builds its valid dates as range(4) from the start,
        # so a span of anything else silently drops or invents a day.
        fri, mon = app._weekend_range("2026-09-02")
        assert (mon - fri).days == 3
        assert self.day((fri, mon)) == ["2026-09-04", "2026-09-07"]

    def test_it_spans_a_month_boundary(self):
        # Friday 2026-10-30 into Monday 2026-11-02.
        fri, mon = app._weekend_range("2026-10-30")
        assert self.day((fri, mon)) == ["2026-10-30", "2026-11-02"]


class TestRedditIdentifiesItselfHonestly:
    """The agent Reddit is told we are.

    This claimed to be Chrome 131 on a Mac, and Reddit answered 403 Blocked to
    every request — measured from two addresses, first request each time,
    before any rate limit could apply. The same URL with a descriptive agent
    answers 200 with entries. Reddit's guidelines ask for a unique descriptive
    agent and say not to impersonate a browser, so the spoof was both the cause
    and against the rule it was trying to slip past.

    Worth a test rather than a comment: a browser string is the obvious thing to
    reach for when a scraper gets refused, and reaching for it here is what
    caused the refusal.
    """

    def test_it_does_not_claim_to_be_a_browser(self):
        ua = app.REDDIT_USER_AGENT.lower()
        for token in ("chrome", "safari", "firefox", "applewebkit", "gecko", "edg/"):
            assert token not in ua, (
                "%r reads as a browser; Reddit answers 403 Blocked to those" % token)

    def test_it_says_what_this_is(self):
        # "Unique and descriptive" is the actual requirement.
        assert "nyc-today" in app.REDDIT_USER_AGENT.lower()
        assert len(app.REDDIT_USER_AGENT) > 20

    def test_it_names_no_person_or_repository(self):
        """It carried the private repo's URL, and with it the owner's handle,
        to Reddit on every request."""
        ua = app.REDDIT_USER_AGENT.lower()
        for token in ("github", "http", "brahhhndon", "@"):
            assert token not in ua, token

    def test_a_fork_can_identify_itself(self, monkeypatch):
        # Inheriting someone else's agent is how one project's block becomes
        # everybody's.
        import importlib
        monkeypatch.setenv("REDDIT_USER_AGENT", "someone-else/2.0 (their fork)")
        reloaded = importlib.reload(app)
        assert reloaded.REDDIT_USER_AGENT == "someone-else/2.0 (their fork)"
        monkeypatch.delenv("REDDIT_USER_AGENT")
        importlib.reload(app)

    def test_requests_are_spaced(self):
        # Three per-subreddit requests back to back is the one place this app
        # can look like a burst; every other source is one request per search.
        assert app.REDDIT_REQUEST_GAP_SECONDS > 0


class TestTheSuiteDoesNotWait:
    """No test may spend real time being polite.

    Adding a 1.5s gap between reddit's per-subreddit requests took this suite
    from 2.4 seconds to 24 — a tenfold slowdown, invisible except as a number
    at the bottom of the output. A slow suite is a suite that gets run less,
    which is the actual cost.

    Both harnesses now zero it: `replay.install` because reading from disk has
    nobody to be polite to, and the request spy because nothing leaves the
    process at all.
    """

    def test_both_harnesses_zero_the_politeness_delay(self):
        import pathlib
        here = pathlib.Path(__file__).parent
        for name in ("replay.py", "test_request_building.py"):
            source = (here / name).read_text(encoding="utf-8")
            assert "REDDIT_REQUEST_GAP_SECONDS" in source, (
                "%s does not neutralise the delay; adding a fetcher-side sleep "
                "will silently slow every test that drives it" % name)

    def test_the_whole_suite_stays_under_a_few_seconds(self):
        # Not a timing assertion — a reminder in the place someone will read it
        # when they add the next sleep. The real check is the durations report.
        assert app.REDDIT_REQUEST_GAP_SECONDS >= 0


class TestTheDefaultDateIsNewYorkToday:
    """`POST /api/events` with no date has to mean *today here*.

    (`/api/city/events` through the merged server — the section prefix is added
    where the router is mounted, not here.)

    A bare `datetime.now()` is naive container-local time. Compose sets
    `TZ=America/New_York`, but nothing in the code requires that, and with TZ
    unset the process runs on UTC — where every evening after 8pm New York time
    is already the next day. An evening search would quietly return tomorrow's
    listings, which reads as "nothing on tonight" rather than as a bug.

    It is also the seam the replay suite pins: a clock the tests cannot hold
    still is one the fixtures drift away from.
    """

    def _post(self, body):
        from fastapi.testclient import TestClient

        captured = {}

        async def fake_search(neighborhood, date_str, **kwargs):
            captured.update(kwargs)
            captured["date"] = date_str
            return {"success": True, "events": [], "sources": {}}

        import city as app

        original = app.search_events_free
        app.search_events_free = fake_search
        try:
            with TestClient(app.app) as client:
                client.post("/api/events", json=body)
        finally:
            app.search_events_free = original
        return captured

    def test_it_uses_the_pinnable_clock(self, monkeypatch):
        import datetime as _dt

        import city as app

        monkeypatch.setattr(app, "_today", lambda: _dt.date(2031, 7, 4))
        assert self._post({}).get("date") == "2031-07-04"

    def test_an_empty_date_is_not_passed_through(self, monkeypatch):
        """A client sending `date: ""` used to reach the fetchers with an empty
        string, which no source can do anything sensible with."""
        import datetime as _dt

        import city as app

        monkeypatch.setattr(app, "_today", lambda: _dt.date(2031, 7, 4))
        assert self._post({"date": ""}).get("date") == "2031-07-04"

    def _status(self, body):
        from fastapi.testclient import TestClient

        import city as app

        async def fake_search(neighborhood, date_str, **kwargs):
            return {"success": True, "events": [], "sources": {}}

        original = app.search_events_free
        app.search_events_free = fake_search
        try:
            with TestClient(app.app) as client:
                return client.post("/api/events", json=body).status_code
        finally:
            app.search_events_free = original

    def test_a_date_that_would_rewrite_the_soql_filter_is_refused(self):
        """Nov 15 review: the single-day path interpolates the date into NYC
        Open Data's `$where`."""
        assert self._status({"date": "2026-11-15' OR event_type='Production Event"}) == 400
        assert self._status({"date": "2026-02-30"}) == 400

    def test_odd_types_are_not_a_500(self):
        assert self._status({"tm_key": None}) == 200
        assert self._status({"tm_key": 12345}) == 200
        assert self._status({"neighborhood": ["x"]}) == 200

    def test_an_explicit_date_still_wins(self, monkeypatch):
        import datetime as _dt

        import city as app

        monkeypatch.setattr(app, "_today", lambda: _dt.date(2031, 7, 4))
        assert self._post({"date": "2031-12-25"}).get("date") == "2031-12-25"


class TestADateIsCheckedForRangeNotOnlyShape:
    """`_SAFE_DATE` accepts "2026-13-45".

    It is a regex for four digits, two digits, two digits, and that has now
    caused the same fault three times in one day: `?start_time=25:99` and
    `?start=2026-13-45` were unhandled 500s, and the saved-event route quietly
    stored a day that does not exist. Parsing succeeded, the range was never
    checked, and the failure — when there was one — arrived several lines later
    from inside a constructor.

    `_valid_date` answers both questions at once so there is no second check to
    forget, and this pins that nothing goes back to the regex alone.
    """

    IMPOSSIBLE = ["2026-13-45", "2026-00-10", "2026-02-30", "2026-13-01", "0000-01-01"]

    @pytest.mark.parametrize("value", IMPOSSIBLE)
    def test_an_impossible_date_is_none(self, value):
        assert app._valid_date(value) is None

    @pytest.mark.parametrize("value", ["", "   ", None, "tomorrow", "12/09/2026",
                                       "2026-9-1", "../../etc/passwd"])
    def test_a_non_date_is_none(self, value):
        assert app._valid_date(value) is None

    def test_a_real_date_comes_back_as_a_date(self):
        import datetime as _dt

        assert app._valid_date("2026-09-12") == _dt.date(2026, 9, 12)
        assert app._valid_date(" 2026-09-12 ") == _dt.date(2026, 9, 12)

    def test_it_never_raises(self):
        for value in self.IMPOSSIBLE + [None, 0, [], {}, object()]:
            app._valid_date(value)

    def test_no_route_checks_the_shape_without_the_range(self):
        """The regex is for building a *filename*. Anything that goes on to
        treat the value as a date has to come through `_valid_date`."""
        import ast
        import pathlib

        tree = ast.parse(pathlib.Path(app.__file__).read_text())
        offenders = []
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name == "_valid_date":
                continue          # the one place the regex belongs
            names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
            if "_SAFE_DATE" in names and "_valid_date" not in names:
                offenders.append("%s:%d %s" % (app.__file__, node.lineno, node.name))
        assert offenders == [], (
            "these check a date's shape and not its range — use _valid_date:\n  "
            + "\n  ".join(offenders))


class TestADiagnosticCanAskTheSourcesAgain:
    """`refresh: true` bypasses the cache.

    A cached answer is the right one for a reader — the same listings, fifteen
    minutes older, makes no difference to them. It is the wrong one for "are the
    sources working", because a cache hit reports what the sources said earlier
    and says nothing about whether they would answer now. `scripts/check-sources.sh`
    would otherwise grade a fifteen-minute-old reply.
    """

    def _post(self, body, monkeypatch):
        from fastapi.testclient import TestClient

        # The autouse fixture caps this file at three requests per address, and
        # the parametrized test below makes five. Without this the fourth is a
        # 429, `search_events_free` is never called, and the assertion fails on
        # an empty dict for a reason that has nothing to do with `refresh`.
        monkeypatch.setattr(app, "RATE_LIMIT_MAX", 1000)
        monkeypatch.setattr(app, "_rate_hits", {})

        seen = {}

        async def fake_search(neighborhood, date_str, **kwargs):
            seen.update(kwargs)
            return {"success": True, "data": {"events": [], "sources": {}}}

        monkeypatch.setattr(app, "search_events_free", fake_search)
        with TestClient(app.app) as client:
            client.post("/api/events", json=body)
        return seen

    def test_it_is_off_by_default(self, monkeypatch):
        assert self._post({"date": "2031-09-15"}, monkeypatch)["_bypass_cache"] is False

    def test_it_is_passed_through_when_asked(self, monkeypatch):
        seen = self._post({"date": "2031-09-15", "refresh": True}, monkeypatch)
        assert seen["_bypass_cache"] is True

    def test_a_junk_value_does_not_turn_it_on_by_accident(self, monkeypatch):
        for value in (None, "", 0, [], "false"):
            seen = self._post({"date": "2031-09-15", "refresh": value}, monkeypatch)
            expected = bool(value)
            assert seen["_bypass_cache"] is expected, value


class TestEverySubredditThatIsConfiguredIsActuallyPolled:
    """r/greenpoint was configured and never queried.

    Brooklyn's list is ["brooklyn", "williamsburg", "bushwick", "greenpoint",
    "AskNYC", "nycmeetups"] and the loop was a bare `seen_subs[:3]`, so the
    fourth entry — the one sub covering a neighborhood that runs on bars and
    walk-ins rather than ticketed events, which is exactly where Reddit beats
    every other source here — was silently dropped.

    Nothing failed. Reddit returned posts every day, from the other three.
    """

    def test_the_cap_covers_every_borough_specific_sub(self):
        for key in app.ENABLED_BOROUGHS:
            configured = list(app._borough_cfg(key).get("reddit_subs") or [])
            assert len(configured) <= app.REDDIT_MAX_SUBS, (
                "{} lists {} subreddits and only {} are polled — {} would never "
                "be queried".format(key, len(configured), app.REDDIT_MAX_SUBS,
                                    configured[app.REDDIT_MAX_SUBS:])
            )

    def test_greenpoint_is_among_the_polled_subs(self):
        polled = [s.lower() for s in app._reddit_subs_for(["brooklyn"])[:app.REDDIT_MAX_SUBS]]
        assert "greenpoint" in polled

    def test_the_city_wide_meetup_subs_are_polled_too(self):
        """r/AskNYC and r/nycmeetups carry the "what is on tonight" threads that
        no ticketing platform lists, which is the whole reason Reddit is here."""
        for key in app.ENABLED_BOROUGHS:
            polled = [s.lower() for s in app._reddit_subs_for([key])[:app.REDDIT_MAX_SUBS]]
            assert "asknyc" in polled, key
            assert "nycmeetups" in polled, key

    def test_every_configured_sub_is_polled_for_the_borough_being_searched(self):
        """Per borough, because that is the scope a search actually has.

        Reddit is the one source polled once per *subreddit*, and anonymous RSS
        throttles at about ten requests a minute — raising the cap from three
        to six already produced 429s on five of six. So it cannot simply grow
        with the number of enabled boroughs.

        Asked globally, five boroughs offer thirteen subs against a cap of six,
        and the seven dropped included every Brooklyn one: switching Queens on
        would have quietly made Greenpoint worse. `_boroughs_for_search`
        narrows to the borough the searched neighborhood is in, which is what
        keeps this satisfiable however many are enabled.
        """
        for key in app.ENABLED_BOROUGHS:
            offered = app._reddit_subs_for([key])
            assert len(offered) <= app.REDDIT_MAX_SUBS, (
                "{}: these are configured and never queried: {}".format(
                    key, offered[app.REDDIT_MAX_SUBS:]))

    def test_a_named_neighborhood_narrows_to_its_own_borough(self):
        """The scoping that makes the cap hold. A Greenpoint search must not
        spend its six requests on Staten Island."""
        for neighborhood, borough in (("greenpoint", "brooklyn"),
                                       ("astoria", "queens"),
                                       ("harlem", "manhattan")):
            if borough not in app.ENABLED_BOROUGHS:
                continue
            assert app._boroughs_for_search(neighborhood) == [borough]

    def test_an_unknown_neighborhood_falls_back_rather_than_returning_nothing(self):
        """A name this app does not know is still a search. Falling back to
        every enabled borough can exceed the cap, which is the honest outcome —
        better a broad search than none."""
        assert app._boroughs_for_search("not-a-place") == list(app.ENABLED_BOROUGHS)
        assert app._boroughs_for_search("") == list(app.ENABLED_BOROUGHS)

    def test_the_borough_subs_come_before_the_generic_ones(self):
        """`AskNYC` and `nycmeetups` are appended after the borough's own, so a
        cap trims the general ones first. If that order flipped, the cap would
        start eating the specific ones again."""
        for key in app.ENABLED_BOROUGHS:
            subs = [s.lower() for s in app._reddit_subs_for([key])]
            for specific in app._borough_cfg(key).get("reddit_subs") or []:
                # A borough must not list a city-wide sub as one of its own:
                # it would then be both, and neither half of this rule could be
                # stated about it. Manhattan listed AskNYC and did exactly that.
                assert specific.lower() not in ("asknyc", "nycmeetups"), (
                    "{} lists the city-wide sub {} as its own".format(key, specific))
                assert subs.index(specific.lower()) < subs.index("asknyc")

    def test_the_cost_of_the_cap_is_bounded(self):
        """Polled one at a time and spaced, so the cap is latency: (cap - 1) x
        gap is added to every search. This is the only source that works that
        way, and it is worth failing loudly if someone sets it to 20."""
        added = (app.REDDIT_MAX_SUBS - 1) * app.REDDIT_REQUEST_GAP_SECONDS
        assert added <= 10, (
            "polling {} subs at {}s apart adds {}s to every search".format(
                app.REDDIT_MAX_SUBS, app.REDDIT_REQUEST_GAP_SECONDS, added))


class TestRedditIsNotAskedMoreOftenThanItAllows:
    """Reddit's anonymous RSS allowance is about **1.3 requests a minute**, and it
    is the only source polled once *per subreddit* rather than once per search —
    so its request count is subs x searches.

    Ten a minute was the figure in this file for a long time, taken from reddit's
    published API guidance. The RSS endpoints behave nothing like it. Pacing six
    subreddits at exactly ten a minute, the first answered 200 and every one after
    it 429'd — on the deployment, and identically from a domestic line, which is
    what ruled out the server's IP. Measured directly afterwards, one request per
    interval after a cooldown: 20s and 30s refused, 45s and 60s allowed. `new.rss`
    behaves the same as `search.rss`.

    So a 90-second search affords **one** request. The cache is what turns that
    into coverage: each search spends its one request on a subreddit that has no
    cached answer, and inside the 30-minute TTL the list fills in across searches.
    """

    @pytest.fixture(autouse=True)
    def _clean(self):
        app._reddit_cache.clear()
        yield
        app._reddit_cache.clear()

    def _spy(self, monkeypatch):
        asked = []

        async def fake(sub, query, headers):
            asked.append(sub)
            return [{"sub": sub, "title": "Something happening", "link": "http://x/" + sub,
                     "updated": "2026-09-07T12:00:00+00:00", "summary": ""}]

        monkeypatch.setattr(app, "_reddit_rss", fake)
        monkeypatch.setattr(app, "REDDIT_REQUEST_GAP_SECONDS", 0)
        return asked

    def test_the_first_search_asks_every_subreddit(self, monkeypatch):
        asked = self._spy(monkeypatch)
        replay_run(app._fetch_reddit("2026-09-07", False))
        assert len(asked) == app.REDDIT_MAX_SUBS

    def test_the_next_search_asks_none_of_them(self, monkeypatch):
        """The whole point. Threads from a 21-day window do not change in half
        an hour, so a second search inside the TTL costs zero requests."""
        asked = self._spy(monkeypatch)
        replay_run(app._fetch_reddit("2026-09-07", False))
        before = len(asked)
        replay_run(app._fetch_reddit("2026-09-07", False))
        assert len(asked) == before

    def test_a_cached_subreddit_costs_no_request_budget(self, monkeypatch):
        """The budget limits what you *ask*, and a cache hit asks nothing.

        The cap used to slice the candidate list before the cache was consulted,
        so a budget of one meant five subreddits were never looked at — even when
        their answers were already in hand, for free.
        """
        # A local spy rather than `_spy`: its fixture timestamp is older than the
        # 21-day cutoff, so the entries are filtered out downstream and
        # "nothing came back" would prove nothing about the cache.
        asked = []

        async def fake(sub, query, headers):
            asked.append(sub)
            # `content`, not `summary`: that is the key `_fetch_reddit` reads,
            # and the KeyError is swallowed by its own try/except — so a fake
            # with the wrong shape produces zero events and looks like a cache
            # that did not work. `_spy` above has the same gap, harmlessly,
            # because its tests only count requests.
            return [{"sub": sub,
                     "title": "Something happening today",
                     "content": "details",
                     "updated": app._now_utc().isoformat(),
                     "link": "http://x/" + sub}]

        monkeypatch.setattr(app, "_reddit_rss", fake)
        monkeypatch.setattr(app, "REDDIT_REQUEST_GAP_SECONDS", 0)

        # Pacing off: fill the cache for every subreddit.
        replay_run(app._fetch_reddit(app._today().isoformat(), False))
        assert len(asked) == app.REDDIT_MAX_SUBS
        asked.clear()

        # Now a budget of one, with everything cached.
        monkeypatch.setattr(app, "REDDIT_REQUEST_GAP_SECONDS", 1.5)
        monkeypatch.setattr(app, "SOURCE_TIMEOUT_SECONDS", 45.0)
        budget, _gap = app._reddit_plan()
        assert budget == 1, budget

        events = replay_run(app._fetch_reddit(app._today().isoformat(), False))
        assert asked == [], "a cached answer must not spend the request budget"
        assert events, "and the cached answers must still be returned"

    def test_the_subreddits_it_cannot_afford_are_left_for_next_time(
            self, monkeypatch):
        """What makes one request a search add up to coverage.

        The budget goes to the first subreddit with no cached answer, so once the
        most local one is cached the next search's request moves down the list.
        Without this the same subreddit is refreshed forever and the rest stay
        permanently empty.
        """
        asked = self._spy(monkeypatch)
        monkeypatch.setattr(app, "REDDIT_REQUEST_GAP_SECONDS", 1.5)
        monkeypatch.setattr(app, "SOURCE_TIMEOUT_SECONDS", 45.0)
        assert app._reddit_plan()[0] == 1

        replay_run(app._fetch_reddit("2026-09-07", False))
        assert len(asked) == 1, asked
        first = asked[0]

        replay_run(app._fetch_reddit("2026-09-07", False))
        assert len(asked) == 2, asked
        assert asked[1] != first, (
            "the second search spent its request on the same subreddit, so the "
            "rest will never be fetched")

    def test_the_log_says_what_it_did_not_ask(self, monkeypatch, capsys):
        """A budget of one otherwise reads as five dead subreddits."""
        self._spy(monkeypatch)
        monkeypatch.setattr(app, "REDDIT_REQUEST_GAP_SECONDS", 1.5)
        monkeypatch.setattr(app, "SOURCE_TIMEOUT_SECONDS", 45.0)
        replay_run(app._fetch_reddit("2026-09-07", False))
        out = capsys.readouterr().out
        assert "left for the next search" in out, out

    def test_a_throttled_subreddit_is_not_cached(self, monkeypatch):
        """A 429 returns []. Caching that would turn one throttled moment into
        half an hour of silence for that subreddit."""
        monkeypatch.setattr(app, "REDDIT_REQUEST_GAP_SECONDS", 0)
        calls = []

        async def throttled(sub, query, headers):
            calls.append(sub)
            return []

        monkeypatch.setattr(app, "_reddit_rss", throttled)
        replay_run(app._fetch_reddit("2026-09-07", False))
        first = len(calls)
        replay_run(app._fetch_reddit("2026-09-07", False))
        assert len(calls) == first * 2, "an empty answer was cached"

    def test_a_stale_entry_is_asked_again(self, monkeypatch):
        asked = self._spy(monkeypatch)
        replay_run(app._fetch_reddit("2026-09-07", False))
        before = len(asked)
        with app._reddit_cache_lock:
            for key, (_stored, entries) in list(app._reddit_cache.items()):
                app._reddit_cache[key] = (0.0, entries)      # long expired
        replay_run(app._fetch_reddit("2026-09-07", False))
        assert len(asked) == before * 2

    def test_a_cache_hit_costs_no_sleep(self, monkeypatch):
        """The gap is between requests, not between subreddits. Sleeping
        between cache hits would put 7.5 seconds into a search that made no
        requests at all."""
        slept = []

        async def fake_sleep(seconds):
            slept.append(seconds)

        self._spy(monkeypatch)
        monkeypatch.setattr(app, "REDDIT_REQUEST_GAP_SECONDS", 1.5)
        # Room for several requests. The budget is one at the default timeout
        # now, because reddit's measured allowance is ~1.3 a minute, and one
        # request means no gaps at all — which would pass this test for the
        # wrong reason.
        monkeypatch.setattr(app, "SOURCE_TIMEOUT_SECONDS", 600.0)
        monkeypatch.setattr(app.asyncio, "sleep", fake_sleep)

        budget, _gap = app._reddit_plan()
        assert budget > 1, "pick a timeout that affords more than one request"

        replay_run(app._fetch_reddit("2026-09-07", False))
        first_pass = len(slept)
        assert first_pass == budget - 1
        slept.clear()
        replay_run(app._fetch_reddit("2026-09-07", False))
        assert slept == []
