"""The admin tools: export, import, and the window preview.

Import is the one that can do real damage — it can rewrite the whole list — so
most of this is about it refusing to do that quietly.
"""


def test_export_round_trips_through_import_as_unchanged(client):
    exported = client.get("/api/restaurants/export").json()
    assert exported["count"] == 24
    assert len(exported["restaurants"]) == 24

    first = exported["restaurants"][0]
    assert "name" in first and "drop_type" in first
    # Ids belong to this database, not to the restaurant.
    assert "id" not in first

    report = client.post(
        "/api/restaurants/import", json={"restaurants": exported["restaurants"]}
    ).json()
    assert report["ok"] is True
    assert report["dry_run"] is True
    assert (report["created"], report["updated"], report["unchanged"]) == (0, 0, 24)


def test_import_previews_before_it_writes(client):
    exported = client.get("/api/restaurants/export").json()["restaurants"]
    edited = [dict(row) for row in exported]
    target = next(row for row in edited if row["name"] == "Borgo")
    target["tip"] = "Changed in the import payload"

    preview = client.post("/api/restaurants/import", json={"restaurants": edited}).json()
    assert preview["updated"] == 1
    assert preview["message"].startswith("Would apply")
    change = next(c for c in preview["changes"] if c["name"] == "Borgo")
    assert change["fields"] == ["tip"]

    # Nothing was written.
    live = client.get("/api/restaurants", params={"q": "Borgo"}).json()[0]
    assert live["tip"] != "Changed in the import payload"

    applied = client.post(
        "/api/restaurants/import", json={"restaurants": edited, "dry_run": False}
    ).json()
    assert applied["updated"] == 1
    assert applied["message"].startswith("Applied")
    assert (
        client.get("/api/restaurants", params={"q": "Borgo"}).json()[0]["tip"]
        == "Changed in the import payload"
    )

    # Put it back.
    client.post("/api/restaurants/import", json={"restaurants": exported, "dry_run": False})


def test_import_matches_on_name_so_a_reimport_does_not_duplicate(client):
    exported = client.get("/api/restaurants/export").json()["restaurants"]
    renamed = [dict(row) for row in exported]
    renamed[0] = dict(renamed[0])
    renamed[0]["name"] = renamed[0]["name"].upper()  # case shouldn't matter

    report = client.post("/api/restaurants/import", json={"restaurants": renamed}).json()
    assert report["created"] == 0


def test_import_rejects_bad_rows_without_taking_the_good_ones_down(client):
    payload = [
        {"name": "Nowhere Bistro", "drop_type": "rolling"},  # missing days_out
        {"name": "", "drop_type": "none"},  # no name
        {"name": "Somewhere Good", "drop_type": "rolling", "days_out": 14, "drop_hour": 9},
    ]
    report = client.post("/api/restaurants/import", json={"restaurants": payload}).json()

    assert report["ok"] is False
    assert report["errors"] == 2
    assert report["created"] == 1

    by_name = {c["name"]: c for c in report["changes"]}
    assert by_name["Nowhere Bistro"]["action"] == "error"
    assert "days_out" in by_name["Nowhere Bistro"]["detail"]
    assert by_name["Somewhere Good"]["action"] == "create"


def test_import_only_deletes_when_asked(client):
    report = client.post(
        "/api/restaurants/import",
        json={"restaurants": [{"name": "Fausto", "drop_type": "rolling", "days_out": 14}]},
    ).json()
    assert report["deleted"] == 0

    report = client.post(
        "/api/restaurants/import",
        json={
            "restaurants": [{"name": "Fausto", "drop_type": "rolling", "days_out": 14}],
            "delete_missing": True,
        },
    ).json()
    assert report["deleted"] == 23
    assert [c["action"] for c in report["changes"] if c["name"] == "Carbone"] == ["delete"]
    # Still a dry run, so all 24 are where they were.
    assert len(client.get("/api/restaurants").json()) == 24


# ── Window preview ───────────────────────────────────────────────────────────


def test_preview_explains_a_rolling_window(client):
    body = client.post(
        "/api/restaurants/window-preview",
        json={"drop_type": "rolling", "days_out": 14, "drop_hour": 9, "speed_tier": 0},
    ).json()

    assert body["ok"] is True
    assert body["message"].startswith("For a ")
    assert "books open" in body["message"]
    assert len(body["entries"]) == 3

    entry = body["entries"][0]
    assert entry["drop_label"] == "9:00am"
    # The whole point: you can see the 14 days.
    assert (
        __import__("datetime").date.fromisoformat(entry["target_date"])
        - __import__("datetime").datetime.fromisoformat(entry["opens"]).date()
    ).days == 14


def test_preview_catches_the_san_sabino_mistake(client):
    """A 30-day window on a six-day restaurant looks fine in a form and sets
    the alarm three weeks early. The preview makes the difference visible."""
    six = client.post(
        "/api/restaurants/window-preview",
        json={"drop_type": "rolling", "days_out": 6, "drop_hour": 9},
    ).json()
    thirty = client.post(
        "/api/restaurants/window-preview",
        json={"drop_type": "rolling", "days_out": 30, "drop_hour": 9},
    ).json()

    # Both drop tomorrow morning — rolling windows turn over daily. What
    # differs is the night each one buys you, three weeks apart, which is the
    # error a form full of numbers hides and this makes plain.
    from datetime import date

    six_night = date.fromisoformat(six["entries"][0]["target_date"])
    thirty_night = date.fromisoformat(thirty["entries"][0]["target_date"])
    assert (thirty_night - six_night).days == 24
    assert six["message"] != thirty["message"]


def test_preview_respects_closed_days(client):
    body = client.post(
        "/api/restaurants/window-preview",
        json={"drop_type": "rolling", "days_out": 20, "drop_hour": 9, "open_days": [4, 5, 6]},
    ).json()
    # JS weekdays 4,5,6 are Thu/Fri/Sat = Python 3,4,5.
    from datetime import date

    for entry in body["entries"]:
        assert date.fromisoformat(entry["target_date"]).weekday() in (3, 4, 5)


def test_preview_needs_enough_to_go_on(client):
    assert client.post("/api/restaurants/window-preview", json={}).json()["ok"] is False
    rolling = client.post(
        "/api/restaurants/window-preview", json={"drop_type": "rolling"}
    ).json()
    assert rolling["ok"] is False
    assert "days-out" in rolling["message"]

    # No hour is not midnight.
    hourless = client.post(
        "/api/restaurants/window-preview", json={"drop_type": "rolling", "days_out": 30}
    ).json()
    assert (hourless["ok"], hourless["entries"]) == (False, [])
    assert "drop hour" in hourless["message"]

    guestlist = client.post(
        "/api/restaurants/window-preview", json={"drop_type": "none"}
    ).json()
    assert guestlist["ok"] is True
    assert "Guest list" in guestlist["message"]
