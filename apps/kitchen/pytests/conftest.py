"""No test may reach the network.

This exists because one did. While the AI route tests were being written, a
`from core.llm import call_model` bound the function into another module's
namespace, so patching `core.llm.call_model` missed it — and the suite quietly
made a real request to api.anthropic.com with a fake key. It failed with a 401
rather than spending anything, which is luck, not design.

The block is at `httpx.HTTPTransport`, the transport that opens real sockets.
`ASGITransport` is deliberately untouched: that is what `TestClient` uses to
call the app in-process, and blocking it would break every test rather than
catching the one that misbehaves.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

# The shared fake Notion (tests/support/fake_notion.py), by path: `tests` also names other packages.
if "superapp_fake_notion" not in sys.modules:
    _spec = importlib.util.spec_from_file_location(
        "superapp_fake_notion",
        pathlib.Path(__file__).resolve().parents[3] / "tests" / "support" / "fake_notion.py")
    sys.modules["superapp_fake_notion"] = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(sys.modules["superapp_fake_notion"])


class NetworkAccessDenied(RuntimeError):
    pass


def _denied(self, request, *args, **kwargs):
    raise NetworkAccessDenied(
        "A test tried to reach {}. Provider calls must be patched — see "
        "pytests/conftest.py.".format(request.url)
    )


@pytest.fixture(autouse=True)
def _no_network(monkeypatch, request):
    """Opted out of by `@pytest.mark.allow_network`. Nothing uses it today, and
    anything that starts to should have to say so out loud."""
    if request.node.get_closest_marker("allow_network"):
        return

    import httpx

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _denied, raising=False)
    monkeypatch.setattr(
        httpx.AsyncHTTPTransport, "handle_async_request", _denied, raising=False
    )


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "allow_network: let this test make real outbound requests"
    )
    # Skipped only under tests/support/future_clock.py, which says why.
    config.addinivalue_line(
        "markers", "sqlite_clock: compares a stamp SQLite's own clock wrote with Python's"
    )
