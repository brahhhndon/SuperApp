"""This suite refuses real network calls, sync and async (tests/support/no_network.py; second review, Nov 20).

Before it, an `httpx.AsyncClient` GET from this suite made a real connection attempt. The address is
TEST-NET-1 (192.0.2.1), which routes nowhere, with a one-second timeout, so a missing guard fails fast
and asks no real service anything.
"""

import asyncio

import httpx
import pytest

# The shared guard's own message, which names its file: a local copy with another message doesn't pass.
REFUSED = r"a test tried to reach the network: GET http://192\.0\.2\.1/.*tests/support/no_network\.py"


def test_a_sync_call_out_is_refused():
    with pytest.raises(RuntimeError, match=REFUSED):
        httpx.get("http://192.0.2.1/", timeout=1)


def test_an_async_call_out_is_refused():
    async def go():
        async with httpx.AsyncClient(timeout=1) as client:
            await client.get("http://192.0.2.1/")

    with pytest.raises(RuntimeError, match=REFUSED):
        asyncio.run(go())


def test_an_in_process_transport_is_left_alone():
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(204)))
    assert client.get("http://192.0.2.1/").status_code == 204
