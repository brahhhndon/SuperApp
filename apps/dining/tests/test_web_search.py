"""General web search, and its three interchangeable backends.

The property that matters most is the one at the bottom: with nothing
configured, and with everything configured but broken, this returns [] and
never raises. Search is an optional enhancement, and a search that didn't
happen must degrade an answer rather than break the run that asked.
"""

import httpx
import pytest

from app.config import settings
from app.services import rate_limit, web_search


@pytest.fixture(autouse=True)
def clean_limiter():
    rate_limit.reset()
    yield
    rate_limit.reset()


class _Response:
    def __init__(self, payload, content_type="application/json"):
        self._payload = payload
        self.headers = {"content-type": content_type}
        self.text = "" if isinstance(payload, dict) else str(payload)

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


# ── per-backend response shapes ──────────────────────────────────────────────


def test_searxng_results_are_parsed(monkeypatch):
    monkeypatch.setattr(settings, "web_search_searxng_url", "http://searxng:8080/")
    captured = {}

    def fake_get(url, params, timeout, follow_redirects, headers):
        captured["url"] = url
        captured["params"] = params
        return _Response({"results": [
            {"title": "Pizza 4P's opens", "url": "https://x.example/a", "content": "It opened July 11."},
            {"title": "Another", "url": "https://x.example/b", "content": ""},
        ]})

    monkeypatch.setattr(web_search.httpx, "get", fake_get)
    results = web_search.search_searxng("Pizza 4P's", limit=5)

    assert captured["url"] == "http://searxng:8080/search"  # trailing slash normalized
    assert captured["params"]["format"] == "json"
    assert [r.url for r in results] == ["https://x.example/a", "https://x.example/b"]
    assert results[0].snippet == "It opened July 11."
    assert results[1].snippet is None  # blank snippet isn't an empty string


def test_searxng_says_plainly_when_json_output_is_disabled(monkeypatch):
    """The single most likely setup mistake — public instances ship with
    JSON off, and the failure otherwise looks like a parse error."""
    monkeypatch.setattr(settings, "web_search_searxng_url", "http://searxng:8080")
    monkeypatch.setattr(
        web_search.httpx, "get",
        lambda *a, **k: _Response({}, content_type="text/html; charset=utf-8"),
    )

    with pytest.raises(web_search.WebSearchError, match="settings.yml"):
        web_search.search_searxng("anything", limit=5)


def test_searxng_raises_when_no_engine_answered(monkeypatch):
    """An instance whose engines are all blocked returns exactly what a query
    with no answer returns — 200, valid JSON, an empty `results` list. Taking
    that at face value meant a configured Tavily key was never reached and the
    empty answer was cached for the full TTL. `unresponsive_engines` is the
    only thing that separates the two."""
    monkeypatch.setattr(settings, "web_search_searxng_url", "http://searxng:8080")
    monkeypatch.setattr(
        web_search.httpx, "get",
        lambda *a, **k: _Response({
            "results": [],
            "unresponsive_engines": [
                ["brave", "too many requests"],
                ["duckduckgo", "CAPTCHA"],
            ],
        }),
    )

    with pytest.raises(web_search.WebSearchError, match="no engine answered"):
        web_search.search_searxng("servicenow partnerships", limit=5)


def test_searxng_genuinely_empty_is_not_an_error(monkeypatch):
    """The other half of the pair, and the reason the check is on
    `unresponsive_engines` rather than on emptiness: a healthy instance that
    finds nothing must stay cacheable, or every dead-end query is re-asked of
    every backend on every run."""
    monkeypatch.setattr(settings, "web_search_searxng_url", "http://searxng:8080")
    monkeypatch.setattr(
        web_search.httpx, "get",
        lambda *a, **k: _Response({"results": [], "unresponsive_engines": []}),
    )

    assert web_search.search_searxng("nobody has written about this", limit=5) == []


def test_searxng_partial_results_are_kept_despite_a_dead_engine(monkeypatch):
    """One engine down out of five is the normal state of an aggregator, and
    four that answered can be trusted. Results in hand are results."""
    monkeypatch.setattr(settings, "web_search_searxng_url", "http://searxng:8080")
    monkeypatch.setattr(
        web_search.httpx, "get",
        lambda *a, **k: _Response({
            "results": [
                {"title": "Found", "url": "https://x.example/a", "content": "body",
                 "engines": ["google", "brave"]},
                {"title": "Also", "url": "https://x.example/b", "content": "body",
                 "engines": ["startpage", "bing"]},
            ],
            "unresponsive_engines": [["duckduckgo", "CAPTCHA"]],
        }),
    )

    assert [r.url for r in web_search.search_searxng("q", limit=5)] == [
        "https://x.example/a", "https://x.example/b",
    ]


def test_searxng_one_engine_outnumbered_by_dead_ones_is_not_an_answer(monkeypatch):
    """The host's own instance, verbatim in shape: Bing alone answered a
    Brooklyn query with the Things to-do app and a dictionary entry for
    "thing" while mojeek and qwant failed. Ten results and none of them about
    the question — kept, they were cached for three days and the backends
    behind SearXNG were never asked."""
    monkeypatch.setattr(settings, "web_search_searxng_url", "http://searxng:8080")
    monkeypatch.setattr(
        web_search.httpx, "get",
        lambda *a, **k: _Response({
            "results": [
                {"title": "Things 3", "url": "https://culturedcode.com/things/",
                 "content": "To-do app", "engines": ["bing"]},
                {"title": "Thing", "url": "https://www.merriam-webster.com/dictionary/thing",
                 "content": "Definition", "engines": ["bing"]},
            ],
            "unresponsive_engines": [["mojeek", "access denied"], ["qwant", "CAPTCHA"]],
        }),
    )

    with pytest.raises(web_search.WebSearchError, match=r"only 1 of 3 engines.*mojeek: access denied"):
        web_search.search_searxng("things to do in Brooklyn this weekend", limit=10)


def test_searxng_a_tie_between_answered_and_dead_is_degraded(monkeypatch):
    """One answering and one dead is half the instance gone, with nothing to
    cross-check the half that is left."""
    monkeypatch.setattr(settings, "web_search_searxng_url", "http://searxng:8080")
    monkeypatch.setattr(
        web_search.httpx, "get",
        lambda *a, **k: _Response({
            "results": [{"title": "T", "url": "https://x.example/a", "content": "",
                         "engines": ["bing"]}],
            "unresponsive_engines": [["qwant", "CAPTCHA"]],
        }),
    )

    with pytest.raises(web_search.WebSearchError, match="only 1 of 2"):
        web_search.search_searxng("q", limit=5)


def test_searxng_results_without_engine_labels_are_kept(monkeypatch):
    """Nothing to count is not evidence of a degraded instance; an answer
    that does not say which engines produced it is treated as before."""
    monkeypatch.setattr(settings, "web_search_searxng_url", "http://searxng:8080")
    monkeypatch.setattr(
        web_search.httpx, "get",
        lambda *a, **k: _Response({
            "results": [{"title": "Found", "url": "https://x.example/a", "content": "body"}],
            "unresponsive_engines": [["duckduckgo", "CAPTCHA"], ["qwant", "CAPTCHA"]],
        }),
    )

    assert [r.url for r in web_search.search_searxng("q", limit=5)] == ["https://x.example/a"]


def test_a_dead_searxng_falls_through_to_the_configured_key(monkeypatch):
    """The bug this pair exists for, end to end: SearXNG is up but blocked,
    Tavily is configured, and the answer must come from Tavily."""
    monkeypatch.setattr(settings, "web_search_searxng_url", "http://searxng:8080")
    monkeypatch.setattr(settings, "tavily_api_key", "secret-key")
    monkeypatch.setattr(web_search, "cache", lambda: None)
    called = []

    def dead_searxng(query, limit):
        called.append("searxng")
        raise web_search.WebSearchError("no engine answered (duckduckgo: CAPTCHA)")

    monkeypatch.setattr(web_search, "_BACKENDS", (
        ("searxng", dead_searxng, lambda: True),
        ("tavily", lambda q, n: called.append("tavily") or [
            web_search.SearchResult(title="T", url="https://t.example/x", snippet=None)
        ], lambda: True),
    ))

    results = web_search.search_web("q")
    assert called == ["searxng", "tavily"]
    assert [r.url for r in results] == ["https://t.example/x"]


def test_brave_sends_its_key_as_a_header_and_reads_its_own_shape(monkeypatch):
    monkeypatch.setattr(settings, "brave_search_api_key", "secret-key")
    captured = {}

    def fake_get(url, params, timeout, headers):
        captured["headers"] = headers
        return _Response({"web": {"results": [
            {"title": "A result", "url": "https://y.example/a", "description": "Snippet."},
        ]}})

    monkeypatch.setattr(web_search.httpx, "get", fake_get)
    results = web_search.search_brave("query", limit=5)

    assert captured["headers"]["X-Subscription-Token"] == "secret-key"
    assert results[0].snippet == "Snippet."


def test_tavily_posts_its_key_in_the_body(monkeypatch):
    monkeypatch.setattr(settings, "tavily_api_key", "tav-key")
    captured = {}

    def fake_post(url, json, timeout, headers):
        captured["json"] = json
        return _Response({"results": [
            {"title": "A result", "url": "https://z.example/a", "content": "Body text."},
        ]})

    monkeypatch.setattr(web_search.httpx, "post", fake_post)
    results = web_search.search_tavily("query", limit=5)

    assert captured["json"]["api_key"] == "tav-key"
    assert results[0].url == "https://z.example/a"


def test_a_result_without_a_url_is_dropped(monkeypatch):
    """A result we can't fetch is worthless here — the real URL is the
    entire reason to prefer this over Google News."""
    monkeypatch.setattr(settings, "web_search_searxng_url", "http://searxng:8080")
    monkeypatch.setattr(web_search.httpx, "get", lambda *a, **k: _Response({"results": [
        {"title": "No link", "url": "", "content": "x"},
        {"title": "", "url": "https://ok.example/a", "content": "x"},
        {"title": "Good", "url": "https://ok.example/b", "content": "x"},
    ]}))

    assert [r.url for r in web_search.search_searxng("q", limit=5)] == ["https://ok.example/b"]


# ── choosing between backends ────────────────────────────────────────────────


def test_nothing_configured_is_a_silent_no_op():
    """The pipeline has to behave exactly as it did before this existed."""
    assert web_search.configured_backends() == []
    assert web_search.search_web("anything") == []


def test_self_hosted_is_preferred_over_a_metered_key(monkeypatch):
    """Ordered rather than shuffled, unlike the LLM providers: spending
    someone's paid credits when a free local instance is up would be
    perverse."""
    monkeypatch.setattr(settings, "web_search_searxng_url", "http://searxng:8080")
    monkeypatch.setattr(settings, "brave_search_api_key", "secret-key")
    called = []

    monkeypatch.setattr(web_search, "search_searxng", lambda q, n: called.append("searxng") or [])
    monkeypatch.setattr(web_search, "search_brave", lambda q, n: called.append("brave") or [])
    # Rebind the table, which captured the originals at import.
    monkeypatch.setattr(web_search, "_BACKENDS", (
        ("searxng", web_search.search_searxng, lambda: bool(settings.web_search_searxng_url)),
        ("brave", web_search.search_brave, lambda: bool(settings.brave_search_api_key)),
    ))

    web_search.search_web("q")
    assert called == ["searxng"]  # brave never reached


def test_a_failing_backend_falls_through_to_the_next(monkeypatch):
    monkeypatch.setattr(settings, "web_search_searxng_url", "http://searxng:8080")
    monkeypatch.setattr(settings, "brave_search_api_key", "secret-key")

    def broken(query, limit):
        raise httpx.ConnectError("instance is down")

    def working(query, limit):
        return [web_search.SearchResult(title="Found", url="https://y.example/a")]

    monkeypatch.setattr(web_search, "_BACKENDS", (
        ("searxng", broken, lambda: True),
        ("brave", working, lambda: True),
    ))

    assert [r.url for r in web_search.search_web("q")] == ["https://y.example/a"]


def test_every_backend_failing_returns_nothing_rather_than_raising(monkeypatch):
    """A search that didn't happen degrades the answer; it must not break
    the research pass that asked for it."""
    def broken(query, limit):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(web_search, "_BACKENDS", (
        ("searxng", broken, lambda: True),
        ("brave", broken, lambda: True),
    ))

    assert web_search.search_web("q") == []


def test_the_hourly_budget_is_enforced_per_backend(monkeypatch):
    """Distinct queries on purpose — the cache would otherwise mask this.

    Four repeats of one query now cost a single request, so asking the same
    thing four times no longer exercises the limiter at all. That is the point
    of the cache and is covered separately below; this test is about the budget,
    so it uses four different questions.
    """
    # A metered backend name on purpose: searxng draws on the separate
    # self-hosted cap now, because it has no quota to protect.
    monkeypatch.setattr(settings, "web_search_hourly_limit", 2)
    calls = []

    monkeypatch.setattr(web_search, "_BACKENDS", (
        ("brave", lambda q, n: calls.append(q) or [
            web_search.SearchResult(title="t", url="https://a.example/1")
        ], lambda: True),
    ))

    for i in range(4):
        web_search.search_web("query %d" % i)

    assert len(calls) == 2  # the rest were refused by the limiter


def test_a_repeated_query_costs_one_request(monkeypatch):
    """The saving, stated as a test.

    dining's discovery pipeline asks the same handful of questions per
    candidate on every run, and re-checks stale rows on later runs. Before the
    cache each repeat spent a slot from the hourly budget and, on a metered
    backend, real money.
    """
    monkeypatch.setattr(settings, "web_search_hourly_limit", 100)
    calls = []

    monkeypatch.setattr(web_search, "_BACKENDS", (
        ("searxng", lambda q, n: calls.append(q) or [
            web_search.SearchResult(title="t", url="https://a.example/1")
        ], lambda: True),
    ))

    first = web_search.search_web("when did Fake Fruit open")
    for _ in range(5):
        again = web_search.search_web("when did Fake Fruit open")

    assert len(calls) == 1
    assert [r.url for r in again] == [r.url for r in first]


def test_a_cached_answer_does_not_spend_from_the_budget(monkeypatch):
    """The cache is consulted before the limiter, and that ordering is the
    point: the budget protects a backend from being hammered, and a request
    that is never made cannot hammer anything."""
    # Metered, so the cap of one actually bites — the point of the test.
    monkeypatch.setattr(settings, "web_search_hourly_limit", 1)
    calls = []

    monkeypatch.setattr(web_search, "_BACKENDS", (
        ("brave", lambda q, n: calls.append(q) or [
            web_search.SearchResult(title="t", url="https://a.example/1")
        ], lambda: True),
    ))

    # One request exhausts a budget of one.
    assert web_search.search_web("q")
    # A distinct query is now refused...
    assert web_search.search_web("something else") == []
    # ...but the cached one still answers.
    assert web_search.search_web("q")
    assert len(calls) == 1


def test_search_still_works_when_the_cache_cannot_be_built(monkeypatch, tmp_path):
    """A cache is an optimization, including the building of it.

    The first version constructed eagerly and turned an unwritable CACHE_DIR
    into a 500 on every search. Searching uncached is the behavior this module
    had before the cache existed; failing to search is not.
    """
    monkeypatch.setenv("SEARCH_CACHE_PATH", "/proc/nonexistent/cannot/write/here.db")
    web_search.reset_cache()
    calls = []

    monkeypatch.setattr(web_search, "_BACKENDS", (
        ("searxng", lambda q, n: calls.append(q) or [
            web_search.SearchResult(title="t", url="https://a.example/1")
        ], lambda: True),
    ))

    assert web_search.cache() is None
    assert len(web_search.search_web("q")) == 1
    assert len(web_search.search_web("q")) == 1
    assert len(calls) == 2          # uncached, so both were real requests


# ── Per-backend budgets ──────────────────────────────────────────────────────


def test_the_self_hosted_backend_gets_its_own_cap(monkeypatch):
    """SearXNG has no quota to protect, so throttling it at Brave's number
    rations a resource that costs nothing."""
    monkeypatch.setattr(settings, "web_search_hourly_limit", 2)
    monkeypatch.setattr(settings, "web_search_selfhosted_hourly_limit", 50)
    calls = []

    monkeypatch.setattr(web_search, "_BACKENDS", (
        ("searxng", lambda q, n: calls.append(q) or [
            web_search.SearchResult(title="t", url="https://a.example/1")
        ], lambda: True),
    ))

    for i in range(20):
        web_search.search_web("distinct query %d" % i)

    # Twenty distinct queries, all served: the metered cap of 2 does not apply.
    assert len(calls) == 20


def test_a_metered_backend_keeps_the_tighter_cap(monkeypatch):
    """Raising the self-hosted limit must not quietly unleash spend on the
    backends that bill — which is exactly what one shared number would do."""
    monkeypatch.setattr(settings, "web_search_hourly_limit", 2)
    monkeypatch.setattr(settings, "web_search_selfhosted_hourly_limit", 5000)
    calls = []

    monkeypatch.setattr(web_search, "_BACKENDS", (
        ("brave", lambda q, n: calls.append(q) or [
            web_search.SearchResult(title="t", url="https://a.example/1")
        ], lambda: True),
    ))

    for i in range(10):
        web_search.search_web("distinct query %d" % i)

    assert len(calls) == 2


def test_only_searxng_is_treated_as_unmetered(monkeypatch):
    """A hosted backend added later must not inherit the free cap by accident."""
    assert web_search._UNMETERED == frozenset({"searxng"})
    assert web_search._hourly_limit("brave") == settings.web_search_hourly_limit
    assert web_search._hourly_limit("tavily") == settings.web_search_hourly_limit
    assert (
        web_search._hourly_limit("searxng") == settings.web_search_selfhosted_hourly_limit
    )
