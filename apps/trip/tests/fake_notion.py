"""A Notion that lives in memory, for the tests of making a trip.

It is the real `core.notion.Client` with only its HTTP layer (`_call`) replaced, so every request
the app builds (create a database, add properties, create a row, append blocks, query) goes through
the code that ships, and what comes back has Notion's shapes, which `flatten` and `sync` read.

It behaves as the live spike found Notion to:

  * a database made under a page is a `child_database` block of that page, with one data source;
  * writing a select value that is not among the options adds the option;
  * a relation with `dual_property` also makes the column on the other side;
  * a property can be added to a data source after the fact, and a `place` value keeps its pin;
  * a trashed database or page stops being queried and found.

`fail(...)` makes a request fail, before it does anything or after it has (an answer lost on the way
back), so a setup that stops half-way can be resumed in a test.
"""

from __future__ import annotations

import itertools
import re
from typing import Any, Dict, List, Optional

from apps.trip.notion import Client, NotionError

TRAVEL_PLANS = "11111111-1111-4111-8111-111111111111"


class FakeNotion(Client):
    def __init__(self) -> None:
        super().__init__(secret="test", http=object())          # an http handed in means no pacing
        self._ids = itertools.count(1)
        self.sources: Dict[str, Dict[str, Any]] = {}
        self.databases: Dict[str, Dict[str, Any]] = {}
        self.pages: Dict[str, Dict[str, Any]] = {}
        self.children: Dict[str, List[Dict[str, Any]]] = {}
        self.calls: List[Any] = []
        self._failures: List[Dict[str, Any]] = []
        self.strict_trash = False        # True: an edit of something already in the trash is a 400, as Notion probably answers
        self.add_source(TRAVEL_PLANS, "Travel Plans", {"Name": {"type": "title", "title": {}}, "Date": {"type": "date", "date": {}}},
                        parent={"type": "page_id", "page_id": "99999999-9999-4999-8999-999999999999"})

    def close(self) -> None:                                     # nothing to close: there is no connection
        return None

    # ── what a test sets up and reads ───────────────────────────────────────

    def _new(self, kind: str) -> str:
        n = next(self._ids)
        return "{}-0000-4000-8000-{:012d}".format({"page": "aaaaaaaa", "db": "bbbbbbbb", "ds": "cccccccc", "blk": "dddddddd"}[kind], n)

    def add_source(self, source_id: str, title: str, properties: Dict[str, Any], parent: Optional[Dict[str, Any]] = None,
                   database_id: Optional[str] = None) -> str:
        database_id = database_id or self._new("db")
        props = {name: self._schema(name, cfg["type"], cfg.get(cfg["type"])) for name, cfg in properties.items()}
        self.sources[source_id] = {"object": "data_source", "id": source_id, "database_id": database_id, "title": self._rich(title),
                                   "properties": props, "database_parent": parent or {}, "in_trash": False}
        self.databases[database_id] = {"object": "database", "id": database_id, "title": self._rich(title), "in_trash": False,
                                       "data_sources": [{"id": source_id, "name": title}], "parent": parent or {}}
        return database_id

    def add_trip_row(self, name: str, start: str, end: str, **props: Any) -> str:
        """A row in Travel Plans, as someone makes one in Notion by hand: a name and dates, and any column given."""
        page_id = self._new("page")
        notion = {"Name": self._prop("title", name), "Date": self._prop("date", {"start": start, "end": end})}
        for key, (kind, raw) in props.items():
            notion[key.replace("_", " ")] = self._prop(kind, raw)
        self.pages[page_id] = {"object": "page", "id": page_id, "url": "https://notion.so/" + page_id.replace("-", ""),
                               "last_edited_time": "2026-11-11T12:00:00.000Z", "in_trash": False,
                               "parent": {"type": "data_source_id", "data_source_id": TRAVEL_PLANS}, "properties": notion}
        self.children[page_id] = []
        return page_id

    def fail(self, route: str, status: int = 500, times: int = 1, after_write: bool = False, skip: int = 0,
             message: str = "boom") -> None:
        """Make requests matching `route` (a regex on "METHOD /path") fail `times` times, after `skip`
        have passed. `after_write` does the write first and then fails: the answer was lost."""
        self._failures.append({"route": re.compile(route), "status": status, "times": times, "after": after_write,
                               "skip": skip, "message": message})

    def made(self, route: str) -> int:
        """How many requests matching `route` were sent."""
        return sum(1 for c in self.calls if re.search(route, "{} {}".format(c[0], c[1])))

    def page_titles(self, source_id: str) -> List[str]:
        return [self._plain(p["properties"].get("Name") or p["properties"].get("Day") or {}) for p in self.pages.values()
                if (p["parent"].get("data_source_id") == source_id) and not p["in_trash"]]

    def source_named(self, title: str, parent_page: str) -> Optional[Dict[str, Any]]:
        for s in self.sources.values():
            if self._plain_title(s["title"]).casefold() == title.casefold() and s["database_parent"].get("page_id") == parent_page \
                    and not s["in_trash"]:
                return s
        return None

    # ── shapes ──────────────────────────────────────────────────────────────

    @staticmethod
    def _rich(text: str) -> List[Dict[str, Any]]:
        return [{"type": "text", "text": {"content": text}, "plain_text": text}]

    @staticmethod
    def _plain_title(parts: List[Dict[str, Any]]) -> str:
        return "".join(p.get("plain_text") or p.get("text", {}).get("content", "") for p in parts or [])

    def _plain(self, prop: Dict[str, Any]) -> str:
        return self._plain_title(prop.get(prop.get("type") or "") or [])

    def _schema(self, name: str, kind: str, cfg: Any) -> Dict[str, Any]:
        out: Dict[str, Any] = {"id": self._new("blk")[:8], "name": name, "type": kind}
        cfg = dict(cfg or {})
        if kind in ("select", "multi_select"):
            cfg = {"options": [{"id": self._new("blk")[:8], "name": o["name"], "color": o.get("color", "default")}
                               for o in cfg.get("options", [])]}
        out[kind] = cfg
        return out

    def _prop(self, kind: str, raw: Any) -> Dict[str, Any]:
        """A value as Notion returns it from a page."""
        prop: Dict[str, Any] = {"id": "p", "type": kind}
        if kind in ("title", "rich_text"):
            if isinstance(raw, list):
                prop[kind] = [{**p, "plain_text": p.get("plain_text") or p.get("text", {}).get("content", "")} for p in raw]
            else:
                prop[kind] = self._rich(str(raw or ""))
        elif kind == "select":
            prop[kind] = {"name": raw["name"]} if raw else None
        elif kind == "multi_select":
            prop[kind] = [{"name": o["name"]} for o in raw or []]
        elif kind == "relation":
            prop[kind] = [{"id": r["id"]} for r in raw or []]
        elif kind == "date":
            prop[kind] = dict(raw) if raw else None
        else:
            prop[kind] = raw
        return prop

    # ── the API ─────────────────────────────────────────────────────────────

    def _call(self, method: str, path: str, what: str, json: Optional[dict] = None) -> Dict[str, Any]:
        self.requests += 1
        self.calls.append((method, path, json))
        key = "{} {}".format(method, path.split("?")[0])
        for failure in self._failures:
            if failure["times"] > 0 and failure["route"].search(key):
                if failure["skip"] > 0:
                    failure["skip"] -= 1
                    continue
                failure["times"] -= 1
                if failure["after"]:
                    self._route(method, path, what, json)
                raise NotionError(failure["message"], failure["status"])
        return self._route(method, path, what, json)

    def _route(self, method: str, path: str, what: str, json: Optional[dict]) -> Dict[str, Any]:
        path = path.split("?")[0]
        parts = path.strip("/").split("/")
        body = json or {}
        if parts[0] == "pages":
            if method == "POST":
                return self._create_page(body)
            page = self.pages.get(parts[1])
            if not page:
                raise NotionError("Notion cannot see {}.".format(what), 404)
            if method == "GET":
                return page
            if method == "PATCH":
                if self.strict_trash and page["in_trash"]:
                    raise NotionError("Notion rejected the request: Can't edit block that is archived.", 400)
                return self._patch_page(page, body)
        if parts[0] == "databases":
            if method == "POST":
                return self._create_database(body)
            db = self.databases.get(parts[1])
            if not db:
                raise NotionError("Notion cannot see {}.".format(what), 404)
            if method == "GET":
                return db
            if method == "PATCH":
                if self.strict_trash and db["in_trash"]:
                    raise NotionError("Notion rejected the request: Can't edit block that is archived.", 400)
                if "in_trash" in body:
                    db["in_trash"] = bool(body["in_trash"])
                    for ds in db["data_sources"]:
                        self.sources[ds["id"]]["in_trash"] = bool(body["in_trash"])
                return db
        if parts[0] == "data_sources":
            source = self.sources.get(parts[1])
            if not source:
                raise NotionError("Notion cannot see {}.".format(what), 404)
            if len(parts) == 3 and parts[2] == "query":
                rows = [p for p in self.pages.values() if p["parent"].get("data_source_id") == parts[1] and not p["in_trash"]]
                rows = [p for p in rows if self._matches(p, body.get("filter"))]
                return {"results": rows, "has_more": False}
            if method == "GET":
                return source
            if method == "PATCH":
                for name, cfg in (body.get("properties") or {}).items():
                    kind = next(k for k in cfg)
                    source["properties"][name] = self._schema(name, kind, cfg[kind])
                return source
        if parts[0] == "blocks" and len(parts) == 2 and method == "DELETE":
            for blocks in self.children.values():
                blocks[:] = [b for b in blocks if b.get("id") != parts[1]]
            return {"object": "block", "id": parts[1], "in_trash": True}
        if parts[0] == "blocks" and len(parts) == 3 and parts[2] == "children":
            if method == "GET":
                return {"results": [b for b in self.children.get(parts[1], []) if not self._block_trashed(b)], "has_more": False}
            if method == "PATCH":
                for block in body.get("children") or []:
                    self.children.setdefault(parts[1], []).append(self._block(block))
                return {"results": []}
        if parts[0] == "search":
            needle = (body.get("query") or "").casefold()
            return {"results": [s for s in self.sources.values()
                                if needle in self._plain_title(s["title"]).casefold() and not s["in_trash"]]}
        raise NotionError("The fake Notion has no route for {} {}".format(method, path), 400)

    def _matches(self, page: Dict[str, Any], flt: Optional[Dict[str, Any]]) -> bool:
        """The filters the app sends: a property `equals` a text (title or rich text), and `and` of them."""
        if not flt:
            return True
        if "and" in flt:
            return all(self._matches(page, f) for f in flt["and"])
        name = flt.get("property")
        prop = page["properties"].get(name)
        for kind in ("title", "rich_text"):
            if kind in flt:
                wanted = (flt[kind] or {}).get("equals")
                return prop is not None and self._plain(prop) == wanted
        return True

    def _block_trashed(self, block: Dict[str, Any]) -> bool:
        if block.get("type") == "child_database":
            return bool(self.databases.get(block["id"], {}).get("in_trash"))
        return False

    def _block(self, block: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(block)
        out["id"] = self._new("blk")
        kind = block.get("type")
        body = dict(block.get(kind) or {})
        if "rich_text" in body:
            body["rich_text"] = [{**p, "plain_text": p.get("text", {}).get("content", "")} for p in body["rich_text"]]
        out[kind] = body
        return out

    def _patch_page(self, page: Dict[str, Any], body: Dict[str, Any]) -> Dict[str, Any]:
        if "in_trash" in body:
            page["in_trash"] = bool(body["in_trash"])
        source = self.sources.get(page["parent"].get("data_source_id") or "")
        for name, written in (body.get("properties") or {}).items():
            page["properties"][name] = self._written(source, name, written)
        return page

    def _written(self, source: Optional[Dict[str, Any]], name: str, written: Dict[str, Any]) -> Dict[str, Any]:
        schema = (source or {}).get("properties", {}).get(name)
        if schema is None:
            raise NotionError("Notion rejected the request: {} is not a property that exists.".format(name), 400)
        kind = schema["type"]
        raw = written.get(kind)
        if kind in ("select", "multi_select"):
            known = {o["name"] for o in schema[kind]["options"]}
            for option in ([raw] if kind == "select" and raw else (raw or [])):
                if option["name"] not in known:                    # Notion adds the option when a value is first written
                    schema[kind]["options"].append({"id": self._new("blk")[:8], "name": option["name"], "color": "default"})
        return self._prop(kind, raw)

    def _create_page(self, body: Dict[str, Any]) -> Dict[str, Any]:
        parent = body.get("parent") or {}
        source = self.sources.get(parent.get("data_source_id") or "")
        if source is None:
            raise NotionError("Notion cannot see the database {}.".format(parent), 404)
        page_id = self._new("page")
        props = {name: self._written(source, name, written) for name, written in (body.get("properties") or {}).items()}
        self.pages[page_id] = {"object": "page", "id": page_id, "url": "https://notion.so/" + page_id.replace("-", ""),
                               "last_edited_time": "2026-11-11T12:00:00.000Z", "in_trash": False,
                               "parent": {"type": "data_source_id", "data_source_id": parent["data_source_id"]}, "properties": props}
        self.children[page_id] = [self._block(b) for b in body.get("children") or []]
        return self.pages[page_id]

    def _create_database(self, body: Dict[str, Any]) -> Dict[str, Any]:
        parent = body.get("parent") or {}
        page_id = parent.get("page_id")
        if page_id not in self.pages:
            raise NotionError("Notion cannot see the page {}.".format(page_id), 404)
        title = self._plain_title(body.get("title") or [])
        source_id = self._new("ds")
        props: Dict[str, Any] = {}
        for name, cfg in ((body.get("initial_data_source") or {}).get("properties") or {}).items():
            kind = next(k for k in cfg)
            if kind in ("select", "multi_select") and len((cfg[kind] or {}).get("options") or []) > 100:
                raise NotionError("Notion rejected the request: body.initial_data_source.properties.{}.{}.options.length "
                                  "should be <= 100.".format(name, kind), 400)
            props[name] = {"type": kind, kind: cfg[kind]}
        database_id = self.add_source(source_id, title, props, parent={"type": "page_id", "page_id": page_id})
        # A relation with a dual makes its other side, as Notion does.
        for name, cfg in props.items():
            if cfg["type"] == "relation" and "dual_property" in cfg["relation"]:
                target = self.sources[cfg["relation"]["data_source_id"]]
                back = cfg["relation"]["dual_property"]["synced_property_name"]
                target["properties"][back] = self._schema(back, "relation", {"data_source_id": source_id, "dual_property": {
                    "synced_property_name": name}})
                self.sources[source_id]["properties"][name]["relation"]["dual_property"]["synced_property_name"] = back
        self.children.setdefault(page_id, []).append({"object": "block", "id": database_id, "type": "child_database",
                                                      "child_database": {"title": title}})
        return self.databases[database_id]
