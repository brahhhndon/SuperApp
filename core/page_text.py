"""The words, and what a page says of itself, out of a feed or a web page.

Regular expressions over HTML can take time that grows with the square of the
input. This walks the page once with the standard library's
parser. No network and no section imports.
"""

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser
from dataclasses import dataclass, field as made
from typing import Dict, Iterator, List, Optional, Tuple

# A page is mostly chrome. `header` and `figure` are deliberately not here: a
# newsletter keeps each linked story's headline in a nested header, and a
# figcaption carries a date or a price often enough to be worth a stray caption.
CHROME = frozenset({"nav", "footer", "aside", "form", "noscript", "svg", "select"})
# Block boundaries become line breaks, or adjacent listings run together into
# one sentence and a model reads two events as one.
_BLOCKS = frozenset({"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"})
# Long enough for any real opening tag; a bound, so a run of "<item<item" is
# not searched to the end of the page from every "<".
_ATTRS = r"(?:\s[^<>]{0,2000})?"


class _Words(HTMLParser):
    """Text pieces, with chrome taken back out when its closing tag arrives.

    A chrome tag that never closes keeps its text: dropping everything after a
    stray `<nav>` would lose the article."""

    def __init__(self, chrome: bool = False, links: Optional[List[str]] = None) -> None:
        super().__init__(convert_charrefs=True)
        self.out: List[str] = []
        self.links = links
        self.chrome = chrome
        self.articles: List[Tuple[int, int]] = []
        self._open: Dict[str, List[int]] = {}
        self._hidden = 0                      # inside <script> or <style>
        self._href: Optional[str] = None

    def handle_starttag(self, tag, attrs):
        self.out.append(" \n" if tag == "br" else " ")
        if tag in ("script", "style"):
            self._hidden += 1
        elif self.chrome and (tag in CHROME or tag == "article"):
            self._open.setdefault(tag, []).append(len(self.out))
        elif tag == "a" and self.links is not None:
            href = (dict(attrs).get("href") or "").strip()
            self._href = href if href.startswith(("https://", "http://")) else None

    def handle_startendtag(self, tag, _attrs):  # ty: ignore[lost-keyword-for-regular-parameter]
        self.out.append(" \n" if tag == "br" else " ")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._hidden = max(0, self._hidden - 1)
        elif tag == "a" and self._href and self.links is not None:
            if self._href not in self.links[-1:]:
                self.links.append(self._href)
            self.out.append(" [link {}]".format(len(self.links)))
            self._href = None
        elif self.chrome and self._open.get(tag):
            start = self._open[tag].pop()
            if tag == "article":
                self.articles.append((start, len(self.out)))
            else:
                self._drop_from(start)
        self.out.append(" \n" if tag in _BLOCKS else " ")

    def handle_data(self, data):
        if not self._hidden:
            self.out.append(data)

    def _drop_from(self, start: int) -> None:
        del self.out[start:]
        for starts in self._open.values():
            while starts and starts[-1] > start:
                starts.pop()
        while self.articles and self.articles[-1][1] > start:
            self.articles.pop()


def tidy(text: str) -> str:
    """One space between words, and no blank lines."""
    lines = (" ".join(line.split()) for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def _walk(html: str, chrome: bool = False, links: Optional[List[str]] = None) -> _Words:
    words = _Words(chrome=chrome, links=links)
    words.feed(html)
    words.close()
    return words


def strip_html(html: str) -> str:
    """The text of a fragment: markup, scripts and styles out."""
    if not html:
        return ""
    if "<" not in html:
        return tidy(unescape(html))
    return tidy("".join(_walk(html).out))


def with_links(html: str) -> Tuple[str, List[str]]:
    """The text with "[link 3]" after each linked phrase, and the addresses in
    that order. A model shown only the words has to make an address up; shown a
    number, it can only name one the page has."""
    links: List[str] = []
    return tidy("".join(_walk(html or "", links=links).out)), links


def article(html: str, min_share: float) -> Tuple[str, List[str]]:
    """The prose of a page, chrome out, and its links. An `<article>` is used
    only when it holds at least `min_share` of the page's text: on several
    outlets it is a teaser card, and preferring it lost most of the story."""
    links: List[str] = []
    words = _walk(html or "", chrome=True, links=links)
    # Running totals, so nested articles are measured without joining each.
    total, before = 0, [0]
    for piece in words.out:
        total += len(piece.strip())
        before.append(total)
    best = max(words.articles, key=lambda a: before[a[1]] - before[a[0]], default=None)
    if best and before[best[1]] - before[best[0]] >= total * min_share:
        return tidy("".join(words.out[best[0]:best[1]])), links
    return tidy("".join(words.out)), links


@dataclass
class Head:
    """What a page says of itself."""
    title: str = ""
    meta: Dict[str, str] = made(default_factory=dict)     # by property or name, lower case; the first of each
    ld: List[str] = made(default_factory=list)            # each JSON-LD block, as written


class _Head(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.head = Head()
        self._into: Optional[str] = None                  # "title" or "ld", while inside one
        self._text: List[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            said = dict(attrs)
            for key in (said.get("property"), said.get("name")):
                if key and said.get("content") is not None:
                    self.head.meta.setdefault(key.strip().lower(), said["content"] or "")
        elif tag == "title" and not self.head.title:
            self._into, self._text = "title", []
        elif tag == "script":
            kind = (dict(attrs).get("type") or "").split(";")[0].strip().lower()
            self._into, self._text = ("ld" if kind == "application/ld+json" else None), []

    def handle_startendtag(self, tag, attrs):
        if tag == "meta":
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "title" and self._into == "title":
            self.head.title = "".join(self._text)
            self._into = None
        elif tag == "script" and self._into == "ld":
            self.head.ld.append("".join(self._text))
            self._into = None

    def handle_data(self, data):
        if self._into:
            self._text.append(data)


def head(html: str) -> Head:
    """A page's title, meta tags and JSON-LD blocks. A block that never closes is not one."""
    reader = _Head()
    reader.feed(html or "")
    reader.close()
    return reader.head


def feed_items(xml: str) -> Iterator[str]:
    """The inside of each RSS `<item>` or Atom `<entry>`."""
    for tag in ("item", "entry"):
        opening = re.compile("<{}{}>".format(tag, _ATTRS), re.I)
        closing = re.compile("</{}>".format(tag), re.I)
        at = 0
        while True:
            start = opening.search(xml, at)
            end = closing.search(xml, start.end()) if start else None
            if not start or not end:
                break
            yield xml[start.end():end.start()]
            at = end.end()


def field(item: str, tag: str) -> str:
    """One element's text from a feed item, CDATA and entities undone. Atom
    writes attributes on the tag (`<title type="html">`); a self-closing tag
    has no text."""
    start = re.search(r"<{}{}(?<!/)>".format(re.escape(tag), _ATTRS), item)
    if not start:
        return ""
    end = item.find("</{}>".format(tag), start.end())
    if end < 0:
        return ""
    raw = item[start.end():end].strip()
    if raw.startswith("<![CDATA["):
        raw = raw[9:]
        if raw.endswith("]]>"):
            raw = raw[:-3]
    return unescape(raw).strip()
