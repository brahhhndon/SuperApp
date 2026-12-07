"""The core run refuses real network calls, sync and async (conftest.py at the repo root, Nov 20)."""

import asyncio

import httpx
import pytest

# By message, not by class: importing conftest would put it in sys.modules, where test_merged's
# Dockerfile check reads it as app code the image forgot to copy.
REFUSED = "a test tried to reach the network"


def test_a_sync_call_out_is_refused():
    with pytest.raises(RuntimeError, match=REFUSED + ".*resy.com"):
        httpx.get("https://api.resy.com/4/find")


def test_an_async_call_out_is_refused():
    # core/fetch.py's client: the guards before Nov 20 blocked only the sync transport.
    async def go():
        async with httpx.AsyncClient() as client:
            await client.get("https://www.opentable.com/")

    with pytest.raises(RuntimeError, match=REFUSED + ".*opentable.com"):
        asyncio.run(go())


def test_an_in_process_transport_is_left_alone():
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(204)))
    assert client.get("https://api.resy.com/4/find").status_code == 204
