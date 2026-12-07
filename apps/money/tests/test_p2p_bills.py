"""Rent paid by Zelle (2026-11-06: "Zelle we can just use the bank
account with a notice for recurring transactions (rent)").

Zelle has no API: its payments are lines on the checking account, labeled by
Plaid TRANSFER_OUT_TRANSFER_OUT_FROM_APPS, and Money files every transfer
out as money between your own accounts. The mapping stays; what is held
here:

  * the payee keys the stream, not the bank's line with its changing
    confirmation number, and a $40 dinner paid to the same person doesn't
    break rent's rhythm;
  * Recurring offers it ("Count it as a bill" / "Not a bill"), and Needs you
    asks once, never naming the payee;
  * counted as a bill, it reaches Coming up, Safe to spend, the forecast and
    Spending's Bills, later payments follow it, nothing files them back as
    transfers, and Undo puts everything back;
  * never a private payment's payee, never the partner's own account's, and never
    to Claude from her account.
"""

from __future__ import annotations

import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, db, insights, privacy, recurring, safe, signals, sorting, store, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 25)
APPS = dict(primary="TRANSFER_OUT", detailed="TRANSFER_OUT_TRANSFER_OUT_FROM_APPS", confidence="HIGH")
CONFS = ["ab12cd34", "xy98kl76", "q7w2e9r4", "mm55nn66", "zt31ux80", "pp04qq19"]


def zelle(account, amount, day, payee="Jordan Lee", conf="ab12cd34", **over):
    """A Zelle payment as Plaid sends it from a Chase-style checking account:
    no merchant, no entity, the payee and a confirmation number in the name."""
    tx = plaid_tx(account, amount, day, merchant=None, name="Zelle payment to {} Conf# {}".format(payee, conf),
                  **APPS)
    tx["payment_channel"] = "other"
    tx["logo_url"] = tx["website"] = None
    tx["location"] = {}
    tx.update(over)
    return tx


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def world(conn):
    """The owner's checking and card; rent of $2,000 by Zelle on the 1st, July to
    November, each with its own confirmation number; $40 to the same person
    for dinner one evening; payday pinned after the next rent."""
    chk = add_account(conn, add_login(conn, "Chase"), "chk", "depository", "checking", current=6000,
                      available=6000, name="Chase checking")
    card = add_account(conn, add_login(conn, "American Express"), "amex", "credit", "credit card", name="Amex")
    ids = insert(conn,
                 *[zelle(chk, 2000.0, "2026-{:02d}-01".format(m), conf=CONFS[i]) for i, m in enumerate(range(7, 12))],
                 zelle(chk, 40.0, "2026-10-15", conf="dn40dn40"),
                 plaid_tx(card, 30.0, "2026-11-10", merchant="Blue Bottle"))
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, TODAY)
    db.set_setting(conn, "payday", "2026-12-05")
    conn.commit()
    return {"chk": chk, "card": card, "ids": ids, "rent": ids[:5], "dinner": ids[5]}


def _stream(conn):
    rows = conn.execute("SELECT * FROM recurring WHERE merchant_key = 'p:zelle:jordan lee'").fetchall()
    assert len(rows) == 1, [dict(r) for r in rows]
    return rows[0]


def _tx(conn, tx_id):
    return conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()


class TestTheKey:
    @pytest.mark.parametrize("name,payee", [
        ("Zelle payment to Jordan Lee Conf# ab12cd34", "Jordan Lee"),
        ("Zelle payment to Jordan Lee JPM99ab1cd2e", "Jordan Lee"),
        ("Zelle Transfer Conf# 9x7k2; Jordan Lee", "Jordan Lee"),
        ("ZELLE TO LEE JORDAN ON 10/01 REF # WFCT0ABC1234", "Lee Jordan"),
        ("Cash App*Jordan Lee", "Jordan Lee"),
        ("ZELLE PAYMENT TO MARIA DE LA CRUZ JPM123", "Maria De La Cruz"),
        ("Zelle payment to Chase Miller Conf# 77aa", "Chase Miller"),
    ])
    def test_the_payee_not_the_reference(self, name, payee):
        paid = store.p2p({"name": name, "merchant_name": None})
        assert paid is not None and paid[2] == payee

    def test_a_confirmation_number_never_splits_a_payee(self):
        keys = {store.merchant_key({"name": "Zelle payment to Jordan Lee Conf# {}".format(c),
                                    "merchant_name": None, "merchant_entity_id": None}) for c in CONFS}
        assert keys == {"p:zelle:jordan lee"}

    def test_the_apps_entity_id_does_not_make_every_payment_one_shop(self):
        """Plaid can name the app as the merchant; two people stay two."""
        a = store.merchant_key({"name": "Zelle payment to Jordan Lee Conf# a1", "merchant_name": "Zelle",
                                "merchant_entity_id": "ent-zelle"})
        b = store.merchant_key({"name": "Zelle payment to Jordan Lee Conf# b2", "merchant_name": "Zelle",
                                "merchant_entity_id": "ent-zelle"})
        assert (a, b) == ("p:zelle:jordan lee", "p:zelle:jordan lee")

    def test_no_payee_no_payee_key(self):
        assert store.p2p({"name": "VENMO PAYMENT 1023456789 WEB ID: 3264681992"}) is None
        assert store.merchant_key({"name": "Blue Bottle Coffee", "merchant_name": "Blue Bottle"}) == "n:blue bottle"

    def test_payments_stored_before_are_rekeyed(self, conn, world):
        conn.execute("UPDATE transactions SET merchant_key = 'n:zelle payment to jordan lee conf ab cd' "
                     "WHERE id = ?", (world["rent"][0],))
        assert store.rekey_p2p(conn) == 1
        assert _tx(conn, world["rent"][0])["merchant_key"] == "p:zelle:jordan lee"
        assert store.rekey_p2p(conn) == 0

    def test_a_private_payee_and_a_rule_follow_the_new_key(self, conn, world):
        """Rekeying must not drop what was said about the old key: a payee kept
        private stays private for later payments, and a rule keeps applying."""
        old = "n:zelle payment to jordan lee conf ab cd"
        conn.execute("UPDATE transactions SET merchant_key = ? WHERE id = ?", (old, world["rent"][0]))
        conn.execute("INSERT INTO private_shops (merchant_key, label) VALUES (?, 'A present')", (old,))
        conn.execute("INSERT INTO rules (merchant_key, label, category) VALUES (?, 'Jordan', 'rent')", (old,))
        assert store.rekey_p2p(conn) == 1
        new = "p:zelle:jordan lee"
        assert conn.execute("SELECT label FROM private_shops WHERE merchant_key = ?", (new,)).fetchone()[0] == "A present"
        assert conn.execute("SELECT category FROM rules WHERE merchant_key = ?", (new,)).fetchone()[0] == "rent"
        assert store.rekey_p2p(conn) == 0          # and again changes nothing


class TestDetection:
    def test_rent_by_zelle_is_one_monthly_stream_named_for_the_payee(self, conn, world):
        s = _stream(conn)
        assert (s["kind"], s["cadence"], s["status"], s["direction"]) == ("transfer", "monthly", "established", "out")
        assert (s["name"], s["last_amount"], s["count"], s["next_date"]) == ("Jordan Lee", 2000.0, 5, "2026-12-01")
        # Every payment is still a transfer: the mapping is unchanged.
        assert {_tx(conn, i)["kind"] for i in world["ids"][:6]} == {"transfer"}

    def test_recurring_offers_it_with_rent(self, client, world):
        body = client.get("/api/money/recurring").json()
        assert [(p["payee"], p["app"], p["amount"], p["cadence"], p["suggested"], p["answer"]) for p in body["p2p"]] == [
            ("Jordan Lee", "Zelle", 2000.0, "monthly", "rent", "")]
        assert {"bills", "rent"} <= {c["id"] for c in body["bill_categories"]}
        assert not any(i["name"] == "Jordan Lee" for i in body["items"])

    def test_a_small_one_by_cash_app_is_offered_as_bills(self, client, conn, world):
        ids = insert(conn, *[plaid_tx(world["chk"], 120.0, "2026-{:02d}-20".format(m), merchant=None,
                                      name="Cash App*Jordan Lee", **APPS) for m in (8, 9, 10, 11)])
        sorting.sort_new(conn, ids, claude=False)
        recurring.detect(conn, TODAY)
        conn.commit()
        offered = {p["payee"]: (p["app"], p["suggested"]) for p in client.get("/api/money/recurring").json()["p2p"]}
        assert offered["Jordan Lee"] == ("Cash App", "bills")

    def test_the_partners_own_account_is_not_offered(self, client, conn, world):
        conn.execute("UPDATE accounts SET owner = 'partner' WHERE id = 'chk'")
        conn.commit()
        assert client.get("/api/money/recurring").json()["p2p"] == []
        assert not any("p2p" in i["id"] for i in signals.items(conn, TODAY))


class TestNeedsYou:
    def test_asks_once_without_naming_the_payee(self, conn, world):
        found = [i for i in signals.items(conn, TODAY) if i["id"].startswith("money:p2p-bill:")]
        assert [i["title"] for i in found] == ["Rent by Zelle? $2,000 goes out every month"]
        assert found[0]["actions"][0]["href"] == "/money#recurring"
        text = json.dumps(signals.items(conn, TODAY)).lower()
        assert "partner" not in text and "jordan" not in text

    def test_answered_either_way_it_stops(self, client, conn, world):
        sid = _stream(conn)["id"]
        client.patch("/api/money/recurring/{}".format(sid), json={"answer": "not_one"})
        assert not any(i["id"].startswith("money:p2p-bill:") for i in signals.items(conn, TODAY))
        client.patch("/api/money/recurring/{}".format(sid), json={"answer": ""})
        assert any(i["id"].startswith("money:p2p-bill:") for i in signals.items(conn, TODAY))
        client.post("/api/money/recurring/{}/bill".format(sid), json={"category": "rent"})
        assert not any(i["id"].startswith("money:p2p-bill:") for i in signals.items(conn, TODAY))


class TestFromTheBell:
    """Count it as a bill from the bell, with the same Undo as Recurring's
    (review, Nov 13: the bell had none)."""

    def test_count_it_as_a_bill_from_the_bell_can_be_undone(self, conn, world):
        [item] = [i for i in signals.items(conn, TODAY) if i["id"].startswith("money:p2p-bill:")]
        done = signals.act("money-bill", item["id"], TODAY)
        assert done["said"].startswith("Counted as a bill (")
        assert done["undo"]["of"] == "bill" and done["undo"]["stream_id"] == _stream(conn)["id"]
        assert _stream(conn)["kind"] == "bill"
        assert "jordan" not in done["said"].lower()
        assert signals.undo(json.loads(json.dumps(done["undo"]))) == {"undone": "bill", "stream_id": _stream(conn)["id"]}
        s = _stream(conn)
        assert (s["kind"], s["source"], s["answer"]) == ("transfer", "found", "")
        for tx_id in world["rent"]:
            assert _tx(conn, tx_id)["kind"] == "transfer"
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0
        # Asked again, since it is as it was.
        assert any(i["id"].startswith("money:p2p-bill:") for i in signals.items(conn, TODAY))

    def test_not_a_bill_from_the_bell_can_be_undone(self, conn, world):
        [item] = [i for i in signals.items(conn, TODAY) if i["id"].startswith("money:p2p-bill:")]
        done = signals.act("money-not-bill", item["id"], TODAY)
        assert _stream(conn)["answer"] == "not_one"
        signals.undo(done["undo"])
        assert _stream(conn)["answer"] == ""

    def test_a_malformed_undo_is_refused(self, conn, world):
        for bad in (None, {}, {"of": "rm -rf"}, {"of": "bill", "stream_id": "x"},
                    {"of": "answer", "stream_id": _stream(conn)["id"], "before": 5}):
            with pytest.raises(ValueError):
                signals.undo(bad)
        with pytest.raises(ValueError):
            signals.undo({"of": "bill", "stream_id": _stream(conn)["id"], "before": {"stream_id": 999}})


class TestNotABill:
    def test_not_one_and_put_back(self, client, conn, world):
        sid = _stream(conn)["id"]
        assert client.patch("/api/money/recurring/{}".format(sid), json={"answer": "not_one"}).status_code == 200
        [p] = client.get("/api/money/recurring").json()["p2p"]
        assert p["answer"] == "not_one"
        # Still a transfer, still out of Spending's bills.
        assert {_tx(conn, i)["kind"] for i in world["rent"]} == {"transfer"}
        client.patch("/api/money/recurring/{}".format(sid), json={"answer": ""})
        assert client.get("/api/money/recurring").json()["p2p"][0]["answer"] == ""


class TestCountItAsABill:
    @pytest.fixture
    def counted(self, client, conn, world):
        sid = _stream(conn)["id"]
        before = {
            "coming": client.get("/api/money/overview?today=2026-11-25").json()["coming"],
            "bills": views.spending(conn, "2026-11", TODAY)["bills"],
        }
        r = client.post("/api/money/recurring/{}/bill".format(sid), json={"category": "rent"})
        assert r.status_code == 200, r.text
        return {"id": sid, "undo": r.json()["undo"], "before": before}

    def test_the_stream_is_a_bill_of_yours(self, client, conn, counted):
        s = _stream(conn)
        assert (s["kind"], s["source"], s["answer"], s["name"]) == ("bill", "you", "yes", "Jordan Lee")
        body = client.get("/api/money/recurring").json()
        assert body["p2p"] == []
        [item] = [i for i in body["items"] if i["id"] == counted["id"]]
        assert item["kind"] == "bill" and body["bills_monthly"] == 2000.0

    def test_its_payments_are_rent_and_the_dinner_is_not(self, conn, world, counted):
        for tx_id in world["rent"]:
            t = _tx(conn, tx_id)
            assert (t["kind"], t["kind_source"], t["category"], t["category_source"]) == ("spend", "you", "rent", "rule")
        dinner = _tx(conn, world["dinner"])
        assert (dinner["kind"], dinner["category"]) == ("transfer", None)
        rule = conn.execute("SELECT * FROM rules WHERE merchant_key = 'p:zelle:jordan lee'").fetchone()
        assert (rule["category"], rule["label"], rule["private"]) == ("rent", "Jordan Lee", 0)

    def test_it_reaches_coming_up_safe_to_spend_the_forecast_and_spending(self, client, conn, counted):
        coming = client.get("/api/money/overview?today=2026-11-25").json()["coming"]
        assert any(c["name"] == "Jordan Lee" and c["date"] == "2026-12-01" and c["amount"] == 2000.0
                   for c in coming), coming
        leaving = safe.compute(conn, TODAY)["leaving"]
        assert [(x["name"], x["date"], x["amount"]) for x in leaving if x["source"] == "recurring"] == [
            ("Jordan Lee", "2026-12-01", 2000.0)]
        events = insights.forecast(conn, TODAY, days=30)["events"]
        assert any(e["name"] == "Jordan Lee" and e["kind"] == "bill" and e["amount"] == -2000.0 for e in events)
        bills = views.spending(conn, "2026-11", TODAY)["bills"]
        assert counted["before"]["bills"]["spent"] == 0
        assert bills["spent"] == 2000.0
        assert [(t["name"], t["spent"]) for t in bills["types"] if t["spent"]] == [("Rent", 2000.0)]
        # A whole usual month of rent, from the three before.
        assert any(t["name"] == "Rent" and t["usual"] == 2000.0 for t in bills["types"])

    def test_the_forecast_does_not_count_rent_as_everyday_spending_too(self, conn, counted):
        assert insights.forecast(conn, TODAY, days=30)["everyday_per_day"] < 5

    def test_nothing_files_it_back_as_a_transfer(self, conn, world, counted):
        sorting.repair_kinds(conn)
        assert sorting.unsort_for_resort(conn, world["rent"]) == []
        sorting.sort_new(conn, world["rent"], claude=False)
        recurring.detect(conn, TODAY)
        assert {_tx(conn, i)["kind"] for i in world["rent"]} == {"spend"}
        assert {_tx(conn, i)["category"] for i in world["rent"]} == {"rent"}
        s = _stream(conn)
        assert (s["kind"], s["source"], s["answer"]) == ("bill", "you", "yes")

    def test_later_payments_follow_and_a_dinner_does_not(self, conn, world, counted):
        """December's rent arrives with a new confirmation number, and the
        same day the partner's card gets $2,000 too (her account is connected):
        rent stays a bill, not a transfer between accounts."""
        hers = add_account(conn, add_login(conn, "Ally"), "kchk", "depository", "checking", name="Ally checking")
        conn.execute("UPDATE accounts SET owner = 'partner' WHERE id = ?", (hers,))
        ids = insert(conn, zelle(world["chk"], 2000.0, "2026-12-01", conf="new12345"),
                     plaid_tx(hers, -2000.0, "2026-12-01", merchant=None, name="Zelle payment from Alex Rivera",
                              primary="TRANSFER_IN", detailed="TRANSFER_IN_TRANSFER_IN_FROM_APPS"),
                     zelle(world["chk"], 40.0, "2026-12-03", conf="dn2"))
        sorting.sort_new(conn, ids, claude=False)
        rent, dinner = _tx(conn, ids[0]), _tx(conn, ids[2])
        assert (rent["kind"], rent["kind_source"], rent["category"]) == ("spend", "you", "rent")
        assert (dinner["kind"], dinner["category"]) == ("transfer", None)
        recurring.detect(conn, date(2026, 12, 4))
        assert _stream(conn)["last_date"] == "2026-12-01"
        assert _stream(conn)["next_date"] == "2027-01-01"

    def test_undo_puts_everything_back(self, client, conn, world, counted):
        r = client.post("/api/money/recurring/{}/bill/undo".format(counted["id"]), json=counted["undo"])
        assert r.status_code == 200, r.text
        s = _stream(conn)
        assert (s["kind"], s["source"], s["answer"], s["answered_at"]) == ("transfer", "found", "", None)
        for tx_id in world["rent"]:
            t = _tx(conn, tx_id)
            assert (t["kind"], t["kind_source"], t["category"], t["category_source"]) == ("transfer", "auto", None, "none")
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0
        assert [p["payee"] for p in client.get("/api/money/recurring").json()["p2p"]] == ["Jordan Lee"]
        assert views.spending(conn, "2026-11", TODAY)["bills"]["spent"] == 0
        assert client.get("/api/money/overview?today=2026-11-25").json()["coming"] == counted["before"]["coming"]

    def test_undo_refuses_another_streams_undo_and_other_payments(self, client, conn, world, counted):
        assert client.post("/api/money/recurring/999/bill/undo", json=counted["undo"]).status_code == 400
        forged = dict(counted["undo"], transactions=[dict(counted["undo"]["transactions"][0], id=world["ids"][6],
                                                          kind="income")])
        client.post("/api/money/recurring/{}/bill/undo".format(counted["id"]), json=forged)
        assert _tx(conn, world["ids"][6])["kind"] == "spend"      # Blue Bottle, untouched

    def test_only_bills_categories_and_only_payments_by_app(self, client, conn, world):
        sid = _stream(conn)["id"]
        r = client.post("/api/money/recurring/{}/bill".format(sid), json={"category": "groceries"})
        assert r.status_code == 400 and "Bills" in r.text
        ids = insert(conn, *[plaid_tx(world["card"], 15.49, "2026-{:02d}-07".format(m), merchant="Netflix",
                                      primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")
                             for m in (8, 9, 10, 11)])
        sorting.sort_new(conn, ids, claude=False)
        recurring.detect(conn, TODAY)
        conn.commit()
        netflix = conn.execute("SELECT id FROM recurring WHERE name = 'Netflix'").fetchone()["id"]
        assert client.post("/api/money/recurring/{}/bill".format(netflix), json={}).status_code == 400
        assert client.post("/api/money/recurring/424242/bill", json={}).status_code == 404

    def test_the_default_category_is_the_suggestion(self, client, conn, world):
        sid = _stream(conn)["id"]
        assert client.post("/api/money/recurring/{}/bill".format(sid), json={}).status_code == 200
        assert {_tx(conn, i)["category"] for i in world["rent"]} == {"rent"}


class TestPrivacy:
    def test_a_private_payment_hides_the_payee_everywhere(self, client, conn, world):
        privacy.make_private(conn, world["rent"][2], "Rent")
        conn.commit()
        assert client.get("/api/money/recurring").json()["p2p"] == []
        assert not any(i["id"].startswith("money:p2p-bill:") for i in signals.items(conn, TODAY))
        sid = _stream(conn)["id"]
        assert client.post("/api/money/recurring/{}/bill".format(sid), json={}).status_code == 404

    def test_claude_never_sees_the_payee_from_the_partners_account(self, conn, world):
        """Rent by Zelle from the partner's own account, counted as a bill: never
        sent to Claude, switch or not. From a joint account: only with it."""
        sid = _stream(conn)["id"]
        recurring.count_as_bill(conn, sid, "rent")

        def seen():
            args = {"start": "2026-01-01", "end": "2026-12-31"}
            return json.dumps([agent.TOOLS[n]["run"](conn, args, TODAY) for n in agent.READING]).lower()

        assert "jordan lee" in seen()                       # The owner's own: his rent
        conn.execute("UPDATE accounts SET owner = 'partner' WHERE id = 'chk'")
        for switch in ("off", "on"):
            db.set_setting(conn, "claude_joint", switch)
            assert "jordan" not in seen()
        conn.execute("UPDATE accounts SET owner = 'both' WHERE id = 'chk'")
        db.set_setting(conn, "claude_joint", "off")
        assert "jordan" not in seen()
        db.set_setting(conn, "claude_joint", "on")
        assert "jordan lee" in seen()
