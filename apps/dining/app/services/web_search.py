"""General web search, behind a provider abstraction.

Why this exists at all: every other source in this pipeline is either a feed
we curate or Google News, and Google News' links are opaque redirects that
no server-side client can resolve (see news_search.py). So the pipeline can
learn *that* a restaurant is open from a headline, but a stated opening date
usually lives in the article body — and for a small place, that body may sit
on its own website, a neighborhood blog, or a forum thread that no feed we
follow will ever carry. General search results come with real, fetchable
URLs, which is exactly what makes them worth the trouble: they drop straight
into the trafilatura path that already works.

Three backends, same shape as llm_providers.py's free-provider failover:
whichever are configured are tried in order, and the whole thing is a no-op
returning [] when none are. That last property is deliberate — the pipeline
must behave exactly as it did before when nobody has set this up.

  * SearXNG — self-hosted (a container on your own box), no key, no quota,
    aggregates several engines. Needs `formats: [html, json]` in its
    settings.yml; public instances disable JSON, which is why this expects
    one you run.
  * Brave — hosted, keyed, a real quota to live within.
  * Tavily — hosted, keyed, built for this kind of use and returns cleaned
    text alongside the URL.

Ordered rather than shuffled, unlike the LLM providers: there the shuffle
spreads load across interchangeable free quotas, whereas here a self-hosted
instance is strictly preferable to spending someone's metered credits.
"""

import logging
import os
from typing import List, Optional

import httpx
from pydantic import BaseModel

from app.config import settings
from app.services.rate_limit import within_rate_limit
from core.search_cache import SearchCache

log = logging.getLogger(__name__)

REQUEST_TIMEOUT = 15.0

_USER_AGENT = "Mozilla/5.0 (compatible; date-night-tracker/1.0)"


class WebSearchError(RuntimeError):
    """One backend's search failed. Aggregated across backends by
    search_web, the same way ProviderError is by call_free_provider."""


class SearchResult(BaseModel):
    title: str
    # A real URL, unlike Google News' redirect — the whole point of this
    # module. Safe to hand to news_search.fetch_article_body.
    url: str
    snippet: Optional[str] = None


def _results_from(items, title_key: str, url_key: str, snippet_key: str, limit: int) -> List[SearchResult]:
    results = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = (item.get(url_key) or "").strip()
        title = (item.get(title_key) or "").strip()
        if not url or not title:
            continue
        results.append(
            SearchResult(title=title, url=url, snippet=(item.get(snippet_key) or "").strip() or None)
        )
        if len(results) >= limit:
            break
    return results


def search_searxng(query: str, limit: int) -> List[SearchResult]:
    base = settings.web_search_searxng_url.rstrip("/")
    if not base:
        raise WebSearchError("SearXNG URL is not configured")
    response = httpx.get(
        base + "/search",
        params={"q": query, "format": "json"},
        timeout=REQUEST_TIMEOUT,
        follow_redirects=True,
        headers={"User-Agent": _USER_AGENT},
    )
    response.raise_for_status()
    if "json" not in response.headers.get("content-type", ""):
        # The give-away that JSON output isn't enabled: SearXNG answers with
        # the ordinary results page instead. Worth saying plainly, because
        # the fix is one line of its settings.yml.
        raise WebSearchError(
            "SearXNG returned HTML rather than JSON — add 'json' to formats in its settings.yml"
        )
    payload = response.json()
    raw = payload.get("results", [])
    results = _results_from(raw, "title", "url", "content", limit)
    dead = payload.get("unresponsive_engines") or []
    if results:
        # Results in hand are usually results: one engine down out of five is
        # the normal state of an aggregator. But when the engines that failed
        # outnumber the ones that answered, what is left is not the instance
        # answering, it is one engine on its own with nothing to cross-check
        # it — and it gets cached for three days as if it were authoritative.
        #
        # Found on the host's own instance: Bing alone answered "things to do
        # in Brooklyn this weekend" with the Things to-do app, Thingiverse and
        # a dictionary entry for "thing", while mojeek was denied and qwant
        # CAPTCHA'd. Ten results, none about Brooklyn.
        #
        # A tie counts as degraded. An answer with no `engines` on any result
        # cannot be counted and is kept, as it was before this check.
        answered = {e for r in raw if isinstance(r, dict) for e in (r.get("engines") or [])}
        if dead and answered and len(answered) <= len(dead):
            raise WebSearchError(
                "SearXNG answered from only {} of {} engines ({} failed: {}) — "
                "a partial answer is not cached; check the engines in its "
                "settings.yml".format(
                    len(answered), len(answered) + len(dead), len(dead), _describe(dead)
                )
            )
        return results

    # Nothing came back. SearXNG aggregates other engines, so "no results" and
    # "no engine answered" arrive identically at the HTTP layer — both are a
    # 200 with an empty `results` list — and the difference decides whether
    # search_web should fall through to the next backend or cache this for
    # three days. `unresponsive_engines` is how the instance tells them apart:
    # `[['duckduckgo', 'CAPTCHA'], ['brave', 'too many requests']]` is an
    # instance whose engines are all blocked, not a query with no answer.
    #
    # Found in production with every engine CAPTCHA'd or rate-limited: an
    # empty answer was being taken as authoritative, so a configured Tavily
    # key was never consulted and each query was frozen as "nothing found"
    # for the cache's whole TTL.
    if dead:
        raise WebSearchError(
            "SearXNG returned no results and no engine answered ({}) — "
            "check the engines in its settings.yml".format(_describe(dead))
        )
    return results


def _describe(dead) -> str:
    return ", ".join(
        "{}: {}".format(row[0], row[1])
        if isinstance(row, (list, tuple)) and len(row) > 1
        else str(row)
        for row in dead
    )


def search_brave(query: str, limit: int) -> List[SearchResult]:
    key = settings.brave_search_api_key
    if not key:
        raise WebSearchError("Brave Search API key is not configured")
    response = httpx.get(
        "https://api.search.brave.com/res/v1/web/search",
        params={"q": query, "count": min(limit, 20)},
        timeout=REQUEST_TIMEOUT,
        headers={
            "Accept": "application/json",
            "X-Subscription-Token": key,
            "User-Agent": _USER_AGENT,
        },
    )
    response.raise_for_status()
    web = response.json().get("web") or {}
    return _results_from(web.get("results", []), "title", "url", "description", limit)


def search_tavily(query: str, limit: int) -> List[SearchResult]:
    key = settings.tavily_api_key
    if not key:
        raise WebSearchError("Tavily API key is not configured")
    response = httpx.post(
        "https://api.tavily.com/search",
        json={"api_key": key, "query": query, "max_results": min(limit, 20)},
        timeout=REQUEST_TIMEOUT,
        headers={"User-Agent": _USER_AGENT},
    )
    response.raise_for_status()
    return _results_from(response.json().get("results", []), "title", "url", "content", limit)


_BACKENDS = (
    ("searxng", search_searxng, lambda: bool(settings.web_search_searxng_url)),
    ("brave", search_brave, lambda: bool(settings.brave_search_api_key)),
    ("tavily", search_tavily, lambda: bool(settings.tavily_api_key)),
)

# SearXNG is self-hosted: no key, no quota, no per-query cost. Its only budget
# is your own CPU, so it gets a separate and much higher cap.
#
# One shared limit was right when Brave was the backend that answered — the
# number existed to keep a metered quota from being burned by a busy night. It
# is the wrong shape now: the same value that sensibly rations Brave also
# throttles a backend that costs nothing, and raising it to suit SearXNG would
# quietly unleash Brave and Tavily spend the moment either is configured.
_UNMETERED: frozenset = frozenset({"searxng"})


def _hourly_limit(backend: str) -> int:
    return (
        settings.web_search_selfhosted_hourly_limit
        if backend in _UNMETERED
        else settings.web_search_hourly_limit
    )


def configured_backends() -> List[str]:
    return [name for name, _call, is_set in _BACKENDS if is_set()]


_cache: Optional[SearchCache] = None
_cache_tried = False


def cache() -> Optional[SearchCache]:
    """The shared result cache, built once, or None if it cannot be.

    Lives on the persisted volume by default so it survives a deploy — a cache
    wiped on every restart is cold exactly when the nightly discovery run needs
    it. In `core/` rather than beside this module because all three sections
    share one process since Phase 4.

    **Returns None rather than raising when the directory is not writable.**
    A cache is an optimization, and that has to hold for building it as well as
    for reading it: the first version constructed eagerly and turned an
    unwritable CACHE_DIR into a 500 on every search, which the test suite caught
    by running somewhere `/data` does not exist. Searching without a cache is
    the behavior this module had last week; failing to search is not.
    """
    global _cache, _cache_tried
    if _cache is None and not _cache_tried:
        _cache_tried = True
        path = os.environ.get("SEARCH_CACHE_PATH") or os.path.join(
            os.environ.get("CACHE_DIR") or "/data/cache", "search.db"
        )
        try:
            _cache = SearchCache(
                path,
                ttl_seconds=int(os.environ.get("SEARCH_CACHE_TTL_SECONDS", str(72 * 3600))),
            )
            log.info("web search cache at %s", path)
        except Exception as exc:                     # noqa: BLE001 - degrade, don't fail
            log.warning("web search cache unavailable at %s (%s) — searching uncached", path, exc)
    return _cache


def reset_cache() -> None:
    """Drop the built cache so the next call rebuilds it. For tests."""
    global _cache, _cache_tried
    _cache = None
    _cache_tried = False


def search_web(query: str, limit: int = 6) -> List[SearchResult]:
    """Results from the first configured backend that answers.

    Returns [] rather than raising when nothing is configured — general
    search is an optional enhancement, and every caller has to work without
    it. Also returns [] when every configured backend fails, having logged
    why: a search that didn't happen should degrade the answer, never break
    the run that asked for it.

    **Cached answers do not spend from the hourly budget**, and the ordering
    below is what makes that true: the cache is consulted before
    `within_rate_limit`. The budget exists to protect a backend from being
    hammered, and a request that is never made cannot hammer anything. The
    discovery pipeline asks the same handful of questions per candidate on
    every run, so this is most of the saving.
    """
    failures = []
    store = cache()

    for name, call, is_set in _BACKENDS:
        if not is_set():
            continue

        cached = store.get(name, query, limit) if store else None
        if cached is not None:
            log.info("web search (%s, cached) %r -> %s results", name, query, len(cached))
            return [SearchResult(**item) for item in cached]

        # shared=False: these keys are dining's own search backends, not a
        # provider pot that kitchen or city will ever draw on, so the
        # inter-feature floors in core/budget.py must not apply.
        if not within_rate_limit(
            "web:" + name, limit=_hourly_limit(name), shared=False
        ):
            failures.append("{}: hourly search budget reached".format(name))
            continue
        try:
            results = call(query, limit)
            log.info("web search (%s) %r -> %s results", name, query, len(results))
            # An empty result is stored too: a query that finds nothing will
            # keep finding nothing, and re-asking it nightly is the waste this
            # is here to stop. A backend that *raised* is not stored — that is
            # transient, and freezing it would silence the failover below.
            if store:
                store.put(name, query, limit, [r.model_dump() for r in results])
            return results
        except Exception as exc:
            log.warning("web search via %s failed: %s", name, exc)
            failures.append("{}: {}".format(name, exc))

    if failures:
        log.warning("no web search backend answered %r — %s", query, "; ".join(failures))
    return []
