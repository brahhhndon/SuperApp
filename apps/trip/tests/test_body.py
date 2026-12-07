"""A page's write-up, read on request and kept until Notion edits the page;
and a stop's tickets, with URLs fresh from Notion.

Block shapes are developers.notion.com's (type-keyed, `rich_text`,
`has_children`); the fake answers them for one page with a nested toggle.
"""

import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.trip import body, db as trip_db, notion
from apps.trip.routes import api_router

PAGE = "5e1f0a11-0123-4567-89ab-cdef01234567"


def rt(text, **marks):
    return [{"type": "text", "plain_text": text, "href": marks.pop("href", None),
             "annotations": {"bold": False, "italic": False, "code": False, **marks}}]


def block(bid, kind, text=None, children=False, **extra):
    inner = {"rich_text": rt(text)} if text is not None else {}
    inner.update(extra)
    return {"object": "block", "id": bid, "type": kind, kind: inner, "has_children": children}


TOP = [
    block("b1", "heading_2", "At a glance"),
    block("b2", "paragraph", "Michelin ★ since 2020."),
    block("b3", "bulleted_list_item", "Guava roll at the bakery"),
    block("b4", "numbered_list_item", "Book on Tock"),
    block("b5", "numbered_list_item", "Arrive early"),
    block("b6", "toggle", "Contacts", children=True),
    block("b7", "callout", "Cash only at the bakery", icon={"type": "emoji", "emoji": "💵"}),
    block("b8", "table", children=True),
    {"object": "block", "id": "b9", "type": "bookmark", "bookmark": {"url": "https://rosetta.com.mx", "caption": []},
     "has_children": False},
    block("b10", "divider"),
]
NESTED = [block("c1", "paragraph", "WhatsApp +52 55 5010 8090")]


class FakeNotion:
    def __init__(self):
        self.calls = []

    def __call__(self, request):
        self.calls.append(request.url.path)
        path = request.url.path
        if path == "/v1/blocks/{}/children".format(PAGE):
            if request.url.params.get("start_cursor"):
                return httpx.Response(200, json={"results": TOP[5:], "has_more": False, "next_cursor": None})
            return httpx.Response(200, json={"results": TOP[:5], "has_more": True, "next_cursor": "c"})
        if path == "/v1/blocks/b6/children":
            return httpx.Response(200, json={"results": NESTED, "has_more": False, "next_cursor": None})
        if path == "/v1/pages/" + PAGE:
            return httpx.Response(200, json={"object": "page", "id": PAGE, "properties": {"Tickets": {
                "type": "files", "files": [
                    {"name": "lucha.pdf", "type": "file", "file": {"url": "https://s3/lucha?sig=1",
                                                                     "expiry_time": "2026-10-18T23:00:00.000Z"}},
                    {"name": "qr", "type": "external", "external": {"url": "https://example.com/qr.png"}},
                ]}}})
        return httpx.Response(404, json={"code": "object_not_found", "message": path})


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    monkeypatch.setenv("NOTION_TOKEN", "secret_test")
    trip_db.boot()
    conn = trip_db.connect()
    conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('itinerary', ?, NULL, '2026-10-18T10:00:00.000Z', '{}')", (PAGE,))
    conn.commit()
    conn.close()


def client(fake):
    return notion.Client("secret_test", http=httpx.Client(transport=httpx.MockTransport(fake)))


class TestRendering:
    def test_markdown_from_blocks_following_the_cursor_and_one_level_down(self, snapshot):
        fake = FakeNotion()
        got = body.get(PAGE, client=client(fake))
        assert got["markdown"] == "\n".join([
            "## At a glance",
            "Michelin ★ since 2020.",
            "- Guava roll at the bakery",
            "1. Book on Tock",
            "2. Arrive early",
            "**Contacts**",
            "  WhatsApp +52 55 5010 8090",
            "> 💵 Cash only at the bakery",
            "[https://rosetta.com.mx](https://rosetta.com.mx)",
            "---",
        ])
        assert got["skipped"] == 1                       # the table
        assert got["cached"] is False

    def test_marks_and_links_survive(self):
        lines, _ = body.render([{"type": "paragraph", "has_children": False, "paragraph": {"rich_text": [
            {"plain_text": "Book ", "annotations": {}},
            {"plain_text": "now", "annotations": {"bold": True}, "href": "https://x.test"},
        ]}}])
        assert lines == ["Book [**now**](https://x.test)"]


class TestTheCache:
    def test_read_once_until_notion_edits_the_page(self, snapshot):
        fake = FakeNotion()
        body.get(PAGE, client=client(fake))
        reads = len(fake.calls)
        again = body.get(PAGE, client=client(fake))
        assert again["cached"] is True and len(fake.calls) == reads
        conn = trip_db.connect()
        conn.execute("UPDATE pages SET edited = '2026-10-19T10:00:00.000Z' WHERE id = ?", (PAGE,))
        conn.commit()
        conn.close()
        assert body.get(PAGE, client=client(fake))["cached"] is False

    def test_a_page_not_in_the_trip_is_refused_before_notion(self, snapshot):
        fake = FakeNotion()
        with pytest.raises(KeyError):
            body.get("not-ours", client=client(fake))
        assert fake.calls == []


class TestTickets:
    def test_fresh_urls_from_the_page(self, snapshot):
        got = body.tickets(PAGE, client=client(FakeNotion()))
        assert got == [
            {"name": "lucha.pdf", "url": "https://s3/lucha?sig=1", "expires": "2026-10-18T23:00:00.000Z"},
            {"name": "qr", "url": "https://example.com/qr.png", "expires": None},
        ]


class TestRoutes:
    @pytest.fixture
    def api(self, snapshot, monkeypatch):
        fake = FakeNotion()
        monkeypatch.setattr(body, "Client", lambda: client(fake))
        app = FastAPI()
        app.include_router(api_router, prefix="/api/trip")
        return TestClient(app)

    def test_body_and_tickets(self, api):
        assert api.get("/api/trip/pages/{}/body".format(PAGE)).json()["markdown"].startswith("## At a glance")
        assert api.get("/api/trip/stops/{}/tickets".format(PAGE)).json()["tickets"][0]["name"] == "lucha.pdf"

    def test_unknown_pages_are_404(self, api):
        assert api.get("/api/trip/pages/nope/body").status_code == 404
        assert api.get("/api/trip/stops/nope/tickets").status_code == 404
