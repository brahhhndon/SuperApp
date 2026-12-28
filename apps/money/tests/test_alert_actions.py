"""Acting on a Money item from the bell (2026-11-06: "How can I
approve the charges or dive deeper if there's actually an issue?"). Each item
that can be settled says how beside Open, and doing it ends the item."""

from __future__ import annotations

from datetime import date

import pytest

from apps.money import signals, sorting

from .conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 7)


def _stream(conn, account, **over):
    row = {"merchant_key": "m:netflix", "account_id": account, "name": "Netflix", "cadence": "monthly",
           "average": 15.49, "last_amount": 15.49, "first_date": "2026-09-01", "last_date": "2026-11-01",
           "next_date": "2026-12-01", "count": 3, "status": "early", "kind": "subscription", "answer": ""}
    row.update(over)
    cur = conn.execute("INSERT INTO recurring ({}) VALUES ({})".format(", ".join(row), ", ".join("?" * len(row))),
                       list(row.values()))
    conn.commit()
    return cur.lastrowid


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900, name="Amex")


def _ids(conn, prefix):
    return [i for i in signals.items(conn, TODAY) if i["id"].startswith("money:" + prefix)]


def test_a_new_subscription_is_kept_or_refused_from_the_bell(conn, card):
    sid = _stream(conn, card)
    [item] = _ids(conn, "maybe-sub")
    assert [a["label"] for a in item["actions"]] == ["Open", "Yes, it is", "No, it isn't"]
    # The bell posts the action's own id, so each one carries the item's.
    assert {a.get("id") for a in item["actions"][1:]} == {item["id"]}
    done = signals.act("money-sub-yes", item["id"], TODAY)
    assert done["answer"] == "yes"
    assert done["undo"] == {"of": "answer", "stream_id": sid, "before": ""}
    assert conn.execute("SELECT answer FROM recurring WHERE id = ?", (sid,)).fetchone()[0] == "yes"
    assert _ids(conn, "maybe-sub") == []

    other = _stream(conn, card, merchant_key="m:hulu", name="Hulu")
    [item] = _ids(conn, "maybe-sub")
    done = signals.act("money-sub-no", item["id"], TODAY)
    assert conn.execute("SELECT answer FROM recurring WHERE id = ?", (other,)).fetchone()[0] == "not_one"
    # The bell's Undo asks again.
    signals.undo(done["undo"])
    assert [i["id"] for i in _ids(conn, "maybe-sub")] == [item["id"]]


def test_a_price_rise_can_be_expected_and_stays_gone(conn, card):
    _stream(conn, card, status="established", answer="yes", previous_amount=15.49, last_amount=17.99,
            price_changed_on="2026-11-01")
    [item] = _ids(conn, "price-up")
    assert item["actions"][1] == {"label": "Expected", "op": "money-dismiss", "id": item["id"]}
    signals.act("money-dismiss", item["id"], TODAY)
    assert _ids(conn, "price-up") == []
    assert _ids(conn, "price-up") == []  # for good, not a snooze


def test_a_late_card_says_so_and_i_paid_it_ends_it(conn, card):
    conn.execute("INSERT INTO statements (account_id, issued, balance, due) VALUES (?,?,?,?)",
                 (card, "2026-10-10", 420.0, "2026-11-03"))
    conn.commit()
    [item] = _ids(conn, "card-due")
    assert item["title"] == "Amex was due Tue Nov 3"
    assert item["actions"][1] == {"label": "I paid it", "op": "money-dismiss", "id": item["id"]}
    signals.act("money-dismiss", item["id"], TODAY)
    assert _ids(conn, "card-due") == []


def _statement(conn, card, due, balance=420.0):
    conn.execute("DELETE FROM statements")
    conn.execute("INSERT INTO statements (account_id, issued, balance, due) VALUES (?,?,?,?)",
                 (card, "2026-10-10", balance, due))
    conn.commit()


@pytest.mark.parametrize("due,shown", [
    ("2026-10-23", False), ("2026-10-24", True),        # two weeks late, then it stops asking
    ("2026-11-09", True), ("2026-11-10", False),        # two days ahead, not three
])
def test_a_card_is_asked_about_from_two_days_before_to_two_weeks_after(conn, card, due, shown):
    _statement(conn, card, due)
    assert bool(_ids(conn, "card-due")) is shown


def test_a_card_paid_in_full_is_not_asked_about(conn, card):
    _statement(conn, card, "2026-11-08")
    paid, = insert(conn, plaid_tx(card, -420.0, "2026-11-01", merchant=None, name="PAYMENT"))
    conn.execute("UPDATE transactions SET kind = 'card_payment' WHERE id = ?", (paid,))
    conn.commit()
    assert _ids(conn, "card-due") == []

def test_a_card_paid_in_part_does_not_say_nothing_was_paid(conn, card):
    conn.execute("INSERT INTO statements (account_id, issued, balance, due) VALUES (?,?,?,?)",
                 (card, "2026-10-10", 420.0, "2026-11-08"))
    paid, = insert(conn, plaid_tx(card, -100.0, "2026-11-01", merchant=None, name="PAYMENT"))
    conn.execute("UPDATE transactions SET kind = 'card_payment' WHERE id = ?", (paid,))
    conn.commit()
    assert _ids(conn, "card-due")[0]["detail"] == "$320.00 left to pay, after $100.00 since the statement."


def test_a_fee_is_looked_over_and_a_double_charge_is_not_a_mistake(conn, card):
    fee, = insert(conn, plaid_tx(card, 39.0, "2026-11-05", merchant=None, name="LATE FEE",
                                 primary="BANK_FEES", detailed="BANK_FEES_LATE_PAYMENT"))
    [item] = _ids(conn, "fee")
    assert item["actions"][1] == {"label": "Looked over", "op": "money-looked", "id": item["id"]}
    assert signals.act("money-looked", item["id"], TODAY) == {"looked": 1}
    assert _ids(conn, "fee") == []

    insert(conn, plaid_tx(card, 84.0, "2026-11-05", merchant="Blue Bottle", tx_id="d1"),
           plaid_tx(card, 84.0, "2026-11-05", merchant="Blue Bottle", tx_id="d2"))
    sorting.sort_new(conn, ["d1", "d2"], claude=False)
    conn.commit()
    [item] = _ids(conn, "double")
    assert signals.act("money-looked", item["id"], TODAY) == {"looked": 2}
    assert _ids(conn, "double") == []


def test_a_charge_after_cancelling_can_be_still_active(conn, card):
    sid = _stream(conn, card, status="established", answer="cancelled", answered_at="2026-10-15T12:00:00Z")
    insert(conn, plaid_tx(card, 15.49, "2026-11-04", merchant="Netflix", tx_id="nf"))
    conn.execute("UPDATE transactions SET merchant_key = 'm:netflix' WHERE id = 'nf'")
    conn.commit()
    [item] = _ids(conn, "cancelled")
    assert item["id"] == "money:cancelled:{}:nf".format(sid)
    done = signals.act("money-still-active", item["id"], TODAY)
    assert conn.execute("SELECT answer FROM recurring WHERE id = ?", (sid,)).fetchone()[0] == "yes"
    assert _ids(conn, "cancelled") == []
    # Undo: "I cancelled it" again.
    signals.undo(done["undo"])
    assert conn.execute("SELECT answer FROM recurring WHERE id = ?", (sid,)).fetchone()[0] == "cancelled"


def test_pace_snoozes_for_a_week_then_comes_back(conn, card):
    conn.execute("UPDATE categories SET target = 100 WHERE id = 'eating_out'")
    ids = insert(conn, plaid_tx(card, 90.0, "2026-11-06", merchant="Blue Bottle"))
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    [item] = _ids(conn, "pace")
    assert item["id"] == "money:pace:2026-11:eating_out:near"
    signals.act("money-snooze", item["id"], TODAY)
    until = conn.execute("SELECT until FROM dismissed WHERE item_id = ?", (item["id"],)).fetchone()[0]
    assert until == "2026-11-14"
    assert _ids(conn, "pace") == []
    assert item["id"] in signals._dismissed(conn, date(2026, 11, 13))
    assert item["id"] not in signals._dismissed(conn, date(2026, 11, 14))


def test_an_op_the_item_doesnt_take_is_refused(conn, card):
    for op, item_id in [("money-dismiss", "money:double:a:b"), ("money-sub-yes", "money:price-up:1:2026-11-01"),
                        ("money-looked", "money:double:a"), ("money-unknown", "money:fee:a"),
                        ("money-looked", "dining:fee:a"), ("money-sub-yes", "money:maybe-sub:x"),
                        # Well formed, but nothing the bell raised.
                        ("money-sub-yes", "money:maybe-sub:999")]:
        with pytest.raises(ValueError):
            signals.act(op, item_id, TODAY)
    with pytest.raises(ValueError):
        signals.settle("money:card-due:amex:2026-10-10")


def test_an_item_the_bell_isnt_showing_is_refused(conn, card):
    """Review, Nov 7: a well-formed id named any purchase or stream, so a
    crafted POST could mark any purchase looked over or answer any stream."""
    quiet, = insert(conn, plaid_tx(card, 4.5, "2026-11-05", merchant="Blue Bottle"))
    sid = _stream(conn, card, status="established", answer="yes")
    for op, item_id in [("money-looked", "money:large:" + quiet), ("money-looked", "money:fee:" + quiet),
                        ("money-looked", "money:double:{}:{}".format(quiet, quiet)),
                        ("money-sub-no", "money:maybe-sub:{}".format(sid)),
                        ("money-together", "money:in-parts:{}".format(sid)),
                        ("money-dismiss", "money:audit:2026-11:deadbeef")]:
        with pytest.raises(ValueError):
            signals.act(op, item_id, TODAY)
    assert conn.execute("SELECT looked_at FROM transactions WHERE id = ?", (quiet,)).fetchone()[0] is None
    assert conn.execute("SELECT answer FROM recurring WHERE id = ?", (sid,)).fetchone()[0] == "yes"
    assert conn.execute("SELECT COUNT(*) FROM dismissed").fetchone()[0] == 0


def test_every_action_on_every_item_is_one_act_knows():
    """A button the server can't do would be a dead button: every op an item
    offers is in OPS for that item's kind."""
    import inspect
    import re

    source = inspect.getsource(signals)
    offered = set(re.findall(r'"op": "(money-[a-z-]+)"', source))
    assert offered and offered <= set(signals.OPS)


def test_the_partners_card_raises_nothing(conn):
    """Her card isn't his to pay: Overview's card checked this itself before
    it read the bell's list (owners.test.jsx), so the list checks it here."""
    ally = add_account(conn, add_login(conn, "Ally"), "kcard", "credit", "credit card", current=300,
                       name="Ally card", owner="partner", joint=1)
    conn.execute("INSERT INTO statements (account_id, issued, balance, due) VALUES (?,?,?,?)",
                 (ally, "2026-10-10", 300.0, "2026-11-08"))
    conn.commit()
    assert _ids(conn, "card-due") == []
