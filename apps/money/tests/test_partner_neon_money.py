"""Partner holes from the Neon review (Nov 22): findings 3, 4 and 6.

  3. GET /overview listed every connection, his and Coinbase with their error text, where
     GET /status lists her own only (review Nov 15, F7).
  4. "Count it as a bill"'s Undo put back the rule's privacy from what the screen sent, so her
     Undo could make an ordinary shop private (only he, with Face ID, makes a shop private); and
     "Count it as a bill" said 400 for a private shop's hidden stream that is not a payment by
     app, where any other hidden stream or none is 404.
  6. GET /rules counted his private purchases in an ordinary rule's `covers`, where the shop's
     own sheet leaves them out for her: the difference was how many there were.
"""

from __future__ import annotations

import pytest

from apps.money import shops
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from apps.money.tests.test_p2p_bills import _stream, client, world  # noqa: F401  (fixtures)
from core import access


@pytest.fixture
def partner():
    token = access.set_viewer(access.PARTNER)
    yield
    access.reset_viewer(token)


def test_her_overview_lists_only_her_own_connections(client, partner, conn, world):  # noqa: F811
    hers = add_login(conn, "Her credit union")
    conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (hers,))
    coinbase = add_login(conn, "Coinbase")
    conn.execute("UPDATE logins SET source = 'coinbase', status = 'error', status_detail = 'his wallet error text' "
                 "WHERE id = ?", (coinbase,))
    conn.commit()
    logins = client.get("/api/money/overview?today=2026-11-25").json()["logins"]
    assert [l["id"] for l in logins] == [hers]


def test_his_overview_still_lists_every_connection(client, conn, world):  # noqa: F811
    n = conn.execute("SELECT COUNT(*) FROM logins WHERE status != 'removed'").fetchone()[0]
    assert len(client.get("/api/money/overview?today=2026-11-25").json()["logins"]) == n


def test_her_bill_undo_never_makes_a_shop_private(client, partner, conn, world):  # noqa: F811
    sid = _stream(conn)["id"]
    r = client.post("/api/money/recurring/{}/bill".format(sid), json={"category": "rent"})
    assert r.status_code == 200, r.text
    undo = dict(r.json()["undo"], rule={"label": "x", "category": "bills", "private": 1, "private_label": "locked"})
    client.post("/api/money/recurring/{}/bill/undo".format(sid), json=undo)
    rule = conn.execute("SELECT private, private_label FROM rules WHERE merchant_key = 'p:zelle:jordan lee'").fetchone()
    assert rule is not None and (rule["private"], rule["private_label"]) == (0, "")


def test_a_hidden_stream_that_is_no_payment_by_app_is_404_like_none(client, partner, conn, world):  # noqa: F811
    ids = insert(conn, *[plaid_tx(world["card"], 15.49, "2026-{:02d}-07".format(m), merchant="Netflix",
                                  primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")
                         for m in (8, 9, 10, 11)])
    from apps.money import recurring, sorting
    from datetime import date
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, date(2026, 11, 25))
    netflix = conn.execute("SELECT id, merchant_key FROM recurring WHERE name = 'Netflix'").fetchone()
    conn.execute("INSERT INTO private_shops (merchant_key) VALUES (?)", (netflix["merchant_key"],))
    conn.commit()
    assert client.post("/api/money/recurring/{}/bill".format(netflix["id"]), json={}).status_code == 404
    assert client.post("/api/money/recurring/424242/bill", json={}).status_code == 404


def test_her_rules_do_not_count_his_private_purchases(client, partner, conn):  # noqa: F811
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", name="Basic")
    ids = insert(conn, plaid_tx(chk, 15.0, "2026-10-15", merchant="Catbird", name="CATBIRD"),
                 plaid_tx(chk, 16.0, "2026-10-16", merchant="Catbird", name="CATBIRD"),
                 plaid_tx(chk, 777.31, "2026-10-17", merchant="Catbird", name="CATBIRD"))
    key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (ids[0],)).fetchone()[0]
    conn.execute("INSERT INTO rules (merchant_key, label, category) VALUES (?, 'Catbird', 'shopping')", (key,))
    conn.execute("UPDATE transactions SET kind = 'spend', category = 'shopping', category_source = 'rule', "
                 "category_reason = ? WHERE id IN (?, ?, ?)", (shops.SHOP_REASONS[0], *ids))
    conn.execute("UPDATE transactions SET private = 1, private_label = 'a surprise', private_source = 'you' "
                 "WHERE id = ?", (ids[2],))
    conn.commit()
    [rule] = [r for r in client.get("/api/money/rules").json()["items"] if r["label"] == "Catbird"]
    assert rule["covers"] == 2
