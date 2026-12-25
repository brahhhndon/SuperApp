"""What Money's items say on a lock screen (roadmap X4; server/needs_push.py).

Real items from signals.py, over a world with a private purchase and named
shops and cards, turned into the push that would leave for the phone: no
shop, no card's name, no amount, and the private purchase raises nothing
(P1). A payee is covered by server/tests/test_needs_push.py, where every
kind is given a title naming one.
"""

from __future__ import annotations

import json
from datetime import date

from apps.money import signals, sorting
from core import push
from server import needs_push

from .conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 7)
SECRETS = ("catbird", "blue bottle", "bluebottle", "amex", "coastal", "$", "84.00", "900", "420")


def test_the_lock_screen_names_nothing(conn):
    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900, name="Amex")
    add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", current=4000, available=4000,
                name="Coastal checking")
    conn.execute("INSERT INTO statements (account_id, issued, balance, due) VALUES (?,?,?,?)",
                 (card, "2026-10-12", 420.0, "2026-11-08"))
    ids = insert(conn,
                 plaid_tx(card, 84.0, "2026-11-05", merchant="Blue Bottle", tx_id="d1"),
                 plaid_tx(card, 84.0, "2026-11-05", merchant="Blue Bottle", tx_id="d2"),
                 plaid_tx(card, 39.0, "2026-11-05", merchant=None, name="LATE FEE", tx_id="fee",
                          primary="BANK_FEES", detailed="BANK_FEES_LATE_PAYMENT"),
                 # A first purchase this large is an item, unless it is private.
                 plaid_tx(card, 900.0, "2026-11-06", merchant="Catbird", tx_id="secret",
                          primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"),
                 plaid_tx(card, 900.0, "2026-11-06", merchant="Catbird", tx_id="secret2",
                          primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Christmas present' WHERE merchant_name = 'Catbird'")
    conn.commit()

    items = signals.items(conn, TODAY)
    kinds = {i["id"].split(":")[1] for i in items}
    assert {"card-due", "double", "fee"} <= kinds, kinds
    assert not any("secret" in i["id"] for i in items), "a private purchase raised an item"
    for one in items:
        assert needs_push.group_of(one), one["id"]
        msg = needs_push.message([one], TODAY)
        payload = push.message(msg["title"], msg["body"], url=msg["url"], tag=msg["tag"],
                               origin="https://app.example", badge=2).lower()
        for secret in SECRETS:
            assert secret not in payload, "{} put {!r} on the lock screen".format(one["id"], secret)
        assert json.loads(payload)["notification"]["navigate"].startswith("https://app.example/")
    card_item = next(i for i in items if i["id"].startswith("money:card-due:"))
    assert needs_push.words(card_item, TODAY) == "Card payment due tomorrow"
