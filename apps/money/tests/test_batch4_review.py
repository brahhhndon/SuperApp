"""Fixes from the review of batch 4 (Nov 7): rent in parts on the linked
Venmo account, editing a stream from its sheet, net worth after a reconnect,
the bills calendar, Coming in, Date Night tags, and what the bell names and
lets you do."""

from __future__ import annotations

import json
from datetime import date

import pytest

from apps.money import db, recurring, signals, views

from .conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 7)


def _stream(conn, account, key, **over):
    row = {"merchant_key": key, "account_id": account, "direction": "out", "name": "Stream", "cadence": "monthly",
           "average": 15.49, "last_amount": 15.49, "first_date": "2026-09-01", "last_date": "2026-11-01",
           "next_date": "2026-12-01", "count": 3, "status": "established", "kind": "subscription", "answer": "yes",
           "source": "you"}
    row.update(over)
    cur = conn.execute("INSERT INTO recurring ({}) VALUES ({})".format(", ".join(row), ", ".join("?" * len(row))),
                       list(row.values()))
    conn.commit()
    return cur.lastrowid


def _rent(conn):
    """Rent to the partner as Venmo's own account shows it: $1,400 and $1,100 on
    the 1st, each line naming only her, so the key is "n:jordan lee"."""
    venmo = add_account(conn, add_login(conn, "Venmo - Personal"), "venmo", "depository", "checking", current=50,
                        name="Venmo")
    sid = _stream(conn, venmo, "n:jordan lee", name="Jordan Lee", average=2500, last_amount=2500,
                  kind="bill", together=1, parts=2)
    rows = []
    for m in ("09", "10", "11"):
        rows += [plaid_tx(venmo, 1400.0, "2026-{}-01".format(m), merchant=None, name="Jordan Lee", tx_id="a" + m),
                 plaid_tx(venmo, 1100.0, "2026-{}-01".format(m), merchant=None, name="Jordan Lee", tx_id="b" + m)]
    insert(conn, *rows)
    return venmo, sid


# 1. /with-partner

def test_with_partner_finds_the_rent_on_the_linked_venmo_account(conn):
    venmo, sid = _rent(conn)
    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900)
    _stream(conn, card, "e:ent-con-edison", name="Con Edison", kind="bill", average=90, last_amount=90)
    [rent] = views.with_partner(conn, "2026-11", TODAY)["owed"]
    assert (rent["id"], rent["amount"], rent["paid"], rent["payments"], rent["settled"]) == (sid, 2500.0, 2500.0, 2, True)


def test_with_partner_halves_only_shared_purchases_that_arent_on_her_own_account(conn):
    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900)
    hers = add_account(conn, add_login(conn, "Ally"), "kchk", current=900, owner="partner", joint=1)
    insert(conn, plaid_tx(card, 80.0, "2026-11-04", merchant="Trader Joe's", tx_id="g1"),
           plaid_tx(hers, 40.0, "2026-11-05", merchant="Whole Foods", tx_id="g2"))
    conn.execute("UPDATE transactions SET shared = 1")
    db.set_setting(conn, "split_shared", "on")
    conn.commit()
    shared = views.with_partner(conn, "2026-11", TODAY)["shared"]
    assert (shared["total"], shared["count"], shared["half"]) == (120.0, 2, 40.0)


# 2. Editing a stream from its sheet

def test_a_stream_in_parts_can_be_edited_and_its_range_is_the_wholes(conn):
    venmo, sid = _rent(conn)
    recurring.edit_with_undo(conn, sid, "monthly", "subscription", TODAY)
    row = conn.execute("SELECT * FROM recurring WHERE id = ?", (sid,)).fetchone()
    assert (row["kind"], row["together"], row["last_amount"], row["amount_min"]) == ("subscription", 1, 2500, None)
    # A range around the whole holds; one around a part does not.
    recurring.edit_with_undo(conn, sid, "monthly", "bill", TODAY, 2450, 2550)
    assert conn.execute("SELECT amount_min, amount_max FROM recurring WHERE id = ?", (sid,)).fetchone()[:] == (2450, 2550)
    with pytest.raises(ValueError, match="outside that range"):
        recurring.edit_with_undo(conn, sid, "monthly", "bill", TODAY, 1050, 1150)


def test_editing_a_utility_without_a_range_keeps_it_variable(conn):
    card = add_account(conn, add_login(conn), "chk")
    insert(conn, *[plaid_tx(card, amt, day, merchant="Con Edison", primary="RENT_AND_UTILITIES",
                            detailed="RENT_AND_UTILITIES_GAS_AND_ELECTRICITY")
                   for day, amt in (("2026-09-10", 80.0), ("2026-10-10", 140.0), ("2026-11-05", 95.0))])
    sid = _stream(conn, card, "e:ent-con-edison", kind="bill", average=105, last_amount=95, variable=1,
                  first_date="2026-09-10", last_date="2026-11-05", next_date="2026-12-05")
    recurring.edit_with_undo(conn, sid, "monthly", "subscription", TODAY)
    row = conn.execute("SELECT * FROM recurring WHERE id = ?", (sid,)).fetchone()
    assert (row["kind"], row["variable"], row["count"], row["amount_min"]) == ("subscription", 1, 3, None)


# 3. Net worth over time

def test_net_worth_history_leaves_out_a_removed_logins_account(conn):
    old = add_login(conn, "Old Bank")
    add_account(conn, old, "old-chk", current=5000)
    new = add_login(conn, "New Bank")
    add_account(conn, new, "new-chk", current=5000)
    conn.execute("INSERT INTO balances (account_id, day, current) VALUES ('old-chk', '2026-11-01', 5000)")
    conn.execute("INSERT INTO balances (account_id, day, current) VALUES ('new-chk', '2026-11-05', 5000)")
    conn.execute("UPDATE logins SET status = 'removed' WHERE id = ?", (old,))
    conn.commit()
    days = views.net_worth_history(conn, None, TODAY)["days"]
    assert [(d["day"], d["total"]) for d in days] == [("2026-11-05", 5000.0)]
    assert [(d["day"], d["total"]) for d in views.net_worth(conn)["history"]] == [("2026-11-05", 5000.0)]


# 4. Rent in parts on the calendar and the sheet

def test_rent_in_parts_is_paid_on_the_calendar_and_one_price_on_its_sheet(conn):
    venmo, sid = _rent(conn)
    items = [i for i in views.bills_calendar(conn, "2026-11", TODAY)["items"] if i["id"] == sid]
    assert [(i["date"], i["amount"], i["state"]) for i in items] == [("2026-11-01", 2500.0, "paid")]
    detail = views.stream_detail(conn, sid)
    assert detail["prices"] == [{"date": "2026-09-01", "amount": 2500.0}]
    assert len(detail["charges"]) == 6 and detail["total"] == 7500.0


# 5. The calendar steps from the next date, not the first

def test_the_calendar_steps_on_from_the_next_date(conn):
    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900)
    # Billed on the 31st: from its first date, Feb 28 pulled every later month to the 28th.
    _stream(conn, card, "e:ent-gym", name="Gym", first_date="2026-01-31", last_date="2026-10-31",
            next_date="2026-11-30")
    # A charge that came on the 3rd, before a sync moved its next date on: shown paid once.
    insert(conn, plaid_tx(card, 15.49, "2026-10-01", merchant="Netflix"),
           plaid_tx(card, 15.49, "2026-11-03", merchant="Netflix"))
    _stream(conn, card, "e:ent-netflix", name="Netflix", first_date="2026-10-01", last_date="2026-10-01",
            next_date="2026-11-01")
    # Weekly, nothing since Oct 27: Nov 3 is late (past its 2-day window), then upcoming weeks.
    _stream(conn, card, "e:ent-cleaner", name="Cleaner", cadence="weekly", first_date="2026-08-04",
            last_date="2026-10-27", next_date="2026-11-03", kind="bill")
    got = [(i["name"], i["date"], i["state"]) for i in views.bills_calendar(conn, "2026-11", TODAY)["items"]]
    assert ("Gym", "2026-11-30", "upcoming") in got and ("Gym", "2026-11-28", "upcoming") not in got
    assert [g for g in got if g[0] == "Netflix"] == [("Netflix", "2026-11-03", "paid")]
    assert [g for g in got if g[0] == "Cleaner"] == [("Cleaner", "2026-11-03", "late"), ("Cleaner", "2026-11-10", "upcoming"),
                                                    ("Cleaner", "2026-11-17", "upcoming"), ("Cleaner", "2026-11-24", "upcoming")]


# 6 and 13. Coming in is income, and only his

def test_coming_in_is_only_income_on_his_accounts(conn):
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", current=5000)
    hers = add_account(conn, add_login(conn, "Ally"), "kchk", current=900, owner="partner", joint=1)
    pay = _stream(conn, chk, "e:ent-acme", direction="in", name="Acme Payroll", kind="income", cadence="biweekly",
                  average=-3450, last_amount=-3450, next_date="2026-11-13", last_date="2026-10-30")
    _stream(conn, chk, "n:from savings", direction="in", name="From savings", kind="transfer",
            average=-500, last_amount=-500, next_date="2026-11-20")
    _stream(conn, hers, "e:ent-her-job", direction="in", name="Her pay", kind="income",
            average=-2000, last_amount=-2000, next_date="2026-11-15")
    _stream(conn, hers, "e:ent-her-gym", name="Her gym", next_date="2026-11-12")
    assert [s["id"] for s in views.income_streams(conn)] == [pay]
    names = {i["name"] for i in views.bills_calendar(conn, "2026-11", TODAY)["items"]}
    assert names == {"Acme Payroll"}


# 12. Date Night tags

def test_date_night_is_only_a_dining_plans_link_on_a_purchase_that_isnt_private(conn):
    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900)
    insert(conn, plaid_tx(card, 120.0, "2026-11-04", merchant="Lilia", tx_id="dn"),
           plaid_tx(card, 300.0, "2026-11-04", merchant="Delta", tx_id="tr"),
           plaid_tx(card, 90.0, "2026-11-05", merchant="Catbird", tx_id="pv"))
    conn.executemany("INSERT INTO plan_links (plan_key, transaction_id) VALUES (?, ?)",
                     [("dining:7", "dn"), ("trip:3", "tr"), ("dining:8", "pv")])
    conn.execute("UPDATE transactions SET private = 1 WHERE id = 'pv'")
    conn.commit()
    got = {r["id"]: r["date_night"] for r in conn.execute(views.TX_SELECT + "WHERE t.id IN ('dn', 'tr', 'pv')")}
    assert got == {"dn": 1, "tr": 0, "pv": 0}


# 7. Open covers the posted days

def test_open_runs_from_the_earliest_day_to_the_latest_posted_one(conn):
    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900)
    insert(conn, plaid_tx(card, 84.0, "2026-11-02", merchant="Blue Bottle", tx_id="d1"),
           plaid_tx(card, 84.0, "2026-11-01", merchant="Blue Bottle", tx_id="d2"))
    conn.execute("UPDATE transactions SET authorized_date = '2026-10-31'")
    conn.commit()
    [item] = [i for i in signals.items(conn, TODAY) if i["id"].startswith("money:double:")]
    href = item["actions"][0]["href"]
    assert "from=2026-10-31" in href and "to=2026-11-02" in href


# 14. One double charge item per charge

def test_pairs_that_link_two_groups_make_one_item(conn):
    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900)
    # x0 and x3 pair, x1 and x2 pair, then x2 and x3 link the two.
    insert(conn, *[plaid_tx(card, 3.0, "2026-11-05", merchant="Uber", tx_id="x{}".format(i),
                            authorized_datetime="2026-11-05T14:{}:00Z".format(m))
                   for i, m in enumerate(("00", "30", "20", "10"))])
    found = [i for i in signals.items(conn, TODAY) if i["id"].startswith("money:double:")]
    assert [(i["id"], i["title"]) for i in found] == [("money:double:x0:x1:x2:x3", "Uber 4 times?")]


def test_a_dismissed_audit_finding_stays_dismissed_when_the_findings_move(conn):
    def audit(*titles):
        conn.execute("INSERT OR REPLACE INTO money_audits (month, created_at, findings) VALUES (?,?,?)",
                     ("2026-11", "2026-11-01T00:00:00Z", json.dumps([{"title": t, "why": ""} for t in titles])))
        conn.commit()

    audit("Hulu and Netflix overlap", "Peloton is unused")
    second = [i for i in signals.items(conn, TODAY) if i["title"] == "Subscriptions: Peloton is unused"][0]
    assert second["id"] == "money:audit:2026-11:" + signals.audit_key("Peloton is unused")
    signals.act("money-dismiss", second["id"], TODAY)
    audit("Peloton is unused", "Spotify went up")          # re-run: the order moved
    titles = [i["title"] for i in signals.items(conn, TODAY) if i["id"].startswith("money:audit:")]
    assert titles == ["Subscriptions: Spotify went up"]


# 15. Needs you never names a payee

def test_the_bell_never_names_someone_paid_by_app(conn):
    venmo = add_account(conn, add_login(conn, "Venmo - Personal"), "venmo", current=50, name="Venmo")
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", current=5000, name="Checking")
    insert(conn, plaid_tx(venmo, 50.0, "2026-11-05", merchant=None, name="Jordan Lee", tx_id="v1"),
           plaid_tx(venmo, 50.0, "2026-11-05", merchant=None, name="Jordan Lee", tx_id="v2"),
           plaid_tx(venmo, 650.0, "2026-11-06", merchant=None, name="Jordan Lee", tx_id="v3"),
           plaid_tx(chk, 900.0, "2026-11-06", merchant=None, name="Zelle payment to Jordan Lee", tx_id="z1"))
    got = signals.items(conn, TODAY)
    said = json.dumps(got)
    assert "Jordan" not in said and "jordan" not in said
    titles = {i["title"] for i in got}
    assert "A payment on Venmo twice?" in titles
    assert "A payment on Checking: $900.00" in titles
    for i in got:
        href = i["actions"][0]["href"]
        if "#activity" in href:
            assert "account=" in href and "shop=" not in href


# Coming up has the bills a card pays (usability review, Dec 27)

def test_coming_up_has_card_bills_by_their_card_and_leaves_safe_to_spend_alone(conn):
    login = add_login(conn)
    chk = add_account(conn, login, "chk", "depository", "checking", current=3000, name="Everyday")
    card = add_account(conn, login, "amex", "credit", "credit card", current=900, name="Contoso Card")
    before = views.overview(conn, TODAY)["safe"]
    due = {"next_date": "2026-11-12", "last_date": "2026-10-12", "kind": "bill"}
    _stream(conn, card, "e:net", name="Internet", average=60, last_amount=60, **due)
    _stream(conn, card, "e:phone", name="Phone", average=82, last_amount=95, variable=1, **due)
    _stream(conn, card, "e:new", name="Not sure yet", status="early", **due)
    # From checking, and not settled yet: `leaving` leaves it out, so Coming up does too.
    _stream(conn, chk, "e:power", name="Power", status="early", **due)
    got = views.overview(conn, TODAY)
    assert [(c["name"], c["amount"], c["variable"], c["account"], c["on_card"]) for c in got["coming"]
            if c["source"] == "recurring"] == [
        ("Internet", 60, False, "Contoso Card", True), ("Phone", 82, True, "Contoso Card", True)]
    assert got["safe"] == before
