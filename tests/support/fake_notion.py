"""A Notion for the two-way sync's tests, as strict as the real one where it has
mattered: a schema per database, every column on every row, rows oldest first,
archived rows only when asked for, a refused property the database lacks, times
kept to the minute, and a trash that pages come back out of.

Loaded by path (`tests` also names other packages), as no_network.py is.
"""

from __future__ import annotations

from core import notion_hub

EMPTY = {"title": [], "rich_text": [], "select": None, "number": None, "checkbox": False, "url": None,
         "date": None, "relation": []}


def rich(value):
    return [{"type": "text", "plain_text": value, "text": {"content": value}}]


class FakeNotion:
    def __init__(self, schemas):
        self.schemas = schemas                  # data source id → {property: type}
        self.pages = {s: {} for s in schemas}
        self.created, self.updated, self.replaced, self.trashed, self.untrashed = [], [], [], [], []
        self.bin = {}                           # Notion's trash: page id → (source, properties)
        self.archived = set()
        self.n = 0

    def _source_of(self, page_id):
        return next(s for s, pages in self.pages.items() if page_id in pages)

    def query(self, source, filter=None, archived=False):
        schema = self.schemas[source]
        for pid, props in list(self.pages[source].items()):
            if pid in self.archived and not archived:
                continue
            full = {name: props.get(name) or {"type": kind, kind: EMPTY[kind]} for name, kind in schema.items()}
            yield {"object": "page", "id": pid, "url": "https://notion.test/" + pid, "last_edited_time": "t",
                   "is_archived": pid in self.archived, "properties": full}

    def create_page(self, source, properties, children=None):
        self.n += 1
        pid = "page-{}".format(self.n)
        self.pages[source][pid] = self._stored(source, properties)
        self.created.append((source, pid, properties, children))
        return {"id": pid}

    def update_page(self, page_id, properties=None, in_trash=None):
        if in_trash is False and page_id in self.bin:
            source, stored = self.bin.pop(page_id)
            self.pages[source][page_id] = stored
            self.untrashed.append(page_id)
        source = self._source_of(page_id)
        if in_trash:
            self.trashed.append(page_id)
            self.bin[page_id] = (source, self.pages[source].pop(page_id))
        if properties:
            self.pages[source][page_id].update(self._stored(source, properties))
            self.updated.append((page_id, properties))
        return {"id": page_id}

    def replace_children(self, page_id, children):
        self.replaced.append((page_id, children))
        return 0

    def _stored(self, source, properties):
        missing = set(properties) - set(self.schemas[source])
        assert not missing, "Notion would refuse a property the database does not have: {}".format(missing)
        out = {}
        for name, prop in properties.items():
            (kind, value), = prop.items()
            if kind in ("title", "rich_text"):
                value = [{"plain_text": p["text"]["content"]} for p in value]
            if kind == "date" and value and "T" in value["start"]:
                # Notion keeps a time to the minute: 19:56:01 reads back as 19:56:00.000+00:00.
                value = dict(value, start=value["start"][:16] + ":00.000+00:00")
            out[name] = {"type": kind, kind: value}
        return out

    # A person working in Notion.
    def add(self, database, **props):
        self.n += 1
        pid = "page-{}".format(self.n)
        self.pages["ds-" + database][pid] = {}
        self.edit(pid, **props)
        return pid

    def edit(self, page_id, **props):
        source = self._source_of(page_id)
        for key, value in props.items():
            name = key.replace("_", " ")
            kind = self.schemas[source][name]
            if kind in ("title", "rich_text"):
                value = rich(value) if value else []
            elif kind == "select":
                value = {"name": value} if value else None
            elif kind == "date":
                value = {"start": value} if value else None
            elif kind == "relation":
                value = [{"id": v} for v in value]
            self.pages[source][page_id][name] = {"type": kind, kind: value}

    def duplicate(self, page_id):
        """Notion's Duplicate: every property copied, the App id with them."""
        self.n += 1
        source = self._source_of(page_id)
        self.pages[source]["page-{}".format(self.n)] = dict(self.pages[source][page_id])
        return "page-{}".format(self.n)

    def props(self, page_id):
        source = self._source_of(page_id)
        return notion_hub.flatten({"properties": self.pages[source][page_id]})["props"]

    def page_of(self, database, app_id):
        return next(pid for pid in self.pages["ds-" + database] if self.props(pid).get("App id") == app_id)
