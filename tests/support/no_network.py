"""No test may reach the network: the one guard, for every Python suite but kitchen's (Nov 20).

A new test that forgot to replace one Resy call would ask Resy from every developer run and CI run, and
pass or fail with Resy's answer. The copies before Nov 20 blocked only the sync transport, while
core/fetch.py uses `httpx.AsyncClient`. Since the second review (Nov 20) this is one module, used by:

- the core run (`pytest tests core server apps/career apps/trip apps/money`), through the repo-root
  conftest.py. Money's conftest had a fixture of the same name that shadowed this one for every Money
  test and blocked only the sync transport; it is gone.
- Date Night and NYC Today, which run under their own pytest.ini, so the root conftest never loads for
  them: apps/dining/tests/conftest.py and apps/city/tests/conftest.py. NYC Today is the heaviest user of
  core/fetch's AsyncClient.

Each conftest loads this file by its path, under one module name, and binds `no_real_network`: an
import by name can't work, because server/tests and apps/city/tests are packages called `tests` too.

Kitchen keeps its own copy (apps/kitchen/pytests/conftest.py), which blocks both transports.

The block is at the transports that open real sockets. `MockTransport` and `ASGITransport` (what
TestClient uses) are untouched, and so is this machine: tests/test_notify.py checks the bytes a real
HTTP server on 127.0.0.1 receives. A test opts out with `@pytest.mark.allow_network` and says why.
"""

from __future__ import annotations

import pytest

_LOOPBACK = {"127.0.0.1", "localhost", "::1", "[::1]"}
MARKER = "allow_network: let this test make real outbound requests"


class NetworkAccessDenied(RuntimeError):
    pass


def _refuse(request):
    raise NetworkAccessDenied(
        "a test tried to reach the network: {} {}. Patch the call, or mark the test "
        "@pytest.mark.allow_network and say why (tests/support/no_network.py).".format(request.method, request.url)
    )


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch, request):
    """Opted out of by `@pytest.mark.allow_network`. Nothing uses it, and anything that starts to
    should have to say so out loud."""
    if request.node.get_closest_marker("allow_network"):
        return
    import httpx

    sync_send = httpx.HTTPTransport.handle_request
    async_send = httpx.AsyncHTTPTransport.handle_async_request

    def handle_request(self, req):
        if req.url.host not in _LOOPBACK:
            _refuse(req)
        return sync_send(self, req)

    async def handle_async_request(self, req):
        if req.url.host not in _LOOPBACK:
            _refuse(req)
        return await async_send(self, req)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle_async_request)

