"""The tracker's first screen in one answer (app/routers/first_screen.py).

Each part must be exactly what its own endpoint says: the screen reloads the
parts one at a time after a change, and the two disagreeing would show one
thing on arrival and another a moment later.
"""

import pytest


@pytest.fixture
def night(client):
    made = client.post("/api/planned-nights", json={
        "date": "2031-06-14", "custom_name": "First screen test", "status": "planned",
    }).json()
    yield made
    client.delete("/api/planned-nights/{}".format(made["id"]))


def test_each_part_is_what_its_own_endpoint_says(client, night):
    first = client.get("/api/first-screen")
    assert first.status_code == 200
    body = first.json()
    parts = {
        "months": "/api/calendar/months",
        "plans": "/api/planned-nights",
        "status": "/api/calendar/sync/status",
        "alarms": "/api/alarms",
        "drop_checks": "/api/drop-checks/pending",
    }
    assert set(body) == set(parts) | {"drop_proposals"}       # that one has no endpoint of its own
    for key, path in parts.items():
        assert body[key] == client.get(path).json(), key
    assert any(p["custom_name"] == "First screen test" for p in body["plans"])


def test_it_only_reads(client):
    # A GET under /planned-nights sends nothing to Notion; this is not under
    # that router at all, and must not write anything either.
    before = client.get("/api/planned-nights").json()
    client.get("/api/first-screen")
    assert client.get("/api/planned-nights").json() == before
