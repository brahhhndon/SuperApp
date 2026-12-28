"""The event stream, and a page sent to another device (server/events_api.py)."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server import events_api


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(events_api.router)
    return TestClient(app)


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

            async for message in events_api.events(disconnected, poll=poll, heartbeat=heartbeat):
                out.append(message)

        asyncio.run(run())
        return out

    def test_says_hello_with_the_servers_time_to_the_millisecond(self):
        [hello] = self.collect(0)
        event, data = hello.strip().split("\n")
        now = json.loads(data[len("data: "):])["now"]
        assert event == "event: hello" and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", now)
        assert abs(datetime.now(timezone.utc) - datetime.fromisoformat(now.replace("Z", "+00:00"))) < timedelta(seconds=30)

    def test_a_quiet_stream_still_sends_heartbeats(self):
        out = self.collect(6, heartbeat=0.002, poll=0.001)
        assert out.count(": heartbeat\n\n") >= 2

    def test_handoff_emits_for_owner_and_never_for_partner(self, api):
        client = api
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

            async for msg in events_api.events(disconnected, poll=0, heartbeat=100, partner=partner_flag):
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
        client = api
        assert client.post("/api/handoff", json={"path": bad_path}).status_code == 400
