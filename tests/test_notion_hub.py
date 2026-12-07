"""The hub: finding a section's database under the SuperApp page, and upsert.

Driven through `httpx.MockTransport`, so the requests the walk makes are the
ones asserted on — a Hub that found the database by some other route would
fail here, and a second lookup that walked again would be counted.
"""

from __future__ import annotations

import json

import httpx
import pytest

from core import notion_hub
from core.notion import Client, NotionError

ROOT = "4c0ffee0-1234-4abc-8def-0123456789ab"
PAGE = "11111111-1111-1111-1111-111111111111"
DATABASE = "22222222-2222-2222-2222-222222222222"
SOURCE = "33333333-3333-3333-3333-333333333333"


def _rt(text):
    return [{"type": "text", "plain_text": text, "text": {"content": text}}]


def _typed(properties):
    """What Notion hands back: each property with its type named."""
    out = {}
    for name, prop in properties.items():
        (kind, value), = prop.items()
        if kind in ("title", "rich_text"):
            value = [{"plain_text": p["text"]["content"]} for p in value]
        out[name] = {"type": kind, kind: value}
    return out


class Notion:
    """Enough of Notion to walk a page tree and hold rows."""

    def __init__(self):
        self.rows = {}            # page id -> properties (Notion shapes)
        self.calls = []
        self.trashed = []
        self.children = {}        # block id -> appended children
        self.deleted = []
        self.missing_source = False

    def transport(self):
        return httpx.MockTransport(self.handle)

    def handle(self, request):
        path = request.url.path
        self.calls.append((request.method, path))
        if path == "/v1/blocks/{}/children".format(ROOT):
            return httpx.Response(200, json={"results": [
                {"id": "x", "type": "child_page", "child_page": {"title": "Date Night"}},
                {"id": PAGE, "type": "child_page", "child_page": {"title": "Recipe Box"}},
            ], "has_more": False})
        if path == "/v1/blocks/{}/children".format(PAGE):
            return httpx.Response(200, json={"results": [
                {"id": "p", "type": "paragraph", "paragraph": {"rich_text": _rt("hello")}},
                {"id": DATABASE, "type": "child_database", "child_database": {"title": "Recipes"}},
            ], "has_more": False})
        if path == "/v1/databases/{}".format(DATABASE):
            return httpx.Response(200, json={"object": "database", "data_sources": [{"id": SOURCE, "name": "Recipes"}]})
        if path == "/v1/data_sources/{}/query".format(SOURCE):
            if self.missing_source:
                return httpx.Response(404, json={"object": "error", "code": "object_not_found", "message": "gone"})
            return httpx.Response(200, json={"results": [
                {"object": "page", "id": pid, "url": "u", "last_edited_time": "2026-10-19T00:00:00.000Z",
                 "properties": props} for pid, props in self.rows.items()], "has_more": False})
        if path == "/v1/pages" and request.method == "POST":
            body = json.loads(request.content)
            pid = "page-{}".format(len(self.rows) + 1)
            self.rows[pid] = _typed(body["properties"])
            if body.get("children"):
                self.children[pid] = body["children"]
            return httpx.Response(200, json={"object": "page", "id": pid, "properties": body["properties"]})
        if path.startswith("/v1/pages/") and request.method == "PATCH":
            pid = path.rsplit("/", 1)[1]
            body = json.loads(request.content)
            if body.get("in_trash"):
                self.trashed.append(pid)
            self.rows.setdefault(pid, {}).update(_typed(body.get("properties") or {}))
            return httpx.Response(200, json={"object": "page", "id": pid, "properties": self.rows[pid]})
        if path.startswith("/v1/blocks/") and path.endswith("/children") and request.method == "GET":
            pid = path.split("/")[3]
            return httpx.Response(200, json={"results": [{"id": "old-" + pid, "type": "paragraph"}], "has_more": False})
        if path.startswith("/v1/blocks/") and path.endswith("/children") and request.method == "PATCH":
            pid = path.split("/")[3]
            self.children[pid] = json.loads(request.content)["children"]
            return httpx.Response(200, json={"results": []})
        if path.startswith("/v1/blocks/") and request.method == "DELETE":
            self.deleted.append(path.rsplit("/", 1)[1])
            return httpx.Response(200, json={})
        return httpx.Response(404, json={"object": "error", "code": "object_not_found", "message": path})


@pytest.fixture
def notion(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    monkeypatch.setenv("NOTION_TOKEN", "secret_test")
    monkeypatch.setenv("NOTION_SUPERAPP_PAGE", ROOT)
    return Notion()


def hub_for(notion):
    return notion_hub.Hub(Client("secret_test", http=httpx.Client(transport=notion.transport())))


class TestFinding:
    def test_walks_the_superapp_page_by_title_and_remembers(self, notion):
        hub = hub_for(notion)
        assert hub.source("kitchen", "Recipes") == SOURCE
        walked = [p for _m, p in notion.calls]
        assert "/v1/blocks/{}/children".format(ROOT) in walked
        assert "/v1/databases/{}".format(DATABASE) in walked
        notion.calls.clear()
        assert hub.source("kitchen", "Recipes") == SOURCE
        assert notion.calls == [], "the second lookup should come from the cache"
        with open(notion_hub.cache_path(), encoding="utf-8") as handle:
            assert json.load(handle) == {"kitchen/Recipes": SOURCE}

    def test_a_missing_database_says_which_page_lacks_it(self, notion):
        with pytest.raises(NotionError, match="no database titled 'Pantry'"):
            hub_for(notion).source("kitchen", "Pantry")
        with pytest.raises(NotionError, match="no 'Trip' page"):
            hub_for(notion).source("trip", "Anything")

    def test_a_remembered_id_that_stops_answering_is_looked_up_again_once(self, notion):
        hub = hub_for(notion)
        hub.source("kitchen", "Recipes")
        notion.missing_source = True
        with pytest.raises(NotionError):
            hub.rows("kitchen", "Recipes")
        # The stale id was forgotten; the walk found the same one and gave up
        # rather than looping.
        assert sum(1 for m, p in notion.calls if p.endswith("/query")) == 1

    def test_the_page_can_be_pointed_elsewhere(self, monkeypatch):
        monkeypatch.setenv("NOTION_SUPERAPP_PAGE", "https://www.notion.so/SuperApp-aaaaaaaabbbbccccddddeeeeeeeeeeee")
        assert notion_hub.page_id() == "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

    def test_without_a_page_the_hub_is_not_set_up(self, notion, monkeypatch):
        """No built-in page: an unset NOTION_SUPERAPP_PAGE is like an unset
        token, so every sync stands down instead of walking from nowhere."""
        assert notion_hub.configured()
        monkeypatch.delenv("NOTION_SUPERAPP_PAGE")
        assert notion_hub.page_id() == ""
        assert not notion_hub.configured()
        with hub_for(notion) as hub, pytest.raises(NotionError, match="NOTION_SUPERAPP_PAGE"):
            hub.source("kitchen", "Recipes")
        assert notion.calls == []


class TestUpsert:
    def _props(self, item):
        return {"Title": {"title": _rt(item["name"])}, "App id": {"number": item["id"]}}

    def test_creates_updates_and_leaves_alone(self, notion):
        hub = hub_for(notion)
        source = hub.source("kitchen", "Recipes")
        items = [(1, {"id": 1, "name": "Soup", "v": 1}), (2, {"id": 2, "name": "Bread", "v": 1})]
        first = notion_hub.upsert(hub.client, source, items, self._props,
                                  stale=lambda item, found: found["props"].get("Title") != item["name"],
                                  children_of=lambda item: [{"type": "paragraph"}])
        assert (first["created"], first["updated"], first["unchanged"]) == (2, 0, 0)
        assert notion.children["page-1"] == [{"type": "paragraph"}]
        # The same items again: nothing to do, and no body rewritten.
        again = notion_hub.upsert(hub.client, source, items, self._props,
                                  stale=lambda item, found: found["props"].get("Title") != item["name"],
                                  children_of=lambda item: [{"type": "paragraph"}])
        assert (again["created"], again["updated"], again["unchanged"]) == (0, 0, 2)
        assert notion.deleted == []
        # One renamed: updated, and its body replaced (old block deleted).
        items[0] = (1, {"id": 1, "name": "Stew", "v": 2})
        third = notion_hub.upsert(hub.client, source, items[:1], self._props,
                                  stale=lambda item, found: found["props"].get("Title") != item["name"],
                                  children_of=lambda item: [{"type": "heading_2"}])
        assert (third["created"], third["updated"], third["unchanged"]) == (0, 1, 0)
        assert notion.deleted == ["old-page-1"]
        assert [o["props"]["App id"] for o in third["orphans"]] == [2]
        assert third["pages"][1] == "page-1"

    def test_numbers_match_whether_notion_says_7_or_7_point_0(self):
        assert notion_hub._norm_key(7.0) == notion_hub._norm_key(7) == notion_hub._norm_key("7")
        assert notion_hub._norm_key("abc ") == "abc"

    def test_trash_sends_rows_to_notions_trash(self, notion):
        hub = hub_for(notion)
        source = hub.source("kitchen", "Recipes")
        notion_hub.upsert(hub.client, source, [(9, {"id": 9, "name": "Gone"})], self._props)
        rows = hub.rows("kitchen", "Recipes")
        assert notion_hub.trash(hub.client, rows) == 1
        assert notion.trashed == ["page-1"]


class TestDates:
    def test_sqlite_stamps_and_notion_dates_meet_in_utc(self):
        assert notion_hub.iso_utc("2026-10-18 03:00:00") == "2026-10-18T03:00:00Z"
        assert notion_hub.iso_utc({"start": "2026-10-18T03:00:00.000+00:00"}) == "2026-10-18T03:00:00Z"
        assert notion_hub.iso_utc({"start": "2026-10-17T23:00:00.000-04:00"}) == "2026-10-18T03:00:00Z"
        assert notion_hub.iso_utc(None) is None
        assert notion_hub.iso_utc("yesterday") is None
        assert notion_hub.date_start({"start": "2026-10-18T03:00:00Z"}) == "2026-10-18"
        assert notion_hub.date_start(None) == ""
