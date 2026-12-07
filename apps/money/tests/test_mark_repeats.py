"""Marking a purchase as recurring (2026-11-06: "How can I easily
mark an Activity entry as recurring?"): from its sheet, as often as you say,
kept and followed after the detector would have let it go."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import recurring, sorting, store
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

GYM = dict(merchant="Equinox", primary="PERSONAL_CARE", detailed="PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS")
WINE = dict(merchant="Greenpoint Wine & Liquor", primary="FOOD_AND_DRINK",
            detailed="FOOD_AND_DRINK_BEER_WINE_AND_LIQUOR")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")


def _add(conn, card, amount, day, **shop):
    [tx] = insert(conn, plaid_tx(card, amount, day, **shop))
    sorting.sort_new(conn, [tx], claude=False)
    conn.commit()
    return tx


def _repeats(client, tx, **params):
    return client.get("/api/money/transactions/{}/repeats".format(tx), params=params).json()


def test_one_charge_marked_monthly_joins_recurring_and_coming_up(conn, client, card):
    tx = _add(conn, card, 185, "2026-10-28", **GYM)
    before = _repeats(client, tx)
    assert (before["stream"], before["others"], before["suggested"]) == (None, [], "monthly")
    assert before["windows"]["monthly"] == 5

    r = client.post("/api/money/transactions/{}/repeats".format(tx), params={"today": "2026-11-20"},
                    json={"cadence": "monthly", "kind": "subscription"})
    assert r.status_code == 200, r.text
    stream = r.json()["stream"]
    assert (stream["cadence"], stream["kind"], stream["status"], stream["answer"], stream["source"]) == (
        "monthly", "subscription", "established", "yes", "you")
    assert stream["next_date"] == "2026-11-28"

    listed = client.get("/api/money/recurring").json()
    assert [s["name"] for s in listed["items"]] == ["Equinox"]
    assert listed["subscriptions_monthly"] == 185
    coming = client.get("/api/money/overview", params={"today": "2026-11-20"}).json()["coming"]
    assert [(c["name"], c["date"]) for c in coming] == [("Equinox", "2026-11-28")]

    # The detector, which wants three charges, neither drops nor changes it.
    recurring.detect(conn, date(2026, 11, 20))
    conn.commit()
    assert _repeats(client, tx)["stream"]["next_date"] == "2026-11-28"


def test_the_next_charge_moves_it_on_by_your_rhythm(conn, client, card):
    tx = _add(conn, card, 185, "2026-10-28", **GYM)
    client.post("/api/money/transactions/{}/repeats".format(tx), params={"today": "2026-11-01"},
                json={"cadence": "monthly", "kind": "bill"})
    later = _add(conn, card, 190, "2026-11-28", **GYM)
    recurring.detect(conn, date(2026, 12, 1))
    conn.commit()
    row = conn.execute("SELECT * FROM recurring").fetchone()
    assert (row["last_date"], row["next_date"], row["count"], row["last_amount"]) == (
        "2026-11-28", "2026-12-28", 2, 190)
    assert (row["previous_amount"], row["price_changed_on"]) == (185, "2026-11-28")
    assert (row["status"], row["kind"], row["cadence"]) == ("established", "bill", "monthly")
    # Long after a charge that never came, it ends as a found one would.
    recurring.detect(conn, date(2027, 2, 1))
    conn.commit()
    assert _repeats(client, later)["stream"]["status"] == "ended"


def test_a_shop_you_buy_from_whenever_stays_once_you_say_so(conn, client, card):
    whenever = [("2026-04-02", 22.5), ("2026-04-19", 160.0), ("2026-05-30", 48.1), ("2026-06-04", 91.0),
                ("2026-07-11", 35.2), ("2026-07-29", 120.4), ("2026-08-21", 64.0), ("2026-09-06", 27.9),
                ("2026-09-30", 140.0)]
    on_beat = [("2026-10-01", 72.93), ("2026-10-16", 72.93), ("2026-10-31", 72.93)]
    ids = insert(conn, *[plaid_tx(card, a, d, **WINE) for d, a in whenever + on_beat])
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    recurring.detect(conn, date(2026, 11, 6))
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM recurring").fetchone()[0] == 0     # a habit, by the rules
    client.post("/api/money/transactions/{}/repeats".format(ids[-1]), params={"today": "2026-11-06"},
                json={"cadence": "semimonthly", "kind": "subscription"})
    recurring.detect(conn, date(2026, 11, 6))
    conn.commit()
    stream = _repeats(client, ids[-1])["stream"]
    assert (stream["cadence"], stream["answer"], stream["status"]) == ("semimonthly", "yes", "established")
    assert stream["next_date"] == "2026-11-15"

    # Its history is the three on the beat at about its amount, not the
    # shop's whenever purchases (several streams a shop, Nov 6).
    assert (stream["average"], stream["variable"]) == (72.93, 0)
    row = conn.execute("SELECT * FROM recurring").fetchone()
    assert (row["first_date"], row["count"]) == ("2026-10-01", 3)

    # The next ones: a $79.50 bottle is ordinary shopping there and does not
    # move it on; the $73.10 on its beat does, by the rhythm you gave it.
    _add(conn, card, 79.5, "2026-11-12", **WINE)
    _add(conn, card, 73.10, "2026-11-14", **WINE)
    recurring.detect(conn, date(2026, 11, 16))
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM recurring").fetchone()[0] == 1
    row = conn.execute("SELECT * FROM recurring").fetchone()
    assert (row["last_date"], row["next_date"], row["count"]) == ("2026-11-14", "2026-11-30", 4)
    assert (row["last_amount"], row["average"], row["variable"], row["previous_amount"]) == (73.10, 72.99, 0, 72.93)


def test_a_found_stream_keeps_the_rhythm_you_chose(conn, client, card):
    ids = insert(conn, *[plaid_tx(card, 15.49, d, merchant="Netflix", primary="ENTERTAINMENT",
                                  detailed="ENTERTAINMENT_TV_AND_MOVIES")
                         for d in ("2026-08-03", "2026-09-03", "2026-10-03")])
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, date(2026, 10, 10))
    conn.commit()
    assert _repeats(client, ids[0])["stream"]["source"] == "found"
    client.post("/api/money/transactions/{}/repeats".format(ids[0]), params={"today": "2026-10-10"},
                json={"cadence": "monthly", "kind": "bill"})
    recurring.detect(conn, date(2026, 10, 10))
    conn.commit()
    stream = _repeats(client, ids[0])["stream"]
    assert (stream["kind"], stream["source"], stream["next_date"]) == ("bill", "you", "2026-11-03")


def test_not_recurring_after_all(conn, client, card):
    tx = _add(conn, card, 185, "2026-10-28", **GYM)
    client.post("/api/money/transactions/{}/repeats".format(tx), json={"cadence": "monthly", "kind": "subscription"})
    r = client.delete("/api/money/transactions/{}/repeats".format(tx))
    assert r.status_code == 200 and r.json()["stream"]["answer"] == "not_one"
    assert client.get("/api/money/recurring").json()["subscriptions_monthly"] == 0
    # `forget` drops the row altogether.
    client.post("/api/money/transactions/{}/repeats".format(tx), json={"cadence": "monthly", "kind": "subscription"})
    forgot = client.delete("/api/money/transactions/{}/repeats".format(tx), params={"forget": "true"}).json()
    assert (forgot["stream"], forgot["others"]) == (None, [])
    assert conn.execute("SELECT COUNT(*) FROM recurring").fetchone()[0] == 0


def test_how_often_it_seems_to_come(conn, client, card):
    ids = insert(conn, *[plaid_tx(card, 20, d, **GYM) for d in ("2026-09-01", "2026-09-15", "2026-10-01")])
    conn.commit()
    assert _repeats(client, ids[0])["suggested"] == "semimonthly"
    assert recurring.suggest([store.transaction(conn, ids[0])]) == "monthly"


@pytest.mark.parametrize("body, words", [
    ({"cadence": "daily", "kind": "subscription"}, "how often"),
    ({"cadence": "monthly", "kind": "income"}, "subscription or a bill"),
])
def test_what_it_refuses(conn, client, card, body, words):
    tx = _add(conn, card, 185, "2026-10-28", **GYM)
    r = client.post("/api/money/transactions/{}/repeats".format(tx), json=body)
    assert r.status_code == 400 and words in r.json()["detail"]
    assert conn.execute("SELECT COUNT(*) FROM recurring").fetchone()[0] == 0


def test_money_coming_in_or_a_purchase_with_no_shop_is_refused(conn, client, card):
    refund = _add(conn, card, -40, "2026-10-28", **GYM)
    r = client.post("/api/money/transactions/{}/repeats".format(refund), json={"cadence": "monthly"})
    assert r.status_code == 400 and "going out" in r.json()["detail"]
    conn.execute("UPDATE transactions SET merchant_key = '' WHERE id = ?", (refund,))
    conn.commit()
    r = client.post("/api/money/transactions/{}/repeats".format(refund), json={"cadence": "monthly"})
    assert r.status_code == 400 and "no shop" in r.json()["detail"]


def test_a_private_purchase_marked_recurring_never_names_its_shop(conn, client, card):
    from apps.money.tests.test_privacy_and_routes import SECRETS

    # One on the card and one from checking, so Safe to spend and the
    # forecast (checking only) have the private stream to count, not skip.
    checking = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", current=4000,
                           available=4000, name="Checking")
    shop = dict(merchant="Catbird", primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")
    tx = _add(conn, card, 186, "2026-10-28", **shop)
    debit = _add(conn, checking, 60, "2026-10-25", **shop)
    conn.execute("UPDATE transactions SET private=1, private_label='Christmas present', private_source='you' "
                 "WHERE id IN (?, ?)", (tx, debit))
    conn.commit()
    for purchase in (tx, debit):
        r = client.post("/api/money/transactions/{}/repeats".format(purchase), params={"today": "2026-11-20"},
                        json={"cadence": "monthly", "kind": "subscription"})
        assert r.status_code == 200, r.text
        assert not any(secret in r.text.lower() for secret in SECRETS), r.text     # the Undo it carries too
    # Every route asked must exist: a 404's body names nothing, and passed
    # this test while it asked for /safe-to-spend, which never was a route.
    for path in ("/recurring", "/overview?today=2026-11-20", "/forecast?today=2026-11-20", "/yearly",
                 "/safe?today=2026-11-20", "/month-review?month=2026-11&today=2026-12-02", "/signals",
                 "/transactions/{}/repeats".format(tx), "/transactions/{}/repeats".format(debit)):
        response = client.get("/api/money" + path)
        assert response.status_code == 200, (path, response.status_code)
        text = response.text.lower()
        for secret in SECRETS:
            assert secret not in text, (path, secret)
    leaving = client.get("/api/money/safe", params={"today": "2026-11-20"}).json()["leaving"]
    assert [(x["name"], x["amount"], x["private"]) for x in leaving if x["source"] == "recurring"] == [
        ("A private purchase", 60.0, True)]
    events = client.get("/api/money/forecast", params={"today": "2026-11-20"}).json()["events"]
    assert ("A private purchase", -60.0) in [(e["name"], e["amount"]) for e in events]


NETFLIX = dict(merchant="Netflix", primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")


def _netflix(conn, card, today):
    ids = insert(conn, *[plaid_tx(card, 15.49, d, **NETFLIX) for d in ("2026-08-03", "2026-09-03", "2026-10-03")])
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, today)
    conn.commit()
    return ids


def test_marking_a_late_one_is_not_undone_by_the_next_sync(conn, client, card):
    # Seven weeks since its last charge: the rules call it ended. You say it
    # still comes; the next sync keeps your date, and it ends only once that
    # date is well overdue too.
    ids = _netflix(conn, card, date(2026, 11, 20))
    assert _repeats(client, ids[-1])["stream"]["status"] == "ended"
    client.post("/api/money/transactions/{}/repeats".format(ids[-1]), params={"today": "2026-11-20"},
                json={"cadence": "monthly", "kind": "subscription"})
    recurring.detect(conn, date(2026, 11, 20))
    conn.commit()
    stream = _repeats(client, ids[-1])["stream"]
    assert (stream["status"], stream["next_date"], stream["source"]) == ("established", "2026-12-03", "you")
    recurring.detect(conn, date(2026, 12, 20))
    conn.commit()
    assert _repeats(client, ids[-1])["stream"]["status"] == "ended"


class TestUndo:
    def test_a_stream_the_tap_made_goes(self, conn, client, card):
        tx = _add(conn, card, 185, "2026-10-28", **GYM)
        said = client.post("/api/money/transactions/{}/repeats".format(tx), json={"cadence": "monthly"}).json()
        assert (said["undo"]["created"], said["undo"]["before"]) == (True, None)
        back = client.post("/api/money/transactions/{}/repeats/undo".format(tx), json=said["undo"])
        assert back.status_code == 200 and back.json()["stream"] is None
        assert conn.execute("SELECT COUNT(*) FROM recurring").fetchone()[0] == 0

    def test_a_found_one_you_called_not_recurring_comes_back_as_it_was(self, conn, client, card):
        ids = _netflix(conn, card, date(2026, 10, 10))
        stream_id = _repeats(client, ids[0])["stream"]["id"]
        client.patch("/api/money/recurring/{}".format(stream_id), json={"answer": "not_one"})
        was = tuple(conn.execute("SELECT * FROM recurring").fetchone())
        said = client.post("/api/money/transactions/{}/repeats".format(ids[0]), params={"today": "2026-10-10"},
                           json={"cadence": "biweekly", "kind": "bill"}).json()
        assert said["undo"]["created"] is False and said["stream"]["source"] == "you"
        client.post("/api/money/transactions/{}/repeats/undo".format(ids[0]), json=said["undo"])
        assert tuple(conn.execute("SELECT * FROM recurring").fetchone()) == was
        # So the next sync leaves it answered, not found again as a new one.
        recurring.detect(conn, date(2026, 10, 10))
        conn.commit()
        assert [(r["id"], r["answer"]) for r in conn.execute("SELECT * FROM recurring")] == [(stream_id, "not_one")]

    def test_it_touches_only_this_shop_and_wants_the_whole_stream(self, conn, client, card):
        ids = _netflix(conn, card, date(2026, 10, 10))
        gym = _add(conn, card, 185, "2026-10-28", **GYM)
        said = client.post("/api/money/transactions/{}/repeats".format(ids[0]), json={"cadence": "monthly"}).json()
        assert client.post("/api/money/transactions/{}/repeats/undo".format(gym), json=said["undo"]).status_code == 404
        partial = dict(said["undo"], before={"answer": ""})
        assert client.post("/api/money/transactions/{}/repeats/undo".format(ids[0]), json=partial).status_code == 400
        assert _repeats(client, ids[0])["stream"]["source"] == "you"
