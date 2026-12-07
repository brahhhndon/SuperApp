"""NYC Today's tests: no real network (tests/support/no_network.py, second review Nov 20).

This suite runs under its own pytest.ini, so the repo-root conftest never loads for it, and it is the
heaviest user of core/fetch's `httpx.AsyncClient` (`_CityFetcher`, `gather_map`).
"""

from __future__ import annotations


# The network guard (tests/support/no_network.py), loaded by path: `tests` also names other packages.
def _network_guard():
    import importlib.util
    import pathlib
    import sys

    name = "superapp_no_network"
    if name not in sys.modules:
        path = pathlib.Path(__file__).resolve().parents[3] / "tests" / "support" / "no_network.py"
        spec = importlib.util.spec_from_file_location(name, path)
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


no_real_network = _network_guard().no_real_network


def pytest_configure(config):
    config.addinivalue_line("markers", _network_guard().MARKER)
