"""The sync API over HTTP (phase 2.3), and the event stream on its own."""

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import importlib.util
import pathlib

from core import mirror, outbox
from core.notion import normalize_id
from server import sync_api

# The fake Notion and clock tests/test_outbox.py defines, loaded by path: from
# server/ the name `tests` is this package, not the repo's tests/.
_spec = importlib.util.spec_from_file_location(
    "outbox_fixtures", pathlib.Path(__file__).resolve().parents[2] / "tests" / "test_outbox.py")
_fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixtures)
DINING, PAGE, FakeNotion, Clock = _fixtures.DINING, _fixtures.PAGE, _fixtures.FakeNotion, _fixtures.Clock


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
    clock = Clock()
    monkeypatch.setattr(mirror, "now", clock)
    notion = FakeNotion()
    notion.add(PAGE, DINING, name="Contramar", notes="Tuna tostadas", status="Want to go")
    mirror.sweep(notion, DINING, "dining / Restaurants")
    app = FastAPI()
    app.include_router(sync_api.router)
    return TestClient(app), notion, clock


def test_sync_from_zero_then_from_next(api):
    client, notion, clock = api
    first = client.get("/api/sync").json()
    assert [r["props"]["Name"] for r in first["rows"]] == ["Contramar"]
    assert client.get("/api/sync", params={"since": first["next"]}).json()["rows"] == []
    # The server's clock, for useNow() (2.4): in the body to the millisecond;
    # uvicorn adds a Date header in production, which TestClient does not.
    assert client.get("/api/sync").json()["now"] == "2026-10-22T20:00:00.000Z"


def test_a_mutation_and_its_undo_over_http(api):
    client, notion, clock = api
    made = client.post("/api/mutations", json={"idem_key": "k1", "page_id": PAGE,
                                                "patch": {"Notes": "Go early"}, "base_seq": 1}).json()
    assert client.get("/api/sync", params={"since": 1}).json()["rows"][0]["props"]["Notes"] == "Go early"
    assert client.post("/api/undo/" + made["entry"]["id"]).json()["undone"] == "cancelled"
    assert client.post("/api/undo/nope").status_code == 404


@pytest.mark.parametrize("body,status", [
    ({"page_id": PAGE, "patch": {"Notes": "x"}}, 422),                          # no idem_key
    ({"idem_key": "k", "page_id": normalize_id("f" * 32), "patch": {"Notes": "x"}}, 404),
    ({"idem_key": "k", "page_id": PAGE, "patch": {"Nope": "x"}}, 422),
])
def test_bad_mutations_are_refused_with_a_reason(api, body, status):
    client, _notion, _clock = api
    response = client.post("/api/mutations", json=body)
    assert response.status_code == status and response.json()["detail"]


def test_conflicts_listed_and_resolved_over_http(api):
    client, notion, clock = api
    client.post("/api/mutations", json={"idem_key": "k1", "page_id": PAGE, "patch": {"Status": "Been"}})
    notion.edit_in_notion(PAGE, "status", "Booked")
    clock.wait(outbox.UNDO_SECONDS)
    outbox.push_due(notion)
    waiting = client.get("/api/conflicts").json()["conflicts"]
    assert len(waiting) == 1
    assert client.post("/api/conflicts/" + waiting[0]["id"], json={"keep": "maybe"}).status_code == 422
    assert client.post("/api/conflicts/" + waiting[0]["id"], json={"keep": "theirs"}).json()["kept"] == "theirs"
    assert client.get("/api/conflicts").json() == {"conflicts": []}


def test_the_mirror_status_names_each_source(api):
    client, _notion, _clock = api
    assert [s["label"] for s in client.get("/api/mirror").json()["sources"]] == ["dining / Restaurants"]


class TestEvents:
    def collect(self, ticks, on_tick=None, heartbeat=3, poll=0):
        """Run the stream for `ticks` polls with no real waiting."""
        out = []

        async def run():
            calls = {"n": 0}

            async def disconnected():
                calls["n"] += 1
                if on_tick:
                    on_tick(calls["n"])
                return calls["n"] > ticks

            async for message in sync_api.events(disconnected, poll=poll, heartbeat=heartbeat):
                out.append(message)

        asyncio.run(run())
        return out

    def test_says_hello_with_the_newest_change(self, api):
        assert self.collect(0) == ['event: hello\ndata: {"seq": 1}\n\n']

    def test_a_change_is_announced_once(self, api):
        def tick(n):
            if n == 2:
                outbox.mutate("k1", PAGE, {"Notes": "Go early"})
        out = self.collect(4, tick, heartbeat=100)
        assert [m for m in out if m.startswith("event: change")] == ['event: change\ndata: {"seq": 2}\n\n']

    def test_a_quiet_stream_still_sends_heartbeats(self, api):
        out = self.collect(6, heartbeat=0.002, poll=0.001)
        assert out.count(": heartbeat\n\n") >= 2 and not any(m.startswith("event: change") for m in out)

    def test_handoff_emits_for_owner_and_never_for_partner(self, api):
        client, _notion, _clock = api
        owner_out = []
        partner_out = []

        async def run(partner_flag, bucket):
            calls = {"n": 0}

            async def disconnected():
                calls["n"] += 1
                if calls["n"] == 2:
                    res = client.post("/api/handoff", json={
                        "client_id": "iphone-1",
                        "path": "/dining#board",
                        "title": "Board",
                        "device": "iPhone",
                    })
                    assert res.status_code == 200
                return calls["n"] > 3

            async for msg in sync_api.events(disconnected, poll=0, heartbeat=100, partner=partner_flag):
                bucket.append(msg)

        asyncio.run(run(False, owner_out))
        asyncio.run(run(True, partner_out))
        assert any(
            m.startswith("event: handoff")
            and "/dining#board" in m
            and '"device": "iPhone"' in m
            and "target_device" not in m
            for m in owner_out
        )
        assert not any(m.startswith("event: handoff") for m in partner_out)

    @pytest.mark.parametrize("bad_path", [
        "//evil.example",
        "/\\evil.example",
        "/today\r\nLocation: evil",
        "/today\x00",
        "https://evil.example/today",
        "",
        "/" + ("a" * 600),
    ])
    def test_handoff_rejects_unsafe_paths(self, api, bad_path):
        client, _notion, _clock = api
        assert client.post("/api/handoff", json={"path": bad_path}).status_code == 400
