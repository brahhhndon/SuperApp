"""The queue's memory.

A checklist that keeps asking you to re-check what you looked at yesterday is
a checklist you stop working. The scans table is the memory; this is it being
read back.
"""

from datetime import timedelta

import pytest

from app.services.booking_window import today_local


@pytest.fixture()
def scanned_night(client):
    """A night the queue currently asks about, then a check logged for it.

    Found by asking the queue rather than picking a date: a candidate has to
    have an open booking window and no prior scan, and which nights qualify
    moves with today's date and the seeded August findings.
    """
    borgo = client.get("/api/restaurants", params={"q": "Borgo"}).json()[0]

    night = None
    for offset in range(1, 22):
        candidate = (today_local() + timedelta(days=offset)).isoformat()
        body = client.post("/api/scans/queue", json={"dates": [candidate]}).json()
        names = [c["name"] for entry in body["entries"] for c in entry["candidates"]]
        if "Borgo" in names:
            night = candidate
            break
    assert night, "no night in the next three weeks where Borgo is checkable"

    scan = client.post(
        "/api/scans",
        json={
            "date": night,
            "restaurant_id": borgo["id"],
            "result": "gone",
            "detail": "Nothing between 6 and 8; 9:15 only",
        },
    ).json()
    yield {"night": night, "restaurant": borgo, "scan": scan}
    client.delete("/api/scans/{}".format(scan["id"]))


def test_a_night_already_checked_is_not_asked_for_again(client, scanned_night):
    body = client.post("/api/scans/queue", json={"dates": [scanned_night["night"]]}).json()

    names = [c["name"] for entry in body["entries"] for c in entry["candidates"]]
    assert "Borgo" not in names

    remembered = [r for entry in body["entries"] for r in entry["remembered"]]
    assert [r["name"] for r in remembered] == ["Borgo"]
    assert remembered[0]["result"] == "gone"
    assert remembered[0]["checked_days_ago"] == 0
    assert body["remembered_count"] == 1


def test_what_is_already_known_travels_with_the_checklist(client, scanned_night):
    """A session working the list should see the established result rather
    than re-deriving it."""
    body = client.post("/api/scans/queue", json={"dates": [scanned_night["night"]]}).json()
    assert "already know: Borgo" in body["checklist"]
    assert "gone" in body["checklist"]
    # And how to send results back.
    assert "/api/scans" in body["checklist"]
    assert "restaurant_id" in body["checklist"]


def test_memory_expires_so_stale_results_get_rechecked(client, scanned_night):
    """Availability moves. A check from last week is a hint, not an answer."""
    body = client.post(
        "/api/scans/queue", json={"dates": [scanned_night["night"]], "memory_days": 0}
    ).json()

    names = [c["name"] for entry in body["entries"] for c in entry["candidates"]]
    assert "Borgo" in names

    borgo = next(
        c for entry in body["entries"] for c in entry["candidates"] if c["name"] == "Borgo"
    )
    assert "stale" in borgo["reason"]


def test_recheck_overrides_memory_entirely(client, scanned_night):
    body = client.post(
        "/api/scans/queue", json={"dates": [scanned_night["night"]], "recheck": True}
    ).json()
    names = [c["name"] for entry in body["entries"] for c in entry["candidates"]]
    assert "Borgo" in names
    assert body["remembered_count"] == 0


def test_a_fully_remembered_night_says_so_rather_than_looking_empty(client, scanned_night):
    body = client.post(
        "/api/scans/queue",
        json={"dates": [scanned_night["night"]], "restaurant_ids": [scanned_night["restaurant"]["id"]]},
    ).json()

    assert body["total_checks"] == 0
    assert "already checked" in body["checklist"]


def test_timestamps_are_written_in_the_apps_timezone(client):
    """Regression: checked_at used SQLite's func.now(), which is UTC, while
    every comparison in the app is New York local. After 8 PM local that made
    a check logged seconds ago look like it happened tomorrow — "checked -1
    days ago" — and shifted the prime-speed recency window by a day.
    """
    from app.services.booking_window import now_local

    fausto = client.get("/api/restaurants", params={"q": "Fausto"}).json()[0]
    night = (today_local() + timedelta(days=300)).isoformat()
    scan = client.post(
        "/api/scans",
        json={"date": night, "restaurant_id": fausto["id"], "result": "open"},
    ).json()

    try:
        from datetime import datetime

        checked_at = datetime.fromisoformat(scan["checked_at"])
        drift = abs((now_local() - checked_at).total_seconds())
        assert drift < 120, "checked_at is {} seconds off local time".format(drift)
        assert checked_at.date() == now_local().date()
    finally:
        client.delete("/api/scans/{}".format(scan["id"]))


def test_summary_reports_what_has_been_investigated(client):
    body = client.get("/api/scans/summary").json()
    by_name = {entry["restaurant_name"]: entry for entry in body}

    # The seeded findings: three nights for Chez Ma Tante, two for Le Chêne.
    assert by_name["Chez Ma Tante"]["scan_count"] == 3
    assert by_name["Chez Ma Tante"]["nights_checked"] == 3
    assert by_name["Chez Ma Tante"]["results"] == {"open": 3}
    assert "Checked 3 times" in by_name["Chez Ma Tante"]["summary_line"]

    chene = by_name["Le Chêne"]
    assert chene["scan_count"] == 2
    assert chene["results"] == {"gone": 1, "partial": 1}
    assert chene["last_result"]

    # Never scanned, so absent rather than reported as zero.
    assert "Carbone" not in by_name
