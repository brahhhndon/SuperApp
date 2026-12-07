"""The core run's conftest (`pytest tests core server apps/career apps/trip apps/money`, root pytest.ini).

No test in it may reach the network, sync or async (Nov 20): the guard is tests/support/no_network.py,
shared with the Date Night and NYC Today suites since the second review.
"""

from __future__ import annotations


# The network guard (tests/support/no_network.py), loaded by path: `tests` also names other packages.
def _network_guard():
    import importlib.util
    import pathlib
    import sys

    name = "superapp_no_network"
    if name not in sys.modules:
        path = pathlib.Path(__file__).resolve().parents[0] / "tests" / "support" / "no_network.py"
        spec = importlib.util.spec_from_file_location(name, path)
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


no_real_network = _network_guard().no_real_network


def pytest_configure(config):
    config.addinivalue_line("markers", _network_guard().MARKER)
    # Skipped only under tests/support/future_clock.py, which says why.
    config.addinivalue_line("markers", "sqlite_clock: compares a stamp SQLite's own clock wrote with Python's")
