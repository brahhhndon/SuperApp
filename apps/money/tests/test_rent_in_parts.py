"""Rent paid in parts (2026-11-06): rent split between two people, each
from their own accounts. The other person sends the full amount by Zelle;
the owner's share goes to them by Venmo, split into two payments because of
a transfer limit.

In this fixture the share is $2,500, sent from Venmo (linked through Plaid as its own
account, "Personal Profile") as $1,400 and $1,100 on the 1st; the next day
checking shows Venmo pulling the same two amounts. What is held here:

  * the whole is the bill: $2,500 a month, in 2 payments, every part of it
    taken, never half of it;
  * a payment to the partner that isn't rent (a pet's grooming, dinner the same
    day) stays out of it;
  * Venmo topping itself up from checking is not a second rent: not in Safe
    to spend, the forecast or the Zelle notice, when Venmo is linked; when it
    isn't, those lines are all Money sees, and they are offered as one;
  * a bill you marked from one part ($1,100) is offered as the whole, with
    Undo, and Needs you says so without naming her;
  * the first part, with the second still to come, is filed with the bill
    and doesn't move it on;
  * the partner's Zelle of the full rent, on her own account, is hers.
"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import recurring, safe, signals, sorting, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 25)
RENT = dict(primary="RENT_AND_UTILITIES", detailed="RENT_AND_UTILITIES_RENT", confidence="HIGH")
MOVED = dict(primary="TRANSFER_OUT", detailed="TRANSFER_OUT_ACCOUNT_TRANSFER", confidence="MEDIUM")
APPS = dict(primary="TRANSFER_OUT", detailed="TRANSFER_OUT_TRANSFER_OUT_FROM_APPS", confidence="HIGH")
MONTHS = range(7, 12)


def venmo(account, amount, day, memo="🏠", payee="Jordan Lee", **pfc):
    """A payment on Venmo's own account as Plaid sends it: the person and
    the note, no merchant."""
    tx = plaid_tx(account, amount, day, merchant=None, name='{} "{}"'.format(payee, memo), **(pfc or RENT))
    tx["merchant_entity_id"] = tx["logo_url"] = tx["website"] = None
    tx["location"] = {}
    return tx


def pull(account, amount, day):
    """Venmo topping itself up from checking: the bank names only Venmo."""
    tx = plaid_tx(account, amount, day, merchant=None, name="Venmo", **APPS)
    tx["merchant_entity_id"] = tx["logo_url"] = tx["website"] = None
    tx["location"] = {}
    return tx


def rent_months(acct, chk=None, months=MONTHS):
    out = []
    for m in months:
        day = "2026-{:02d}-01".format(m)
        # The bank's label for the second part wavers; the whole is still rent.
        out += [venmo(acct, 1400.0, day), venmo(acct, 1100.0, day, memo="🏠 2", **(MOVED if m >= 10 else RENT))]
        if chk:
            nxt = "2026-{:02d}-02".format(m)
            out += [pull(chk, 1400.0, nxt), pull(chk, 1100.0, nxt)]
    return out


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def world(conn):
    chk = add_account(conn, add_login(conn, "Coastal Credit Union"), "chk", "depository", "checking",
                      current=9000, available=9000, name="BASIC CHECKING")
    ven = add_account(conn, add_login(conn, "Venmo - Personal"), "ven", "depository", "checking",
                      current=0, available=0, name="Personal Profile")
    ids = insert(conn, *rent_months(ven, chk),
                 venmo(ven, 289.0, "2026-09-13", memo="Pet grooming", primary="GENERAL_MERCHANDISE",
                       detailed="GENERAL_MERCHANDISE_PET_SUPPLIES"),
                 venmo(ven, 40.0, "2026-10-01", memo="🏠 dinner", primary="FOOD_AND_DRINK",
                       detailed="FOOD_AND_DRINK_RESTAURANT"))
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, TODAY)
    conn.commit()
    return {"chk": chk, "ven": ven, "ids": ids}


def _rent(conn, account="ven"):
    rows = conn.execute("SELECT * FROM recurring WHERE account_id = ? AND direction = 'out' AND status != 'ended'",
                        (account,)).fetchall()
    rows = [r for r in rows if r["last_amount"] > 1000]
    assert len(rows) == 1, [dict(r) for r in rows]
    return rows[0]


def test_the_whole_is_the_bill(conn, world):
    rent = _rent(conn)
    assert (rent["together"], rent["parts"], rent["last_amount"], rent["cadence"], rent["kind"], rent["status"]) \
        == (1, 2, 2500.0, "monthly", "bill", "established")
    assert rent["next_date"] == "2026-12-01"
    parts = [r["id"] for r in conn.execute(
        "SELECT id FROM transactions WHERE account_id = 'ven' AND amount IN (1400, 1100)")]
    assert len(parts) == 10
    assert set(parts) <= recurring.claimed_ids(conn, {rent["id"]})
    # Recurring's bills add up to the whole, once a month.
    assert views.recurring_list(conn)["bills_monthly"] == 2500.0


def test_what_else_she_is_paid_stays_out(conn, world):
    rent = _rent(conn)
    taken = recurring.claimed_ids(conn, {rent["id"]})
    others = {r["id"] for r in conn.execute(
        "SELECT id FROM transactions WHERE account_id = 'ven' AND amount IN (289, 40)")}
    assert len(others) == 2 and not (others & taken)


def test_with_one_part_paid_only_the_rest_is_still_leaving(conn, world):
    def rent_leaving():
        return [x["amount"] for x in safe.leaving(conn, date(2026, 12, 1), date(2026, 12, 4)) if x["source"] == "recurring"]

    assert rent_leaving() == [2500.0]
    first = [t for t in rent_months("ven", "chk") if t["account_id"] == "ven" and t["amount"] == 1400][0]
    sorting.sort_new(conn, insert(conn, dict(first, transaction_id="dec-1", date="2026-12-01", authorized_date="2026-12-01",
                                             authorized_datetime=None, pending=True)), claude=False)
    assert rent_leaving() == [1100.0]


def test_venmo_topping_up_is_not_a_second_rent(conn, world):
    leaving = safe.leaving(conn, TODAY, date(2026, 12, 4))
    assert [(x["name"], x["amount"]) for x in leaving if x["source"] == "recurring"] == \
        [(_rent(conn)["name"], 2500.0)]
    assert all(r["account_id"] != "chk" for r in recurring.active(conn, "out"))
    assert views.p2p_streams(conn) == []
    assert not [i for i in signals.p2p_bills(conn, TODAY)]


def test_without_venmo_linked_its_lines_are_offered_as_one(conn):
    chk = add_account(conn, add_login(conn, "Coastal Credit Union"), "chk", "depository", "checking",
                      current=9000, available=9000, name="BASIC CHECKING")
    ids = insert(conn, *[pull(chk, a, "2026-{:02d}-01".format(m)) for m in MONTHS for a in (1400.0, 1100.0)])
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, TODAY)
    offered = views.p2p_streams(conn)
    assert [(p["app"], p["payee"], p["amount"], p["suggested"]) for p in offered] == [("Venmo", "Venmo", 2500.0, "rent")]
    assert signals.p2p_bills(conn, TODAY)[0]["title"] == "Rent by Venmo? $2,500 goes out every month"


def test_zelle_in_parts_on_consecutive_days(conn):
    chk = add_account(conn, add_login(conn, "Chase"), "chk", "depository", "checking", current=9000,
                      available=9000, name="Chase checking")

    def zelle(amount, day, conf):
        tx = plaid_tx(chk, amount, day, merchant=None, name="Zelle payment to Jordan Lee Conf# {}".format(conf),
                      **APPS)
        tx["merchant_entity_id"] = None
        return tx

    txs = []
    for i, m in enumerate(MONTHS):
        txs += [zelle(1400.0, "2026-{:02d}-01".format(m), "a{}".format(i)),
                zelle(1100.0, "2026-{:02d}-02".format(m), "b{}".format(i))]
    txs.append(zelle(40.0, "2026-09-02", "dinner"))
    ids = insert(conn, *txs)
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, TODAY)
    rent = _rent(conn, "chk")
    assert (rent["together"], rent["last_amount"], rent["merchant_key"]) == (1, 2500.0, "p:zelle:jordan lee")
    taken = recurring.claimed_ids(conn, {rent["id"]})
    dinner = conn.execute("SELECT id FROM transactions WHERE amount = 40").fetchone()["id"]
    assert len(taken) == 10 and dinner not in taken


@pytest.fixture
def marked(conn):
    """The owner's state on Nov 6: a bill he marked from the $1,100, beside
    the detector's $1,400 he said isn't recurring."""
    ven = add_account(conn, add_login(conn, "Venmo - Personal"), "ven", "depository", "checking",
                      current=0, available=0, name="Personal Profile")
    ids = insert(conn, *rent_months(ven))
    sorting.sort_new(conn, ids, claude=False)
    small = conn.execute("SELECT * FROM transactions WHERE amount = 1100 ORDER BY date DESC").fetchone()
    stream_id = recurring.mark(conn, small, "monthly", "bill", TODAY, 1090, 1110)
    recurring.detect(conn, TODAY)
    conn.commit()
    return stream_id


def test_a_bill_marked_from_one_part_is_offered_the_whole(conn, marked, client):
    mine = conn.execute("SELECT * FROM recurring WHERE id = ?", (marked,)).fetchone()
    assert (mine["last_amount"], mine["together"]) == (1100.0, 0)
    offers = views.recurring_list(conn)["in_parts"]
    assert [(o["id"], o["parts"], o["total"]) for o in offers] == [(marked, [1400.0, 1100.0], 2500.0)]
    said = [i for i in signals.bills_in_parts(conn, TODAY)]
    assert [i["title"] for i in said] == ["A bill paid in 2 parts: $1,400 + $1,100 each time"]
    assert "Jordan" not in said[0]["title"] + said[0]["detail"]

    out = client.post("/api/money/recurring/{}/together".format(marked))
    assert out.status_code == 200, out.text
    with_both = conn.execute("SELECT * FROM recurring WHERE id = ?", (marked,)).fetchone()
    assert (with_both["together"], with_both["parts"], with_both["last_amount"], with_both["amount_min"]) \
        == (1, 2, 2500.0, None)
    assert len(recurring.claimed_ids(conn, {marked})) == 10
    assert views.recurring_list(conn)["in_parts"] == []
    # Another sync keeps it whole.
    recurring.detect(conn, TODAY)
    assert conn.execute("SELECT last_amount, together FROM recurring WHERE id = ?", (marked,)).fetchone()[:] \
        == (2500.0, 1)

    back = client.post("/api/money/recurring/{}/together/undo".format(marked), json=out.json()["undo"])
    assert back.status_code == 200, back.text
    again = conn.execute("SELECT * FROM recurring WHERE id = ?", (marked,)).fetchone()
    assert (again["together"], again["last_amount"], again["amount_min"], again["amount_max"]) \
        == (0, 1100.0, 1090.0, 1110.0)


def test_count_as_one_from_the_bell_can_be_undone(conn, marked):
    """The bell's "Count as one" answers with the same Undo as Recurring's."""
    [item] = signals.bills_in_parts(conn, TODAY)
    done = signals.act("money-together", item["id"], TODAY)
    assert done["said"] == "Counted as one payment" and done["undo"]["of"] == "together"
    assert conn.execute("SELECT together FROM recurring WHERE id = ?", (marked,)).fetchone()[0] == 1
    signals.undo(done["undo"])
    again = conn.execute("SELECT * FROM recurring WHERE id = ?", (marked,)).fetchone()
    assert (again["together"], again["last_amount"], again["amount_min"], again["amount_max"]) \
        == (0, 1100.0, 1090.0, 1110.0)


def test_only_a_payment_in_parts_is_offered(conn, client):
    ven = add_account(conn, add_login(conn, "Venmo - Personal"), "ven", "depository", "checking", name="Venmo")
    ids = insert(conn, *[venmo(ven, 1100.0, "2026-{:02d}-01".format(m)) for m in MONTHS])
    sorting.sort_new(conn, ids, claude=False)
    small = conn.execute("SELECT * FROM transactions ORDER BY date DESC").fetchone()
    stream_id = recurring.mark(conn, small, "monthly", "bill", TODAY)
    conn.commit()
    assert views.parts_offers(conn) == []
    assert client.post("/api/money/recurring/{}/together".format(stream_id)).status_code == 400


def test_the_first_part_is_filed_before_the_second_arrives(conn, marked):
    recurring.count_together(conn, marked)
    ven = "ven"
    first = insert(conn, venmo(ven, 1100.0, "2026-12-01", **MOVED))
    sorting.sort_new(conn, first, claude=False)
    row = conn.execute("SELECT * FROM transactions WHERE id = ?", (first[0],)).fetchone()
    assert recurring.belongs(conn, row)["id"] == marked
    # Filed as the bill it is part of, though the bank called it a transfer.
    assert row["kind"] == "spend"
    recurring.detect(conn, date(2026, 12, 1))
    s = conn.execute("SELECT * FROM recurring WHERE id = ?", (marked,)).fetchone()
    assert (s["last_date"], s["last_amount"]) == ("2026-11-01", 2500.0)

    second = insert(conn, venmo(ven, 1400.0, "2026-12-01"))
    sorting.sort_new(conn, second, claude=False)
    recurring.detect(conn, date(2026, 12, 2))
    s = conn.execute("SELECT * FROM recurring WHERE id = ?", (marked,)).fetchone()
    assert (s["last_date"], s["last_amount"], s["next_date"], s["parts"]) == ("2026-12-01", 2500.0, "2027-01-01", 2)


def test_the_partners_full_rent_is_hers(conn, world):
    hers = add_account(conn, add_login(conn, "Chase"), "hers", "depository", "checking", current=9000,
                       available=9000, name="Sam's checking", owner="partner")
    txs = []
    for i, m in enumerate(MONTHS):
        tx = plaid_tx(hers, 5000.0, "2026-{:02d}-01".format(m), merchant=None,
                      name="Zelle payment to Noble Street LLC Conf# k{}".format(i), **APPS)
        tx["merchant_entity_id"] = None
        txs.append(tx)
    ids = insert(conn, *txs)
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, TODAY)
    assert [x["amount"] for x in safe.leaving(conn, TODAY, date(2026, 12, 4)) if x["source"] == "recurring"] == [2500.0]
    assert views.p2p_streams(conn) == []
