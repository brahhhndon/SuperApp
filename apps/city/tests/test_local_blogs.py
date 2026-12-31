"""The local-blogs source: the registry read through a model.

Deterministic throughout. The feeds are synthetic and the model's answer is
injected, for the same reason `test_skint.py` does it: a test that calls a live
model is testing the model, and would return a different count every run.

What is pinned here is everything *except* the model's reading of English —
which posts a search selects, where their prose comes from, how one extracted
object becomes an event, and that the per-search cost stays capped.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import city as app
import sources_registry as reg
from core import image_url


NOW = datetime(2026, 9, 12, 12, 0, tzinfo=timezone.utc)


def rss(items, atom=False):
    if atom:
        body = "".join(
            '<entry><title>{t}</title><link rel="alternate" href="{u}"/>'
            "<published>{d}T09:00:00Z</published><content>{b}</content></entry>".format(
                t=t, u=u, d=d, b=b)
            for t, u, d, b in items)
        return '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">%s</feed>' % body
    body = "".join(
        "<item><title>{t}</title><link>{u}</link>"
        "<pubDate>{d}</pubDate><content:encoded>{b}</content:encoded></item>".format(
            t=t, u=u, d=d, b=b)
        for t, u, d, b in items)
    return '<?xml version="1.0"?><rss version="2.0"><channel>%s</channel></rss>' % body


def rfc2822(day):
    return day.strftime("%a, %d %b %Y 09:00:00 +0000")


class FakeHTTP:
    """Records what was asked for, so a test can assert the cost of a search."""

    def __init__(self, pages):
        self.pages = pages
        self.asked = []

    async def get(self, url, **kwargs):
        self.asked.append(url)
        body = self.pages.get(url)
        if body is None:
            raise RuntimeError("no stub for " + url)

        class Resp:
            text = body

            def raise_for_status(self):
                pass

        return Resp()

    async def get_capped(self, url, max_bytes=None, **kwargs):
        resp = await self.get(url, **kwargs)
        resp.status_code = 200
        resp.headers = {}
        return resp


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """No DNS in the suite: every test host counts as public unless a test
    says otherwise."""
    monkeypatch.setattr(image_url, "addresses", lambda host: ["93.184.216.34"])


@pytest.fixture
def providers(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")


class TestPostSelection:
    """Which posts are worth a model call, by publication date.

    A blog post does not state its coverage window — only the skint does, in its
    title — so the window is the publication date plus a lookback.
    """

    def test_a_post_published_inside_the_lookback_is_selected(self):
        day = datetime(2026, 9, 10, tzinfo=timezone.utc)
        feed = rss([("Weekend picks", "https://e.test/1", rfc2822(day), "x" * 900)])
        posts = app._blog_posts(feed, {"2026-09-12"}, now=NOW)
        assert [p["title"] for p in posts] == ["Weekend picks"]

    def test_a_post_older_than_the_lookback_is_not(self):
        day = NOW - timedelta(days=app.LOCAL_BLOGS_LOOKBACK_DAYS + 5)
        feed = rss([("Ancient history", "https://e.test/1", rfc2822(day), "x" * 900)])
        assert app._blog_posts(feed, {"2026-09-12"}, now=NOW) == []

    def test_a_post_from_well_after_the_date_is_not(self):
        """A post published a week later is about a different week. One day of
        grace is allowed, because a post written late on the night of an event
        still describes it."""
        day = datetime(2026, 9, 20, tzinfo=timezone.utc)
        feed = rss([("Next week", "https://e.test/1", rfc2822(day), "x" * 900)])
        assert app._blog_posts(feed, {"2026-09-12"}, now=NOW) == []

    def test_one_day_of_grace_after_the_last_searched_date(self):
        day = datetime(2026, 9, 13, tzinfo=timezone.utc)
        feed = rss([("Wrote it up late", "https://e.test/1", rfc2822(day), "x" * 900)])
        assert len(app._blog_posts(feed, {"2026-09-12"}, now=NOW)) == 1

    def test_newest_first_because_the_cap_never_reads_the_tail(self):
        items = [("Older", "https://e.test/1", rfc2822(datetime(2026, 9, 5, tzinfo=timezone.utc)), "x" * 900),
                 ("Newer", "https://e.test/2", rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)), "x" * 900)]
        posts = app._blog_posts(rss(items), {"2026-09-12"}, now=NOW)
        assert [p["title"] for p in posts] == ["Newer", "Older"]

    def test_a_post_with_no_title_is_skipped(self):
        feed = rss([("", "https://e.test/1", rfc2822(NOW), "x" * 900)])
        assert app._blog_posts(feed, {"2026-09-12"}, now=NOW) == []

    def test_no_valid_dates_selects_nothing_rather_than_raising(self):
        feed = rss([("Something", "https://e.test/1", rfc2822(NOW), "x" * 900)])
        assert app._blog_posts(feed, set(), now=NOW) == []

    def test_a_feed_that_is_not_xml_at_all_yields_nothing(self):
        assert app._blog_posts("<html><body>nope</body></html>", {"2026-09-12"}, now=NOW) == []
        assert app._blog_posts("", {"2026-09-12"}, now=NOW) == []


class TestAtomIsReadToo:
    """The registry includes an Atom source (Eater NY), and Atom keeps both the
    link and the date somewhere RSS does not. Reading only the RSS shape gave
    every Atom entry an empty URL and today's date — which silently admits a
    two-year-old post to the window."""

    def test_the_link_comes_from_the_href_attribute(self):
        feed = rss([("A thing", "https://eater.test/a", "2026-09-11", "x" * 900)], atom=True)
        posts = app._blog_posts(feed, {"2026-09-12"}, now=NOW)
        assert posts and posts[0]["url"] == "https://eater.test/a"

    def test_the_date_comes_from_published_not_pubdate(self):
        feed = rss([("Old thing", "https://eater.test/a", "2024-01-02", "x" * 900)], atom=True)
        assert app._blog_posts(feed, {"2026-09-12"}, now=NOW) == []

    def test_an_item_with_attributes_is_still_matched(self):
        """WordPress emits `<item xmlns:...>` on some installs. A pattern
        expecting a bare `<item>` reports the feed as empty, which is
        indistinguishable from a quiet day."""
        feed = ('<rss><channel><item xmlns:foo="bar"><title>Has attrs</title>'
                "<link>https://e.test/1</link><pubDate>%s</pubDate>"
                "<description>%s</description></item></channel></rss>"
                % (rfc2822(NOW), "x" * 900))
        posts = app._blog_posts(feed, {"2026-09-12"}, now=NOW)
        assert [p["title"] for p in posts] == ["Has attrs"]


class TestArticleText:
    def test_it_prefers_the_article_element_over_the_whole_page(self):
        html = ("<html><nav>Home About Contact</nav><article>"
                "<p>Tonight at 8pm, a show at the bar.</p></article>"
                "<footer>Subscribe to our newsletter</footer></html>")
        text = app._blog_article(html)[0]
        assert "Tonight at 8pm" in text
        assert "Home About Contact" not in text

    def test_it_reads_a_wordpress_content_wrapper(self):
        html = ('<html><div class="post entry-content"><p>A block party Saturday.'
                "</p></div></html>")
        assert "block party Saturday" in app._blog_article(html)[0]

    def test_boilerplate_below_the_sign_off_is_dropped(self):
        html = ("<article><p>An event happens.</p><p>Share this:</p>"
                "<p>Twitter Facebook</p></article>")
        text = app._blog_article(html)[0]
        assert "An event happens" in text
        assert "Twitter Facebook" not in text

    def test_a_page_with_no_article_element_falls_back_to_the_body(self):
        assert "A listing" in app._blog_article("<html><p>A listing</p></html>")[0]

    def test_empty_input_does_not_raise(self):
        assert app._blog_article("")[0] == ""
        assert app._blog_article(None)[0] == ""


class TestWhereTheProseComesFrom:
    def test_a_feed_source_is_not_fetched_a_second_time(self):
        source = reg.by_key("bushwick-daily")
        assert source.reads_from == "feed"
        http = FakeHTTP({})
        post = {"url": "https://bushwickdaily.test/1", "text": "prose from the feed"}
        got = asyncio.run(app._blog_post_text(post, source))
        assert got == "prose from the feed"
        assert http.asked == []

    def test_a_page_source_is_fetched(self, monkeypatch):
        source = reg.by_key("greenpointers")
        assert source.reads_from == "page"
        http = FakeHTTP({"https://greenpointers.com/1":
                         "<article><p>Full article prose here.</p></article>"})
        monkeypatch.setattr(app, "_http", http)
        post = {"url": "https://greenpointers.com/1", "text": "teaser only"}
        got = asyncio.run(app._blog_post_text(post, source))
        assert "Full article prose here" in got
        assert http.asked == ["https://greenpointers.com/1"]

    def test_a_page_fetch_that_fails_falls_back_to_the_teaser(self, monkeypatch):
        """One dead article must not take the source down, and the teaser is
        still better than nothing — the length gate downstream drops it."""
        source = reg.by_key("greenpointers")
        monkeypatch.setattr(app, "_http", FakeHTTP({}))
        post = {"url": "https://greenpointers.test/gone", "text": "teaser only"}
        assert asyncio.run(app._blog_post_text(post, source)) == "teaser only"

    def test_a_page_source_with_no_url_does_not_attempt_a_fetch(self, monkeypatch):
        source = reg.by_key("greenpointers")
        http = FakeHTTP({})
        monkeypatch.setattr(app, "_http", http)
        post = {"url": "", "text": "teaser only"}
        assert asyncio.run(app._blog_post_text(post, source)) == "teaser only"
        assert http.asked == []


class RedirectingHTTP:
    """Answers each URL with a fixed (status, location, body)."""

    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    async def get(self, url, **kwargs):
        # What an unchecked fetch would read: a page from inside the network.
        self.asked.append(url)

        class Resp:
            text = "<article><p>LAN admin page</p></article>"

            def raise_for_status(self):
                pass

        return Resp()

    async def get_capped(self, url, max_bytes=None, follow_redirects=True, **kwargs):
        self.asked.append(url)
        assert follow_redirects is False, "redirects must be checked hop by hop"
        status, location, body = self.answers[url]

        class Resp:
            status_code = status
            headers = {"location": location} if location else {}
            text = body

            def raise_for_status(self):
                if status >= 400:
                    raise RuntimeError(status)

        return Resp()


class TestTheFeedDoesNotChooseWhatTheServerReads:
    """SSRF: a page outlet's `<link>` decides the URL fetched (Nov 15 review)."""

    def _post(self, url):
        return {"url": url, "text": "teaser only"}

    @pytest.mark.parametrize("url", [
        "http://192.168.1.20:8989/api/v3/system",
        "http://100.100.1.1/",
        "https://evil.example/greenpointers.com/1",
        "https://greenpointers.com.evil.example/1",
        "ftp://greenpointers.com/1",
    ])
    def test_a_link_off_the_outlets_site_is_never_fetched(self, monkeypatch, url):
        source = reg.by_key("greenpointers")
        http = RedirectingHTTP({})
        monkeypatch.setattr(app, "_http", http)
        assert asyncio.run(app._blog_post_text(self._post(url), source)) == "teaser only"
        assert http.asked == []

    def test_a_name_on_the_site_that_resolves_inside_the_network_is_refused(self, monkeypatch):
        source = reg.by_key("greenpointers")
        http = RedirectingHTTP({})
        monkeypatch.setattr(app, "_http", http)
        monkeypatch.setattr(image_url, "addresses",
                            lambda host: ["192.168.1.20" if host == "lan.greenpointers.com" else "93.184.216.34"])
        got = asyncio.run(app._blog_post_text(self._post("https://lan.greenpointers.com/1"), source))
        assert got == "teaser only"
        assert http.asked == []

    def test_a_redirect_inside_the_network_is_not_followed(self, monkeypatch):
        source = reg.by_key("greenpointers")
        http = RedirectingHTTP({
            "https://greenpointers.com/1": (302, "http://192.168.1.20:8989/", ""),
        })
        monkeypatch.setattr(app, "_http", http)
        got = asyncio.run(app._blog_post_text(self._post("https://greenpointers.com/1"), source))
        assert got == "teaser only"
        assert http.asked == ["https://greenpointers.com/1"]

    def test_a_redirect_within_the_site_is_followed(self, monkeypatch):
        source = reg.by_key("greenpointers")
        http = RedirectingHTTP({
            "https://greenpointers.com/1": (301, "/1/", ""),
            "https://greenpointers.com/1/": (200, None, "<article><p>Real prose.</p></article>"),
        })
        monkeypatch.setattr(app, "_http", http)
        got = asyncio.run(app._blog_post_text(self._post("https://greenpointers.com/1"), source))
        assert "Real prose" in got

    def test_a_body_past_the_cap_falls_back_to_the_teaser(self, monkeypatch):
        source = reg.by_key("greenpointers")

        class Huge:
            async def get(self, url, **kwargs):
                class Resp:
                    text = "<article><p>%s</p></article>" % ("x" * 3_000_000)

                    def raise_for_status(self):
                        pass

                return Resp()

            async def get_capped(self, url, max_bytes=None, **kwargs):
                assert max_bytes == app._PAGE_MAX_BYTES
                raise app.corefetch.ResponseTooLarge(url)

        monkeypatch.setattr(app, "_http", Huge())
        got = asyncio.run(app._blog_post_text(self._post("https://greenpointers.com/big"), source))
        assert got == "teaser only"

    def _through_the_fetcher(self, monkeypatch, answers):
        """The real fetcher over a stand-in network: [(address, host, cookie)] asked."""
        asked = []

        def handler(request):
            asked.append((request.url.host, request.headers["host"], request.headers.get("cookie")))
            return answers[len(asked) - 1]

        monkeypatch.setattr(app, "_http", app._CityFetcher(transport=httpx.MockTransport(handler)))
        return asked

    def test_a_cookie_goes_back_to_the_host_that_set_it_and_no_other(self, monkeypatch):
        source = reg.by_key("greenpointers")
        asked = self._through_the_fetcher(monkeypatch, [
            httpx.Response(302, headers={"location": "/1/", "set-cookie": "seen=1; Path=/"}),
            httpx.Response(302, headers={"location": "https://news.greenpointers.com/1"}),
            httpx.Response(200, text="<article><p>Real prose.</p></article>"),
        ])
        got = asyncio.run(app._blog_post_text(self._post("https://greenpointers.com/1"), source))
        assert "Real prose" in got
        assert asked == [("93.184.216.34", "greenpointers.com", None),
                         ("93.184.216.34", "greenpointers.com", "seen=1"),
                         ("93.184.216.34", "news.greenpointers.com", None)]

    def test_every_redirect_is_checked_before_it_is_asked(self, monkeypatch):
        source = reg.by_key("greenpointers")
        monkeypatch.setattr(image_url, "addresses",
                            lambda host: ["192.168.1.20" if host == "lan.greenpointers.com" else "93.184.216.34"])
        asked = self._through_the_fetcher(monkeypatch, [
            httpx.Response(302, headers={"location": "/1/"}),
            httpx.Response(302, headers={"location": "https://lan.greenpointers.com/1"}),
        ])
        got = asyncio.run(app._blog_post_text(self._post("https://greenpointers.com/1"), source))
        assert got == "teaser only"
        assert [address for address, _, _ in asked] == ["93.184.216.34"] * 2

    @pytest.mark.parametrize("addr, ok", [
        ("192.168.1.20", False), ("10.1.2.3", False), ("127.0.0.1", False),
        ("169.254.1.1", False), ("100.64.0.1", False), ("100.127.255.254", False),
        ("::1", False), ("fe80::1", False), ("fd00::1", False),
        ("8.8.8.8", True), ("2606:4700::1111", True),
    ])
    def test_only_public_addresses_resolve_as_public(self, monkeypatch, addr, ok):
        monkeypatch.setattr(image_url, "addresses", lambda host: [addr])
        if ok:
            assert app._public_addresses("https://example.com/") == [addr]
        else:
            with pytest.raises(app.UnsafeURL):
                app._public_addresses("https://example.com/")


class TestNormalization:
    def _raw(self, **over):
        raw = {"title": "Block party", "date": "2026-09-12", "time": "3pm",
               "venue": "Kingsland Ave", "neighborhood": None, "price": "free",
               "description": "A street party.", "url": "https://e.test/party"}
        raw.update(over)
        return raw

    def _post(self):
        return {"url": "https://greenpointers.test/1", "published": NOW.date(),
                "title": "Weekend"}

    @pytest.mark.parametrize("words, day", [("on January 9", "2027-01-09"), ("on January 9, 2026", "2026-01-09")])
    def test_january_in_a_post_of_december_is_next_year(self, words, day):
        post = {**self._post(), "published": datetime(2026, 12, 28).date(), "text": "A block party " + words}
        got = app._norm_blog_event(self._raw(date="2026-01-09"), post, reg.by_key("greenpointers"))
        assert got["_event_date"] == day

    def test_it_becomes_an_event(self):
        source = reg.by_key("greenpointers")
        got = app._norm_blog_event(self._raw(), self._post(), source)
        assert got["title"] == "Block party"
        assert got["_event_date"] == "2026-09-12"
        assert got["is_free"] is True
        assert got["price"] == "Free"
        assert got["source"] == app.LOCAL_BLOGS_LABEL
        assert got["source_detail"] == "Greenpointers"

    def test_the_outlets_own_scope_is_the_neighborhood_when_the_text_gives_none(self):
        """The reason this source can be filtered at all. A blog listing carries
        no address and no zip, so without this the event is invisible to every
        neighborhood filter despite coming from that neighborhood's paper."""
        source = reg.by_key("bushwick-daily")
        got = app._norm_blog_event(self._raw(neighborhood=None), self._post(), source)
        assert got["_nb_hint"] == ["bushwick"]

    def test_a_named_neighborhood_wins_over_the_outlets_scope(self):
        source = reg.by_key("brooklyn-paper")      # borough-wide, no scope
        got = app._norm_blog_event(self._raw(neighborhood="Park Slope"),
                                   self._post(), source)
        assert got["_nb_hint"] == ["park-slope"]

    def test_a_borough_wide_outlet_with_no_named_neighborhood_hints_nothing(self):
        source = reg.by_key("brooklyn-paper")
        got = app._norm_blog_event(self._raw(neighborhood=None), self._post(), source)
        assert got["_nb_hint"] == []

    def test_an_undated_event_is_dropped(self):
        source = reg.by_key("greenpointers")
        assert app._norm_blog_event(self._raw(date=None), self._post(), source) is None

    def test_a_titleless_event_is_dropped(self):
        source = reg.by_key("greenpointers")
        assert app._norm_blog_event(self._raw(title=""), self._post(), source) is None
        assert app._norm_blog_event(self._raw(title="ab"), self._post(), source) is None

    def test_a_non_object_is_dropped(self):
        source = reg.by_key("greenpointers")
        for junk in ("a string", 7, None, ["nested"]):
            assert app._norm_blog_event(junk, self._post(), source) is None

    def test_a_missing_url_falls_back_to_the_post_then_the_feed(self):
        source = reg.by_key("greenpointers")
        got = app._norm_blog_event(self._raw(url=None), self._post(), source)
        assert got["url"] == "https://greenpointers.test/1"
        got = app._norm_blog_event(self._raw(url=None),
                                   {"url": "", "published": NOW.date()}, source)
        assert got["url"] == source.feed

    def test_markup_in_a_field_never_reaches_the_card(self):
        source = reg.by_key("greenpointers")
        got = app._norm_blog_event(
            self._raw(title="<p>Block party</p>", description="<b>Fun</b>"),
            self._post(), source)
        assert "<" not in got["title"]
        assert "<" not in got["description"]


class TestTheFetcher:
    def _stub(self, monkeypatch, pages):
        http = FakeHTTP(pages)
        monkeypatch.setattr(app, "_http", http)
        return http

    def test_it_skips_before_any_request_when_no_provider_is_configured(self, monkeypatch):
        """"Not configured" must not be recorded as a source that returned zero:
        source_health compares each source to its own history, so a run of zeros
        becomes the baseline and the real thing never looks broken again."""
        for name in ("GROQ_API_KEY", "CEREBRAS_API_KEY", "OPENROUTER_API_KEY",
                     "NVIDIA_API_KEY", "TOGETHER_API_KEY", "MISTRAL_API_KEY",
                     "COHERE_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
            monkeypatch.delenv(name, raising=False)
        http = self._stub(monkeypatch, {})
        assert asyncio.run(app._fetch_local_blogs("2026-09-12")) == []
        assert http.asked == []

    def test_it_reads_the_registry_and_extracts(self, providers, monkeypatch):
        sources = reg.select(["brooklyn"], "bushwick",
                             exclude=("the-skint",))[:app.LOCAL_BLOGS_MAX_SOURCES]
        pages = {s.feed: rss([("Roundup", s.feed + "post",
                              rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)),
                              "A block party Saturday at 3pm. " * 40)])
                 for s in sources}
        for s in sources:
            pages[s.feed + "post"] = "<article><p>%s</p></article>" % ("Prose. " * 200)
        self._stub(monkeypatch, pages)

        calls = []

        def extract(prompt, _deadline=None):
            calls.append(prompt)
            return [{"title": "Block party", "date": "2026-09-12", "time": "3pm",
                     "venue": "Maria Hernandez Park", "price": "free",
                     "description": "A party.", "url": "https://e.test/1"}]

        got = asyncio.run(app._fetch_local_blogs(
            "2026-09-12", neighborhood="bushwick", extract=extract))
        assert len(got) == len(sources)
        # The fan-out label, not the outlet — see LOCAL_BLOGS_LABEL. The outlet is
        # in `source_detail` and in the description.
        assert got[0]["source"] == app.LOCAL_BLOGS_LABEL
        assert got[0]["source_detail"] == sources[0].name
        assert sources[0].name in got[0]["description"]
        assert len(calls) == len(sources)

    def test_the_local_outlet_is_read_first(self, providers, monkeypatch):
        """The whole point of the registry: a Bushwick search spends its first
        call on Bushwick Daily, not on a borough paper with longer posts."""
        sources = reg.select(["brooklyn"], "bushwick",
                             exclude=("the-skint",))[:app.LOCAL_BLOGS_MAX_SOURCES]
        assert sources[0].key == "bushwick-daily"

    def test_the_per_search_cost_is_capped(self, providers, monkeypatch):
        """One model call per source per post, and both are capped. Uncapped,
        this source alone would spend the shared budget before lunch and push
        the search past Cloudflare's 100-second abandon."""
        monkeypatch.setattr(app, "LOCAL_BLOGS_MAX_SOURCES", 2)
        monkeypatch.setattr(app, "LOCAL_BLOGS_MAX_POSTS", 1)
        every = rss([("Post %d" % i, "https://e.test/%d" % i,
                      rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)),
                      "Prose about an event. " * 60)
                     for i in range(8)])
        pages = {s.feed: every for s in reg.SOURCES}
        pages.update({"https://e.test/%d" % i: "<article>%s</article>" % ("Prose. " * 200)
                      for i in range(8)})
        self._stub(monkeypatch, pages)

        calls = []
        asyncio.run(app._fetch_local_blogs(
            "2026-09-12", neighborhood="bushwick",
            extract=lambda prompt, _d=None: calls.append(prompt) or []))
        assert len(calls) <= 2

    def test_a_post_too_short_to_read_costs_no_model_call(self, providers, monkeypatch):
        """A teaser has no event in it. Sending one spends a call from the
        shared pot to be told nothing."""
        pages = {s.feed: rss([("Teaser", "https://e.test/1",
                               rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)),
                               "Too short.")])
                 for s in reg.SOURCES}
        pages["https://e.test/1"] = "<article><p>Still short.</p></article>"
        self._stub(monkeypatch, pages)
        calls = []
        got = asyncio.run(app._fetch_local_blogs(
            "2026-09-12", neighborhood="bushwick",
            extract=lambda p, _d=None: calls.append(p) or []))
        assert got == []
        assert calls == []

    def test_one_dead_feed_does_not_stop_the_others(self, providers, monkeypatch):
        sources = reg.select(["brooklyn"], "bushwick",
                             exclude=("the-skint",))[:app.LOCAL_BLOGS_MAX_SOURCES]
        assert len(sources) >= 2
        pages = {}
        for s in sources[1:]:
            pages[s.feed] = rss([("Roundup", s.feed + "post",
                                  rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)),
                                  "Prose about an event. " * 60)])
            pages[s.feed + "post"] = "<article>%s</article>" % ("Prose. " * 200)
        # sources[0] has no stub, so its fetch raises.
        self._stub(monkeypatch, pages)
        got = asyncio.run(app._fetch_local_blogs(
            "2026-09-12", neighborhood="bushwick",
            extract=lambda p, _d=None: [{"title": "A thing", "date": "2026-09-12",
                                "description": "x", "price": "free"}]))
        assert len(got) == len(sources) - 1

    def test_a_provider_failure_is_a_quiet_day_not_a_crash(self, providers, monkeypatch):
        pages = {s.feed: rss([("Roundup", "https://e.test/1",
                               rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)),
                               "Prose about an event. " * 60)])
                 for s in reg.SOURCES}
        pages["https://e.test/1"] = "<article>%s</article>" % ("Prose. " * 200)
        self._stub(monkeypatch, pages)

        def boom(prompt, _deadline=None):
            raise app.corellm.ProviderError("every provider is rate limited")

        assert asyncio.run(app._fetch_local_blogs(
            "2026-09-12", neighborhood="bushwick", extract=boom)) == []

    def test_a_bug_in_the_extractor_is_caught_and_named_as_one(self, providers, monkeypatch, capsys):
        pages = {s.feed: rss([("Roundup", "https://e.test/1",
                               rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)),
                               "Prose about an event. " * 60)])
                 for s in reg.SOURCES}
        pages["https://e.test/1"] = "<article>%s</article>" % ("Prose. " * 200)
        self._stub(monkeypatch, pages)

        def boom(prompt, _deadline=None):
            raise AttributeError("typo in my own code")

        assert asyncio.run(app._fetch_local_blogs(
            "2026-09-12", neighborhood="bushwick", extract=boom)) == []
        assert "BUG in the extractor" in capsys.readouterr().out

    def test_extraction_that_is_not_a_list_is_survived(self, providers, monkeypatch):
        pages = {s.feed: rss([("Roundup", "https://e.test/1",
                               rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)),
                               "Prose about an event. " * 60)])
                 for s in reg.SOURCES}
        pages["https://e.test/1"] = "<article>%s</article>" % ("Prose. " * 200)
        self._stub(monkeypatch, pages)
        assert asyncio.run(app._fetch_local_blogs(
            "2026-09-12", neighborhood="bushwick",
            extract=lambda p, _d=None: {"not": "a list"})) == []


class TestItIsWiredIntoTheSearch:
    def test_the_fan_out_includes_it(self):
        import inspect

        source = inspect.getsource(app._source_jobs)
        assert "LOCAL_BLOGS_LABEL" in source
        assert "_fetch_local_blogs" in source

    def test_it_merges_after_the_prose_source_and_before_ticketing(self):
        """Merge order is an editorial choice: `_dedupe_events` keeps the first
        of a pair, so a show listed by both a blog and Dice should survive as the
        Dice copy, which has the ticket link and the price."""
        import inspect

        source = inspect.getsource(app._source_jobs)
        order = [source.index(token) for token in
                 ('("the skint"', "LOCAL_BLOGS_LABEL,", '("Ticketmaster"')]
        assert order == sorted(order)

    def test_it_is_reported_unconfigured_rather_than_silent(self, monkeypatch):
        import inspect

        assert "_unconfigured.add(LOCAL_BLOGS_LABEL)" in inspect.getsource(app._harvest)


class TestListingScore:
    """Whether a post is a list of events, decided by arithmetic.

    This gate is the difference between a search that reads roundups and one
    that reads news. Every title here is a real one from the registry's feeds,
    and the density thresholds were calibrated against 29 real posts — see the
    note on `_LISTING_DENSITY_HIGH`.
    """

    LISTING = "Doors at 7pm, $15. Free before 9pm. Another set at 10pm, $20. "

    def test_a_strong_title_alone_clears_the_gate(self):
        for title in ("Greenpoint This Week: Restaurant Burglaries",
                      "UWS Weekend: Great Things to Do in the Neighborhood",
                      "Talk about books, craft, and more — What's Happening, Greenpoint?",
                      "Weekend Guide: A-Trak, The Do-Over, and The New York Art Book Fair",
                      "Where to Eat in Brooklyn This Week",
                      "The Week Ahead in Bushwick"):
            score = app._blog_listing_score(title, "plain prose with no times. " * 30)
            assert score >= app.LOCAL_BLOGS_MIN_LISTING_SCORE, (title, score)

    def test_a_weak_title_alone_does_not(self):
        """The regression this split exists for. "NOR'EASTER: MTA moves to
        protect train yards ahead of weekend storm" matched a single pattern over
        both strengths, and is news."""
        for title in ("NOR'EASTER: MTA moves to protect train yards ahead of weekend storm",
                      "Brooklyn festivals, parades postponed as nor'easter approaches",
                      "A guide to the new bike lane"):
            score = app._blog_listing_score(title, "plain prose with no times. " * 30)
            assert score < app.LOCAL_BLOGS_MIN_LISTING_SCORE, (title, score)

    def test_a_dense_body_clears_the_gate_without_any_title_signal(self):
        """The skint's "TUES-THURS, 9/22-24: CJ HENDRY'S FLOWER MARKET" has no
        listings word in it and is a roundup."""
        score = app._blog_listing_score("CJ HENDRY'S FLOWER MARKET, 27TH ON SALE",
                                        self.LISTING * 20)
        assert score >= app.LOCAL_BLOGS_MIN_LISTING_SCORE

    def test_a_long_article_does_not_clear_it_on_raw_counts(self):
        """The measurement that forced density over counts: a 28,000-character
        artist profile carried 3 times and 8 prices, which outscored an
        818-character roundup when the signal was a capped count."""
        article = "Prose about a musician and his long career. " * 700
        sprinkled = article + "It was 8pm. Tickets were $20, or free. At 9pm, $30."
        assert len(sprinkled) > 25000
        score = app._blog_listing_score("The King of “New York”", sprinkled)
        assert score < app.LOCAL_BLOGS_MIN_LISTING_SCORE, score

    def test_density_is_measured_per_thousand_characters(self):
        """The same listing text, padded, scores lower — which is the point."""
        dense = app._blog_listing_score("A show", self.LISTING * 5)
        padded = app._blog_listing_score(
            "A show", self.LISTING * 5 + ("filler prose. " * 2000))
        assert dense > padded

    def test_an_empty_body_scores_only_its_title(self):
        assert app._blog_listing_score("Greenpoint This Week", "") == 3
        assert app._blog_listing_score("", "") == 0
        assert app._blog_listing_score(None, None) == 0


class TestTheListingGate:
    def _stub(self, monkeypatch, pages):
        http = FakeHTTP(pages)
        monkeypatch.setattr(app, "_http", http)
        return http

    def _feed(self, items):
        return rss([(t, u, rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)), b)
                    for t, u, b in items])

    def test_a_news_post_costs_no_model_call(self, providers, monkeypatch):
        """Measured before this gate existed: a Greenpoint search spent two of
        its three calls on a 19,000-character artist profile and a story about
        311 policy, and both correctly returned nothing."""
        news = "Reporting on a policy change at an agency. " * 200
        pages = {s.feed: self._feed([("Mamdani admin stops sending cops to 311 calls",
                                      "https://e.test/news", news)])
                 for s in reg.SOURCES}
        pages["https://e.test/news"] = "<article><p>%s</p></article>" % news
        self._stub(monkeypatch, pages)
        calls = []
        got = asyncio.run(app._fetch_local_blogs(
            "2026-09-12", neighborhood="bushwick",
            extract=lambda p, _d=None: calls.append(p) or []))
        assert calls == []
        assert got == []

    def test_the_log_says_it_read_as_an_article(self, providers, monkeypatch, capsys):
        news = "Reporting on a policy change at an agency. " * 200
        pages = {s.feed: self._feed([("A policy change", "https://e.test/news", news)])
                 for s in reg.SOURCES}
        pages["https://e.test/news"] = "<article><p>%s</p></article>" % news
        self._stub(monkeypatch, pages)
        asyncio.run(app._fetch_local_blogs("2026-09-12", neighborhood="bushwick",
                                           extract=lambda p, _d=None: []))
        assert "reads as an article, not a listing" in capsys.readouterr().out

    def test_a_listings_post_below_a_news_post_still_gets_read(self, providers, monkeypatch):
        """The candidate window. Capping at one post and giving up when it turned
        out to be an article meant an outlet whose newest post was news
        contributed nothing, even with a roundup right below it."""
        news = "Reporting on a policy change at an agency. " * 200
        listing = "Doors at 7pm, $15. Free before 9pm. Another set at 10pm, $20. " * 20
        feed = rss([
            ("A policy change", "https://e.test/news",
             rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)), news),
            ("Greenpoint This Week", "https://e.test/listing",
             rfc2822(datetime(2026, 9, 10, tzinfo=timezone.utc)), listing),
        ])
        pages = {s.feed: feed for s in reg.SOURCES}
        pages["https://e.test/news"] = "<article><p>%s</p></article>" % news
        pages["https://e.test/listing"] = "<article><p>%s</p></article>" % listing
        self._stub(monkeypatch, pages)

        monkeypatch.setattr(app, "LOCAL_BLOGS_MAX_SOURCES", 1)
        monkeypatch.setattr(app, "LOCAL_BLOGS_MAX_POSTS", 1)
        calls = []
        asyncio.run(app._fetch_local_blogs(
            "2026-09-12", neighborhood="bushwick",
            extract=lambda p, _d=None: calls.append(p) or []))
        assert len(calls) == 1
        assert "Greenpoint This Week" in calls[0]

    def test_the_listings_post_is_ranked_ahead_of_the_newer_news_post(self):
        news = "Reporting on a policy change. " * 200
        listing = "Doors at 7pm, $15. Free before 9pm. At 10pm, $20. " * 20
        feed = rss([
            ("A policy change", "https://e.test/news",
             rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)), news),
            ("Greenpoint This Week", "https://e.test/listing",
             rfc2822(datetime(2026, 9, 10, tzinfo=timezone.utc)), listing),
        ])
        posts = app._blog_posts(feed, {"2026-09-12"}, now=NOW)
        assert posts[0]["title"] == "Greenpoint This Week"

    def test_the_candidate_window_is_bounded(self, providers, monkeypatch):
        """It looks past the cap, but not through the whole feed — each extra
        candidate costs an HTTP request."""
        news = "Reporting on a policy change at an agency. " * 200
        feed = rss([("Story %d" % i, "https://e.test/%d" % i,
                     rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)), news)
                    for i in range(20)])
        pages = {s.feed: feed for s in reg.SOURCES}
        pages.update({"https://e.test/%d" % i: "<article><p>%s</p></article>" % news
                      for i in range(20)})
        http = self._stub(monkeypatch, pages)
        monkeypatch.setattr(app, "LOCAL_BLOGS_MAX_SOURCES", 1)
        monkeypatch.setattr(app, "LOCAL_BLOGS_MAX_POSTS", 1)
        asyncio.run(app._fetch_local_blogs("2026-09-12", neighborhood="bushwick",
                                           extract=lambda p, _d=None: []))
        article_fetches = [u for u in http.asked if u.startswith("https://e.test/")]
        assert len(article_fetches) <= app.LOCAL_BLOGS_MAX_POSTS + app.LOCAL_BLOGS_EXTRA_CANDIDATES


class TestArticleExtractionAgainstRealPageShapes:
    """Both of these were measured on live pages, not imagined."""

    def test_a_teaser_card_article_element_loses_to_the_whole_page(self):
        """Greenpointers' `<article>` is a 5.5KB card — mostly `img srcset` —
        holding 508 characters on a page carrying 4,033. Preferring it threw
        away seven eighths of the article and still cleared the length gate, so
        it looked like a successful read of an eventless post."""
        card = "<article><p>%s</p></article>" % ("Teaser. " * 10)
        body = "<div><p>%s</p></div>" % ("The actual article prose. " * 200)
        text = app._blog_article("<html>%s%s</html>" % (card, body))[0]
        assert "The actual article prose" in text
        assert len(text) > 1000

    def test_an_article_element_holding_the_body_is_still_preferred(self):
        html = ("<html><div>sidebar</div><article><p>%s</p></article></html>"
                % ("The actual article prose. " * 200))
        assert "sidebar" not in app._blog_article(html)[0]

    def test_headings_inside_a_header_element_are_kept(self):
        """Removing `<header>` cost Greenpointers half its article: a "this week"
        newsletter keeps each linked story's headline in a nested
        `<article><header><h2>`, so stripping headers deleted the headlines —
        which are the content."""
        html = ("<html><article><header><h2>Book sale Saturday at 11am</h2></header>"
                "<p>Details follow.</p></article></html>")
        text = app._blog_article(html)[0]
        assert "Book sale Saturday at 11am" in text

    def test_nav_and_footer_are_still_removed(self):
        html = ("<html><nav>Home About Subscribe</nav>"
                "<p>%s</p><footer>Copyright notice here</footer></html>"
                % ("Real prose. " * 100))
        text = app._blog_article(html)[0]
        assert "Home About Subscribe" not in text
        assert "Copyright notice here" not in text


class TestEveryEventReportsItsFanOutLabel:
    """`source` on an event must equal the label the fan-out registered.

    The accounting depends on it and nothing checked it. `raw_source_counts` is
    keyed by the job's label; every per-source number on screen, and
    `check-sources.sh`'s `shown` column, is keyed by each event's own `source`.
    Blog events carried the outlet's name, so one source became two halves that
    each looked broken — "Local blogs 19 fetched / 0 shown" beside "Brooklyn
    Magazine 0 fetched / 4 shown", and a RETURNED NOTHING alarm for an outlet that
    had just returned four events.

    Quieter and worse: `source_health` compares each source to its own history, so
    a name that appears only in events never accumulates one, and the label that
    does gets compared against a yield that changes with which outlets a search
    happened to pick.
    """

    def test_the_label_is_a_constant_not_a_repeated_literal(self):
        """Two literals of it is one edit away from the split coming back.

        Counted over the AST, not the file's text. The first version grepped and
        failed on the comment three lines above LOCAL_BLOGS_LABEL that explains
        the bug — a comment is not a literal, and an instrument that cannot tell
        the difference reports the explanation as the problem.
        """
        import ast
        import pathlib

        here = pathlib.Path(app.__file__).parent
        literals = [node for path in sorted(here.glob("*.py"))
                    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                    if isinstance(node, ast.Constant) and node.value == "Local blogs"]
        assert len(literals) == 1, (
            "the label should be one literal assigned to LOCAL_BLOGS_LABEL; found "
            "%d, at lines %s" % (len(literals), [n.lineno for n in literals]))

    def test_a_blog_event_reports_the_label_whichever_outlet_it_came_from(self):
        post = {"url": "https://e.test/1", "published": NOW.date(), "title": "Weekend"}
        raw = {"title": "Block party", "date": "2026-09-12", "price": "free",
               "description": "A street party."}
        for source in reg.SOURCES:
            event = app._norm_blog_event(raw, post, source)
            assert event["source"] == app.LOCAL_BLOGS_LABEL, source.key
            assert event["source_detail"] == source.name, source.key

    def test_the_outlet_is_still_named_to_the_reader(self):
        """`source` had to become the label; attribution must not be lost with it.
        "via Greenpointers" is most of why a hyperlocal listing is believable."""
        post = {"url": "https://e.test/1", "published": NOW.date(), "title": "Weekend"}
        event = app._norm_blog_event(
            {"title": "Block party", "date": "2026-09-12", "description": "A party."},
            post, reg.by_key("greenpointers"))
        assert "Greenpointers" in event["description"]

    def test_attribution_survives_a_description_at_the_cap(self):
        post = {"url": "https://e.test/1", "published": NOW.date(), "title": "Weekend"}
        event = app._norm_blog_event(
            {"title": "A long one", "date": "2026-09-12", "description": "y" * 400},
            post, reg.by_key("bushwick-daily"))
        assert len(event["description"]) <= 200
        assert event["description"].endswith("via Bushwick Daily")

    def test_the_skint_also_reports_its_own_label(self):
        """It always did — it is the precedent this was measured against."""
        post = {"url": "https://e.test/1", "first": NOW.date(), "last": NOW.date(),
                "title": "FRI-MON"}
        event = app._norm_skint_event(
            {"title": "Block party", "date": "2026-09-12"}, post)
        assert event["source"] == "the skint"


class TestOneBudgetForTheWholeSource:
    """A prose source makes one model call per post. The budget is per *source*.

    Handing each call the whole budget meant three outlets could spend three
    times it, and that is exactly what happened the moment an empty answer
    started triggering failover instead of being accepted:

        [the skint] gave up after 90s
        [Local blogs] gave up after 90s
        RuntimeWarning: The executor did not finishing joining its threads

    Before that change the first `[]` was accepted and the source returned
    nothing quickly; after it, each post worked down a ladder of nine providers.
    Nine rungs at up to 75 seconds each is not a budget anyone set.
    """

    def _stub(self, monkeypatch, pages):
        http = FakeHTTP(pages)
        monkeypatch.setattr(app, "_http", http)
        return http

    def _feed(self, url, body):
        return rss([("Greenpoint This Week", url,
                     rfc2822(datetime(2026, 9, 11, tzinfo=timezone.utc)), body)])

    def test_a_post_that_eats_the_budget_stops_the_outlets_after_it(
            self, providers, monkeypatch, capsys):
        listing = "Doors at 7pm, $15. Free before 9pm. At 10pm, $20. " * 20
        pages = {}
        for source in reg.SOURCES:
            pages[source.feed] = self._feed(source.feed + "post", listing)
            pages[source.feed + "post"] = "<article>%s</article>" % listing
        self._stub(monkeypatch, pages)

        # A budget small enough that one call exhausts it.
        monkeypatch.setattr(app, "_llm_deadline", lambda: 0.05)

        calls = []

        def slow(prompt, _deadline=None):
            calls.append(prompt)
            time.sleep(0.12)
            return []

        asyncio.run(app._fetch_local_blogs(
            "2026-09-12", neighborhood="bushwick", extract=slow))

        assert len(calls) == 1, (
            "every outlet after the first spent the budget again: %d calls"
            % len(calls))
        assert "out of model budget" in capsys.readouterr().out

    def test_the_remaining_outlets_are_not_even_fetched(
            self, providers, monkeypatch):
        """Breaking out of the inner loop alone still requested every remaining
        outlet's feed, to discover there was nothing left to spend on it."""
        listing = "Doors at 7pm, $15. Free before 9pm. At 10pm, $20. " * 20
        pages = {}
        for source in reg.SOURCES:
            pages[source.feed] = self._feed(source.feed + "post", listing)
            pages[source.feed + "post"] = "<article>%s</article>" % listing
        http = self._stub(monkeypatch, pages)
        monkeypatch.setattr(app, "_llm_deadline", lambda: 0.05)

        def slow(prompt, _deadline=None):
            time.sleep(0.12)
            return []

        asyncio.run(app._fetch_local_blogs(
            "2026-09-12", neighborhood="bushwick", extract=slow))

        feeds = [u for u in http.asked if u in {s.feed for s in reg.SOURCES}]
        assert len(feeds) <= 1, (
            "a feed was fetched for an outlet there was no budget to read: %s"
            % feeds)

    def test_the_budget_shrinks_rather_than_resetting(self, monkeypatch):
        import time as real_time

        monkeypatch.setattr(app, "_llm_deadline", lambda: 10.0)
        started = real_time.monotonic()
        first = app._llm_budget_left(started)
        real_time.sleep(0.05)
        second = app._llm_budget_left(started)
        assert second < first
        assert first <= 10.0

    def test_it_never_goes_negative(self, monkeypatch):
        import time as real_time

        monkeypatch.setattr(app, "_llm_deadline", lambda: 0.0)
        assert app._llm_budget_left(real_time.monotonic() - 100) == 0.0

    def test_each_call_is_given_what_is_left_not_the_whole_budget(
            self, providers, monkeypatch):
        """The call that matters: the deadline handed to the ladder has to be
        the remaining budget, or the ladder will happily plan past it."""
        listing = "Doors at 7pm, $15. Free before 9pm. At 10pm, $20. " * 20
        pages = {}
        for source in reg.SOURCES:
            pages[source.feed] = self._feed(source.feed + "post", listing)
            pages[source.feed + "post"] = "<article>%s</article>" % listing
        self._stub(monkeypatch, pages)
        monkeypatch.setattr(app, "_llm_deadline", lambda: 5.0)

        seen = []

        def spy(prompt, deadline=None):
            seen.append(deadline)
            time.sleep(0.05)
            return [{"title": "A thing", "date": "2026-09-12",
                     "description": "x", "price": "free"}]

        asyncio.run(app._fetch_local_blogs(
            "2026-09-12", neighborhood="bushwick", extract=spy))

        assert len(seen) >= 2, seen
        assert all(d is not None for d in seen), seen
        assert seen[1] < seen[0], (
            "the second call was given as much budget as the first: %s" % seen)
