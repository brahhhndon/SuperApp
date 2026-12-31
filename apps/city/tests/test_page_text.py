"""Reading a feed or a page in one pass, whatever is in it."""

import asyncio
import time

import pytest

import city as app
import event_facts
import ranking
from core import page_text


def test_words_come_out_and_scripts_do_not():
    assert page_text.strip_html("<p>Jazz &amp; wine</p><script>x < 1</script><p>8pm</p>") == "Jazz & wine\n8pm"


def test_links_are_numbered_after_their_words():
    text, links = page_text.with_links(
        '<a href="https://a.test/1">Barbes</a>, 8pm. <a href="/about">us</a> <a href="https://a.test/2">Roulette</a>')
    assert text == "Barbes [link 1] , 8pm. us Roulette [link 2]"
    assert links == ["https://a.test/1", "https://a.test/2"]


def test_an_unclosed_nav_keeps_the_article():
    assert "The market opens Saturday" in page_text.article("<nav><p>The market opens Saturday</p>", 0.4)[0]
    assert page_text.article("<nav>Menu</nav><p>The market</p>", 0.4)[0] == "The market"


def test_an_atom_title_with_a_type_is_read():
    """Eater's feed: every title was missed, so no post was ever a listing."""
    item = next(page_text.feed_items('<entry xml:lang="en"><title type="html"><![CDATA[This &amp; That]]></title></entry>'))
    assert page_text.field(item, "title") == "This & That"
    assert page_text.field("<title/>", "title") == ""


@pytest.mark.parametrize("piece", [
    "<nav>", "<nav", "<", "<a href='", "<!--", "<script>", "<article>", "&", "<item>", "<item ", "<entry",
    "<title ", "<nav></nav>", "<article><nav>", "<![CDATA[", "</", "<p>a</p>",
])
def test_no_page_takes_long(piece):
    """200 KB of unclosed <nav> held the server for over twelve seconds."""
    page = piece * (200_000 // len(piece))
    for read in (lambda: page_text.strip_html(page), lambda: page_text.with_links(page),
                 lambda: page_text.article(page, 0.4), lambda: list(page_text.feed_items(page)),
                 lambda: page_text.field(page, "title"), lambda: app._blog_article(page),
                 lambda: app._showable(page), lambda: app._clean_description(page)):
        began = time.process_time()
        read()
        assert time.process_time() - began < 2


@pytest.mark.parametrize("piece", ["1", "1 ", "7-", "7pm", " ", "$1,", "free ", "a|", "12:00 (noon) "])
def test_no_title_or_time_takes_long(piece):
    text = piece * (200_000 // len(piece))
    for read in (event_facts._clock_span, event_facts._classify_time, ranking._title_key, event_facts._stated_price,
                 lambda t: ranking._title_words({"title": t})):
        began = time.process_time()
        read(text)
        assert time.process_time() - began < 2


def test_what_a_page_says_of_itself():
    head = page_text.head(
        '<title>Soup &amp; more</title><title>Second</title><meta content="A soup" name="Description">'
        '<meta property="og:title" content="Soup"/><meta property="og:title" content="Other"><meta name="empty">'
        "<script>var a = '<title>no</title>'</script>"
        '<script type="application/ld+json">{"a": "<b>"}</script><script type="application/ld+json">{"never": ')
    assert head.title == "Soup & more"
    assert head.meta == {"description": "A soup", "og:title": "Soup"}
    assert head.ld == ['{"a": "<b>"}']


def test_a_short_feed_body_sends_it_to_the_page(monkeypatch):
    """Bushwick Daily's feed went from whole articles to a teaser."""
    source = next(s for s in app.sources_registry.SOURCES if s.reads_from == "feed")
    asked = []

    async def fetch(url, *a, **k):
        asked.append(url)
        return "<p>%s</p>" % ("Doors at 8pm. " * 200)

    monkeypatch.setattr(app, "_fetch_on_site", fetch)
    post = {"url": "https://blog.test/p", "text": "A teaser.", "title": "This week", "links": []}
    assert len(asyncio.run(app._blog_post_text(post, source))) > 1000 and asked == ["https://blog.test/p"]
    asked.clear()
    post["text"] = "Doors at 8pm. " * 100
    assert asyncio.run(app._blog_post_text(post, source)) == post["text"] and asked == []
