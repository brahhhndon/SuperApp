"""RSS parsing for the Discoveries pipeline.

Parses against fixture XML, not a live fetch — the real endpoint was verified
by hand (see the module docstring in app/services/news_search.py for what
that confirmed, including why the <link> field is a Google redirect URL and
why that's fine for what it's used for).
"""

import time

import httpx
import pytest

from app.services import news_search
from core import image_url, page


SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
<channel>
<title>"restaurant opening Greenpoint" - Google News</title>
<item>
<title>Arthur Opens in Greenpoint - Resy</title>
<link>https://news.google.com/rss/articles/abc123?oc=5</link>
<pubDate>Tue, 07 Apr 2026 07:00:00 GMT</pubDate>
<source url="https://resy.com">Resy</source>
</item>
<item>
<title>The Brooklyn Hit List - The Infatuation</title>
<link>https://news.google.com/rss/articles/def456?oc=5</link>
<pubDate>Mon, 06 Apr 2026 12:00:00 GMT</pubDate>
<source url="https://theinfatuation.com">The Infatuation</source>
</item>
</channel>
</rss>"""


def test_parses_titles_links_and_sources():
    articles = news_search._parse_rss(SAMPLE_RSS)

    assert len(articles) == 2
    assert articles[0].title == "Arthur Opens in Greenpoint - Resy"
    assert articles[0].link == "https://news.google.com/rss/articles/abc123?oc=5"
    assert articles[0].source == "Resy"
    assert articles[0].source_url == "https://resy.com"
    assert articles[0].published_at == "Tue, 07 Apr 2026 07:00:00 GMT"


def test_empty_channel_returns_no_articles():
    empty = """<?xml version="1.0"?><rss version="2.0"><channel><title>x</title></channel></rss>"""
    assert news_search._parse_rss(empty) == []


def test_an_item_with_no_title_is_skipped():
    xml = """<?xml version="1.0"?><rss version="2.0"><channel>
    <item><link>https://example.com/a</link></item>
    <item><title>Real Title</title><link>https://example.com/b</link></item>
    </channel></rss>"""
    articles = news_search._parse_rss(xml)
    assert [a.title for a in articles] == ["Real Title"]


def test_missing_optional_fields_default_to_none():
    xml = """<?xml version="1.0"?><rss version="2.0"><channel>
    <item><title>Bare Title Only</title></item>
    </channel></rss>"""
    articles = news_search._parse_rss(xml)
    assert articles[0].title == "Bare Title Only"
    assert articles[0].link is None
    assert articles[0].source is None
    assert articles[0].source_url is None
    assert articles[0].published_at is None


def test_google_news_articles_never_carry_body_text():
    """The whole reason a second, curated source path exists — Google's own
    feed never has more than a headline."""
    articles = news_search._parse_rss(SAMPLE_RSS)
    assert all(a.body_text is None for a in articles)


# ── content:encoded (RSS) ────────────────────────────────────────────────────

RSS_WITH_CONTENT = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
<title>Greenpointers</title>
<item>
<title>A New Wine Bar Opens</title>
<link>https://greenpointers.com/2026/08/a-new-wine-bar-opens/</link>
<content:encoded><![CDATA[<p>Full <b>article</b> text goes here.</p>]]></content:encoded>
</item>
</channel>
</rss>"""


def test_content_encoded_is_stripped_into_body_text():
    articles = news_search._parse_rss(RSS_WITH_CONTENT)
    assert articles[0].body_text == "Full article text goes here."


# ── Atom ──────────────────────────────────────────────────────────────────────

SAMPLE_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<title>Eater NY</title>
<entry>
<title type="html">ICYMI: A Wine Bar-Vodka Bar Switcheroo</title>
<link rel="self" type="application/atom+xml" href="https://ny.eater.com/rss/index.xml" />
<link rel="alternate" type="text/html" href="https://ny.eater.com/news/413160/nyc-restaurant-news" />
<published>2026-08-07T13:00:00-04:00</published>
<updated>2026-08-07T11:57:27-04:00</updated>
<content type="html"><![CDATA[<p>Parcelle Wine closed. <b>Vodka Bar</b> is taking over.</p>]]></content>
</entry>
<entry>
<title>No Content, Just a Summary</title>
<link rel="alternate" href="https://ny.eater.com/news/2" />
<updated>2026-08-06T09:00:00Z</updated>
<summary>A short summary only.</summary>
</entry>
</feed>"""


def test_parses_atom_entries_preferring_the_alternate_link():
    articles = news_search._parse_atom(SAMPLE_ATOM)

    assert len(articles) == 2
    first = articles[0]
    assert first.title == "ICYMI: A Wine Bar-Vodka Bar Switcheroo"
    assert first.link == "https://ny.eater.com/news/413160/nyc-restaurant-news"
    assert first.published_at == "2026-08-07T13:00:00-04:00"  # <published>, not <updated>
    assert first.body_text == "Parcelle Wine closed. Vodka Bar is taking over."


def test_atom_falls_back_to_updated_and_summary_when_published_and_content_are_absent():
    second = news_search._parse_atom(SAMPLE_ATOM)[1]
    assert second.published_at == "2026-08-06T09:00:00Z"
    assert second.body_text == "A short summary only."


def test_atom_entry_with_no_title_is_skipped():
    xml = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
    <entry><link rel="alternate" href="https://example.com/a" /></entry>
    <entry><title>Real Title</title><link rel="alternate" href="https://example.com/b" /></entry>
    </feed>"""
    articles = news_search._parse_atom(xml)
    assert [a.title for a in articles] == ["Real Title"]


def test_atom_invalid_xml_raises_a_clear_error():
    with pytest.raises(ValueError, match="not valid XML"):
        news_search._parse_atom("not xml <<<")


# ── fetch_direct_feed ────────────────────────────────────────────────────────


@pytest.fixture
def web(monkeypatch):
    """Stands in for the network under core/page.py: `web.pages` is {url: text, a
    redirect's {"to": …}, or a status}, `web.asked` each address asked, in order."""
    class Web:
        pages, asked, hosts = {}, [], {}

    out = Web()
    out.pages, out.asked, out.hosts = {}, [], {}

    def answer(request):
        # A request goes to the address that was checked; the site is in its Host header.
        url = "{}://{}{}".format(request.url.scheme, request.headers["host"], request.url.raw_path.decode())
        out.asked.append(url)
        said = out.pages[url]
        if isinstance(said, Exception):
            raise said
        if isinstance(said, int):
            return httpx.Response(said)
        if isinstance(said, dict):
            return httpx.Response(302, headers={"location": said["to"]})
        return httpx.Response(200, content=said)

    monkeypatch.setattr(page, "_transport", httpx.MockTransport(answer))
    monkeypatch.setattr(image_url, "addresses", lambda host: out.hosts.get(host, ["93.184.215.14"]))
    return out


def test_fetch_direct_feed_dispatches_rss_and_backfills_source(web):
    web.pages["https://greenpointers.com/feed/"] = RSS_WITH_CONTENT
    articles = news_search.fetch_direct_feed("https://greenpointers.com/feed/")
    assert articles[0].source == "Greenpointers"
    assert articles[0].source_url == "https://greenpointers.com"


def test_fetch_direct_feed_dispatches_atom_and_backfills_source(web):
    web.pages["https://ny.eater.com/rss/index.xml"] = SAMPLE_ATOM
    articles = news_search.fetch_direct_feed("https://ny.eater.com/rss/index.xml", limit=1)
    assert len(articles) == 1  # limit applied
    assert articles[0].source == "Eater NY"
    assert articles[0].source_url == "https://ny.eater.com"


def test_fetch_direct_feed_raises_on_an_unrecognized_root(web):
    web.pages["https://example.com/feed/"] = "<somethingelse></somethingelse>"
    with pytest.raises(ValueError, match="Unrecognized feed format"):
        news_search.fetch_direct_feed("https://example.com/feed/")


def test_fetch_direct_feed_raises_on_a_non_200(web):
    web.pages["https://example.com/feed/"] = 503
    with pytest.raises(page.PageError, match="503"):
        news_search.fetch_direct_feed("https://example.com/feed/")


def test_a_feed_inside_the_network_or_without_end_is_not_read(web, monkeypatch):
    web.hosts["lan.example"] = ["192.168.1.20"]
    with pytest.raises(page.NotPublic):
        news_search.fetch_direct_feed("https://lan.example/feed/")
    assert web.asked == []
    monkeypatch.setattr(news_search, "_MAX_FEED_BYTES", 1000)
    web.pages["https://example.com/feed/"] = "<rss>" + "x" * 2000
    with pytest.raises(page.TooLarge):
        news_search.fetch_direct_feed("https://example.com/feed/")


@pytest.mark.parametrize("unit", ["<", "<script", "<style>", "<p", "&"])
def test_a_feeds_markup_is_read_in_one_pass(unit):
    began = time.process_time()
    news_search._strip_html(unit * (1_000_000 // len(unit)))
    assert time.process_time() - began < 3


def test_a_feeds_markup_becomes_words():
    assert news_search._strip_html("<p>Now&nbsp;open</p><script>x()</script><p>in Bushwick</p>") == "Now open in Bushwick"


# ── fetch_article_body ───────────────────────────────────────────────────────


def test_fetch_article_body_returns_extracted_text(web, monkeypatch):
    web.pages["https://example.com/a"] = "<html><body><article>Real content.</article></body></html>"
    monkeypatch.setattr(news_search.trafilatura, "extract", lambda html, **k: "Real content.")
    assert news_search.fetch_article_body("https://example.com/a") == "Real content."


def test_fetch_article_body_never_raises_on_a_network_error(web):
    web.pages["https://example.com/a"] = httpx.ConnectError("no route")
    assert news_search.fetch_article_body("https://example.com/a") is None


def test_fetch_article_body_returns_none_when_extraction_finds_nothing(web, monkeypatch):
    web.pages["https://example.com/a"] = "<html><body>mostly nav and ads</body></html>"
    monkeypatch.setattr(news_search.trafilatura, "extract", lambda html, **k: None)
    assert news_search.fetch_article_body("https://example.com/a") is None


def test_invalid_xml_raises_a_clear_error():
    with pytest.raises(ValueError, match="not valid XML"):
        news_search._parse_rss("this is not xml at all <<<")


def test_fetch_builds_the_expected_url_and_applies_the_limit(monkeypatch):
    captured = {}

    class FakeResponse:
        text = SAMPLE_RSS

        def raise_for_status(self):
            pass

    def fake_get(url, timeout, headers):
        captured["url"] = url
        captured["headers"] = headers
        return FakeResponse()

    monkeypatch.setattr(news_search.httpx, "get", fake_get)

    articles = news_search.fetch_google_news_rss("restaurant opening Greenpoint Brooklyn", limit=1)

    assert "news.google.com/rss/search" in captured["url"]
    assert "restaurant+opening+Greenpoint+Brooklyn" in captured["url"]
    assert "hl=en-US" in captured["url"]
    assert "User-Agent" in captured["headers"]
    assert len(articles) == 1  # limit applied, even though the fixture has 2


def test_fetch_raises_on_a_non_200(monkeypatch):
    import httpx as real_httpx

    class FakeResponse:
        def raise_for_status(self):
            raise real_httpx.HTTPStatusError("boom", request=None, response=None)

    monkeypatch.setattr(news_search.httpx, "get", lambda *a, **k: FakeResponse())

    with pytest.raises(real_httpx.HTTPStatusError):
        news_search.fetch_google_news_rss("query")


def test_fetch_article_body_never_fetches_a_private_address(web, monkeypatch):
    """A feed's link to the LAN is not fetched, nor is a redirect to one."""
    web.hosts.update({"192.168.1.20": ["192.168.1.20"], "localhost": ["127.0.0.1"]})
    web.pages["https://example.com/a"] = {"to": "http://192.168.1.20:8090/admin"}
    monkeypatch.setattr(news_search.trafilatura, "extract", lambda html, **k: "secret")

    assert news_search.fetch_article_body("http://localhost:8090/") is None
    assert news_search.fetch_article_body("file:///etc/passwd") is None
    assert news_search.fetch_article_body("https://example.com/a") is None
    assert web.asked == ["https://example.com/a"]


# ── booking platforms: never fetched on a schedule ──────────────────────────


def test_fetch_article_body_never_fetches_a_booking_platform(web, monkeypatch):
    """Every caller runs unattended, and nothing scheduled asks Resy,
    OpenTable, Tock or SevenRooms (CLAUDE.md). A search hit on one is refused
    before any request, and so is a restaurant site's redirect onto one."""
    web.pages.update({
        "https://torrisi.example/": {"to": "https://www.opentable.com/r/torrisi-new-york"},
        "https://carbone.example/book": {"to": "/go"},
        "https://carbone.example/go": {"to": "https://blog.resy.com/2026/11/carbone"},
    })
    monkeypatch.setattr(news_search.trafilatura, "extract", lambda html, **k: "platform text")

    for url in (
        "https://resy.com/cities/new-york-ny/venues/torrisi",
        "https://blog.resy.com/2026/11/openings",
        "https://www.opentable.com/r/torrisi-new-york",
        "https://www.opentable.co.uk/r/x",
        "https://www.exploretock.com/torrisi",
        "https://tock.com/torrisi",
        "https://www.sevenrooms.com/reservations/torrisi",
    ):
        assert news_search.fetch_article_body(url) is None
    assert web.asked == []

    assert news_search.fetch_article_body("https://torrisi.example/") is None
    assert news_search.fetch_article_body("https://carbone.example/book") is None
    # Only the restaurants' own sites were asked; neither platform hop was.
    assert web.asked == ["https://torrisi.example/", "https://carbone.example/book", "https://carbone.example/go"]


def test_fetch_direct_feed_never_follows_a_redirect_onto_a_booking_platform(web):
    web.pages["https://moved.example/feed/"] = {"to": "https://blog.resy.com/feed/"}
    with pytest.raises(ValueError, match="booking platform"):
        news_search.fetch_direct_feed("https://moved.example/feed/")
    with pytest.raises(ValueError, match="booking platform"):
        news_search.fetch_direct_feed("https://blog.resy.com/feed/")
    assert web.asked == ["https://moved.example/feed/"]


def test_fetch_article_body_stops_at_the_size_cap(web, monkeypatch):
    monkeypatch.setattr(news_search, "_MAX_ARTICLE_BYTES", 1000)
    web.pages["https://example.com/huge"] = "x" * 1001
    monkeypatch.setattr(news_search.trafilatura, "extract", lambda html, **k: "too big")
    assert news_search.fetch_article_body("https://example.com/huge") is None
