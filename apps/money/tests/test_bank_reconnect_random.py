"""Banks connected again, at random (relink.py): however the history comes back, each purchase is in once,
what was decided about it is still on it, and a private one is still private.

Dec 24: the written cases passed while one reconnect in sixty doubled a purchase. A charge still pending
at the disconnect was taken for the next one at the same shop, and saying "another purchase" to a
question about the wrong one left the right one in twice.

Jan 1, 2027: at Plaid's own test bank the older purchases doubled. It calls the history complete with only
the last 30 days in, and sends the rest with a later sync. `early` answers that way.
"""

from __future__ import annotations

import random
from collections import Counter
from datetime import date, timedelta

import pytest

from apps.money import relink, sync
from apps.money.tests.conftest import add_login, plaid_account, plaid_tx

FIRST = date.today() - timedelta(days=60)
SHOPS = [("Blue Bottle", 5.5), ("Corner Books", 40.0), ("Lumen Studio", 90.0), ("Deli", 12.0)]
BANK = {"institution_id": "ins_9", "name": "Coastal"}


def purchase(rng, n, day):
    """What was really bought. The last days' were pending at the disconnect: they post later, some with a tip."""
    shop, price = rng.choice(SHOPS)
    pending = 27 <= day <= 30 and n < 100
    return {"n": n, "shop": shop, "amount": price + rng.choice([0, 0, 1, 3.25]), "day": FIRST + timedelta(days=day),
            "pending": pending, "later": rng.randint(0, 3) if pending else 0,
            "tip": rng.choice([0, 0, .2]) if pending else 0, "undated": rng.random() < .2}


def sent(item, p, pending=False):
    """The bank's row for it: before it posts, or as it is now. Some banks leave out the day it was made."""
    amount = p["amount"] if pending else round(p["amount"] * (1 + p["tip"]), 2)
    posted = p["day"] if pending else p["day"] + timedelta(days=p["later"])
    row = plaid_tx(item + "-chk", amount, posted.isoformat(), merchant=p["shop"],
                   tx_id="{}-{}".format(item, p["n"]), pending=pending)
    return dict(row, authorized_date=None if p["undated"] else p["day"].isoformat())


def accounts(item):
    return [plaid_account(item + "-chk", "depository", "checking", 100, 100, name="Everyday", mask="1234")]


class Plaid:
    def __init__(self, item, parts, early=False):
        self.item, self.parts, self.early = item, parts, early

    def signed_in(self, _token):
        return {}

    def transactions_sync(self, _token, cursor):
        at = int(cursor or 0)
        last = self.early or at == len(self.parts) - 1
        return {"added": self.parts[at], "modified": [], "removed": [], "accounts": accounts(self.item),
                "next_cursor": str(at + 1), "status": "{}_UPDATE_COMPLETE".format("HISTORICAL" if last else "INITIAL")}


def number(plaid_id):
    return int(plaid_id.rsplit("-", 1)[1])


@pytest.mark.parametrize("early", [False, True])
@pytest.mark.parametrize("seed", range(60))
def test_every_purchase_is_in_once_with_what_was_decided(conn, seed, early):
    rng = random.Random(seed)
    bought = [purchase(rng, n, rng.randint(0, 30)) for n in range(rng.randint(4, 18))]
    login = add_login(conn, "Coastal", item_id="old", token="access-old")
    conn.execute("UPDATE logins SET institution_id = 'ins_9' WHERE id = ?", (login,))

    def row():
        return conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone()

    assert sync.sync_transactions(conn, row(), Plaid("old", [[sent("old", p, p["pending"]) for p in bought]]))["ok"]
    secret = rng.choice(bought)["n"]
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Gift', private_source = 'you' WHERE id = ?",
                 ("old-{}".format(secret),))
    conn.executemany("UPDATE transactions SET note = ? WHERE id = ?", [(str(p["n"]), "old-{}".format(p["n"])) for p in bought])
    conn.execute("UPDATE logins SET status = 'removed', token = X'' WHERE id = ?", (login,))
    conn.commit()

    bought += [purchase(rng, 100 + n, rng.randint(30, 34)) for n in range(rng.randint(0, 5))]
    found = relink.plan(conn, BANK, accounts("new"), "me", "new")
    assert found.action == "adopt"
    relink.adopt(conn, found, {"item_id": "new", "access_token": "access-new"}, BANK, "bank", accounts("new"))
    conn.commit()

    truth = {p["n"]: (p["shop"], p["amount"], p["day"]) for p in bought}
    rows = [sent("new", p) for p in bought]
    rng.shuffle(rows)
    if early:
        rows.sort(key=lambda t: t["date"], reverse=True)
    a, b = sorted(rng.randint(0, len(rows)) for _ in range(2))
    parts = [rows[:a], [], rows[a:b], rows[b:]] if early else [rows[:a], rows[a:b], rows[b:]]
    bank, at_once = Plaid("new", parts, early), rng.random() < .3

    def answer_all():
        while True:
            held = conn.execute("SELECT * FROM relink_held LIMIT 1").fetchone()
            if held is None:
                return
            relink.answer(conn, login, held["id"], truth[number(held["plaid_id"])] == truth[number(held["transaction_id"])])
            conn.commit()

    for _ in bank.parts:
        assert sync.sync_transactions(conn, row(), bank)["ok"]
        if at_once:
            answer_all()
    answer_all()

    theirs = {r["transaction_id"]: r["plaid_id"] for r in conn.execute("SELECT * FROM plaid_transactions")}
    here = [(truth[number(theirs.get(r["id"], r["id"]))], r) for r in conn.execute(
        "SELECT * FROM transactions WHERE removed = 0")]
    assert Counter(what for what, _ in here) == Counter(truth.values())
    assert all(truth[int(r["note"])] == what for what, r in here if r["note"])
    assert any(r["private"] for what, r in here if what == truth[secret])
    assert conn.execute("SELECT COUNT(*) FROM relink_waiting").fetchone()[0] == 0
