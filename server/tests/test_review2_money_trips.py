"""review2 L5: Money's rename matching must not depend on the order Notion lists trips in."""

from server.tests.test_trip_consumers import world  # noqa: F401  (the fixture)
from server.tests.test_trip_review import TestMoneyKeepsOverlappingTripsApart as Helpers


def test_a_rename_and_a_new_overlapping_trip_in_one_answer_keep_each_its_own_row(world, tmp_path, monkeypatch):
    t = Helpers()
    conn = t.money(tmp_path, monkeypatch)
    try:
        t.remember(conn, monkeypatch, [{"name": "Lisbon", "start": "2026-12-01", "end": "2026-12-10"}])
        lisbon = conn.execute("SELECT id FROM trips WHERE source = 'trip' AND name = 'Lisbon'").fetchone()["id"]
        # Newest start first, as the list sorts: Porto (inside Lisbon's dates) is met before the renamed trip.
        t.remember(conn, monkeypatch, [{"name": "Porto", "start": "2026-12-05", "end": "2026-12-08"},
                                       {"name": "Lisbon and Sintra", "start": "2026-12-01", "end": "2026-12-10"}])
        names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM trips WHERE source = 'trip'")}
        assert names[lisbon] == "Lisbon and Sintra"           # the spend attached to the first row stays with that trip
        assert sorted(names.values()) == ["Lisbon and Sintra", "Porto"]
    finally:
        conn.close()


def test_the_same_answer_in_the_other_order_gives_the_same_rows(world, tmp_path, monkeypatch):
    t = Helpers()
    conn = t.money(tmp_path, monkeypatch)
    try:
        t.remember(conn, monkeypatch, [{"name": "Lisbon", "start": "2026-12-01", "end": "2026-12-10"}])
        lisbon = conn.execute("SELECT id FROM trips WHERE source = 'trip' AND name = 'Lisbon'").fetchone()["id"]
        t.remember(conn, monkeypatch, [{"name": "Lisbon and Sintra", "start": "2026-12-01", "end": "2026-12-10"},
                                       {"name": "Porto", "start": "2026-12-05", "end": "2026-12-08"}])
        assert conn.execute("SELECT name FROM trips WHERE id = ?", (lisbon,)).fetchone()["name"] == "Lisbon and Sintra"
    finally:
        conn.close()
