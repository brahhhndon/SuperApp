"""Saved events copied into Notion, through a fake client."""

from __future__ import annotations

import time

import pytest

import city as app
import notion_snapshot
from core import notion_hub


class FakeClient:
    def __init__(self):
        self.pages = {}
        self.created = []
        self.trashed = []

    def query(self, source, filter=None, archived=False):
        for pid, props in self.pages.items():
            yield {"object": "page", "id": pid, "url": "u", "last_edited_time": "t", "properties": props}

    def create_page(self, source, properties, children=None):
        pid = "page-{}".format(len(self.pages) + 1)
        stored = {}
        for name, prop in properties.items():
            (kind, value), = prop.items()
            if kind in ("title", "rich_text"):
                value = [{"plain_text": p["text"]["content"]} for p in value]
            stored[name] = {"type": kind, kind: value}
        self.pages[pid] = stored
        self.created.append(properties)
        return {"id": pid}

    def update_page(self, page_id, properties=None, in_trash=None):
        if in_trash:
            self.trashed.append(page_id)
            self.pages.pop(page_id, None)
        return {"id": page_id}


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "SAVED_DB", str(tmp_path / "saved.db"))
    monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)
    conn = app._saved_conn()
    conn.execute(
        "INSERT INTO saved_events (user_key, event_key, event_date, title, venue, address, url, source, "
        "category, price, time, payload, saved_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("u1", "k1", "2026-11-05", "Sammy Virji", "Elsewhere", "599 Johnson Ave", "https://example.test/e",
         "Dice.fm", "Music", "$20", "8:00 PM", "{}", 1792281600.0))
    # The same event starred from a second browser: one row in Notion.
    conn.execute(
        "INSERT INTO saved_events (user_key, event_key, event_date, title, venue, saved_at) VALUES (?,?,?,?,?,?)",
        ("u2", "k1", "2026-11-05", "Sammy Virji", "Elsewhere", time.time()))
    conn.commit()
    conn.close()
    return tmp_path


def test_a_saved_event_becomes_a_row_once(saved):
    fake = FakeClient()
    result = notion_snapshot.snapshot(notion_hub.Hub(fake))
    assert result["created"] == 1
    props = fake.created[0]
    assert props["Title"]["title"][0]["text"]["content"] == "Sammy Virji"
    assert props["Date"]["date"]["start"] == "2026-11-05"
    assert props["Venue"]["rich_text"][0]["text"]["content"] == "Elsewhere"
    assert props["Link"]["url"] == "https://example.test/e"
    assert props["Saved"]["date"]["start"] == "2026-10-18T00:00:00Z"
    assert props["Event key"]["rich_text"][0]["text"]["content"] == "k1"


def test_again_costs_nothing_and_an_unsaved_event_leaves(saved):
    fake = FakeClient()
    hub = notion_hub.Hub(fake)
    notion_snapshot.snapshot(hub)
    again = notion_snapshot.snapshot(hub)
    assert (again["created"], again["unchanged"], again["removed"]) == (0, 1, 0)
    conn = app._saved_conn()
    conn.execute("DELETE FROM saved_events")
    conn.commit()
    conn.close()
    gone = notion_snapshot.snapshot(hub)
    assert gone["removed"] == 1 and fake.trashed == ["page-1"]
    assert notion_snapshot.describe(gone) == "Saved events → Notion: 0 added, 1 removed, 0 unchanged"


def test_without_a_token_the_job_says_so(monkeypatch):
    monkeypatch.delenv("NOTION_TOKEN", raising=False)
    assert "NOTION_TOKEN" in notion_snapshot.run_snapshot_job()


def test_her_saved_events_stay_out_of_his_notion(saved, monkeypatch):
    monkeypatch.setenv("CF_ACCESS_PARTNER_EMAILS", "her@example.test")
    hers = app.access_gate.user_key_for_email("her@example.test")
    conn = app._saved_conn()
    conn.execute("INSERT INTO saved_events (user_key, event_key, event_date, title, saved_at) VALUES (?,?,?,?,?)",
                 (hers, "k2", "2026-11-06", "Her Surprise", 2.0))
    conn.commit()
    conn.close()
    assert [r["title"] for r in notion_snapshot.rows()] == ["Sammy Virji"]
