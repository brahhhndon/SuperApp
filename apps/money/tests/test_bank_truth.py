"""A bank connected again, one never ended at Plaid, and an account two people linked (relink.py, Dec 24).

Everything goes through the routes and a sync, against a stand-in for Plaid that keeps its own ids:
each sign-in gets new ones for the same accounts and purchases, as Plaid does.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import plaid, relink, store, sync, views
from apps.money.routes import api_router
from apps.money.tests.conftest import plaid_account, plaid_tx
from core import access

BANK = {"institution_id": "ins_9", "name": "Coastal"}
DAY = date.today() - timedelta(days=20)


def day(n):
    return (DAY + timedelta(days=n)).isoformat()


class Bank:
    """Plaid, for one bank: `accounts` and `rows` are what the bank has; each sign-in renames them."""

    def __init__(self):
        self.accounts = [("chk", "depository", "checking", 1000.0, "1234")]
        self.rows = [("Corner Books", 40.0, 1), ("Blue Bottle", 5.5, 2), ("Blue Bottle", 5.5, 2), ("Lumen Studio", 90.0, 3)]
        self.live, self.calls, self.fail = {}, [], {}
        self.status = "HISTORICAL_UPDATE_COMPLETE"
        self.n = 0
        self.added = None           # what a sync sends, when a test says it itself

    def ids(self, token):
        return self.live[token]

    def shared(self, item="link"):
        return [dict(plaid_account("{}-{}".format(item, a), t, s, bal, bal, name="Everyday " + a, mask=mask))
                for a, t, s, bal, mask in self.accounts]

    def link(self):
        """What Plaid's window hands the page."""
        return [{"id": a["account_id"], "name": a["name"], "mask": a["mask"], "type": a["type"],
                 "subtype": a["subtype"]} for a in self.shared()]

    def handle(self, request):
        import json
        path, body = request.url.path, json.loads(request.content)
        self.calls.append(path)
        if path in self.fail:
            code, status = self.fail[path]
            return httpx.Response(status, json={"error_code": code, "error_message": "no", "error_type": "API_ERROR"})
        if path == "/item/public_token/exchange":
            token = "access-" + body["public_token"]
            self.live.setdefault(token, "item-" + body["public_token"])
            return httpx.Response(200, json={"access_token": token, "item_id": self.live[token]})
        item = self.live.get(body["access_token"])
        if item is None:
            return httpx.Response(400, json={"error_code": "ITEM_NOT_FOUND", "error_message": "gone"})
        if path == "/item/remove":
            del self.live[body["access_token"]]
            return httpx.Response(200, json={})
        if path == "/transactions/sync":
            added = [] if body.get("cursor") else [
                plaid_tx("{}-{}".format(item, r[3] if len(r) > 3 else "chk"), r[1], day(r[2]), merchant=r[0],
                         tx_id="{}-t{}".format(item, i)) for i, r in enumerate(self.rows)]
            added = added if self.added is None else self.added
            return httpx.Response(200, json={"added": added, "modified": [], "removed": [], "has_more": False,
                                             "accounts": self.shared(item), "next_cursor": "c1",
                                             "transactions_update_status": self.status})
        if path == "/accounts/get":
            return httpx.Response(200, json={"accounts": self.shared(item)})
        return httpx.Response(200, json={"item": {"error": None}})


@pytest.fixture
def bank(monkeypatch):
    b = Bank()
    for k, v in (("PLAID_CLIENT_ID", "cid"), ("PLAID_SECRET", "secret"), ("PLAID_ENV", "sandbox")):
        monkeypatch.setenv(k, v)
    real = plaid.Client.__init__
    monkeypatch.setattr(plaid.Client, "__init__", lambda self, config=None, transport=None: real(
        self, config, transport=httpx.MockTransport(b.handle)))
    monkeypatch.setattr("apps.money.routes._first_sync", lambda: None)
    return b


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def as_partner():
    class Her:
        def __enter__(self):
            self.token = access.set_viewer(access.PARTNER)

        def __exit__(self, *_):
            access.reset_viewer(self.token)
    return Her


def connect(client, bank, token, **more):
    return client.post("/api/money/link/exchange", json=dict(
        {"public_token": token, "kind": "bank", "institution": BANK, "accounts": bank.link()}, **more))


def read():
    out = sync.run_all("transactions")
    assert out["ok"], out


def counted(conn):
    return [(r["merchant_name"], r["amount"]) for r in conn.execute(
        "SELECT merchant_name, amount FROM transactions WHERE removed = 0 ORDER BY date, rowid")]


def linked(client, bank, conn, token="one"):
    assert connect(client, bank, token).json()["ok"]
    read()
    login = conn.execute("SELECT id FROM logins WHERE item_id = ?", ("item-" + token,)).fetchone()[0]
    return login


# ── Connected again ───────────────────────────────────────────────────────────

def test_a_bank_connected_again_keeps_one_history_and_every_decision(client, bank, conn):
    login = linked(client, bank, conn)
    ids = {r["merchant_name"]: r["id"] for r in conn.execute("SELECT id, merchant_name FROM transactions")}
    books, secret = ids["Corner Books"], ids["Lumen Studio"]
    assert client.patch("/api/money/transactions/" + books, json={"category": "gifts", "note": "For Ada"}).status_code == 200
    assert client.put("/api/money/transactions/{}/tags".format(books), json={"names": ["Ada"]}).status_code == 200
    assert client.post("/api/money/transactions/{}/private".format(secret), json={"label": "Gift"}).status_code == 200
    account = conn.execute("SELECT id FROM accounts").fetchone()[0]
    conn.execute("UPDATE accounts SET owner = 'both' WHERE id = ?", (account,))
    conn.execute("INSERT INTO balances (account_id, day, current) VALUES (?, '2026-01-01', 800)", (account,))
    conn.commit()
    before = counted(conn)

    assert client.delete("/api/money/logins/{}".format(login)).json()["plaid"] == "ended"
    r = connect(client, bank, "two")
    assert r.status_code == 200 and r.json()["login_id"] == login and "carry on" in r.json()["message"]
    read()
    read()

    assert counted(conn) == before
    row = conn.execute("SELECT * FROM transactions WHERE id = ?", (books,)).fetchone()
    assert (row["category"], row["note"], row["removed"]) == ("gifts", "For Ada", 0)
    assert conn.execute("SELECT COUNT(*) FROM transaction_tags WHERE transaction_id = ?", (books,)).fetchone()[0] == 1
    assert conn.execute("SELECT private, private_label FROM transactions WHERE id = ?", (secret,)).fetchone()[:] == (1, "Gift")
    got = conn.execute("SELECT id, owner, hidden FROM accounts").fetchall()
    assert [tuple(a) for a in got] == [(account, "both", 0)]
    assert conn.execute("SELECT current FROM balances WHERE day = '2026-01-01'").fetchone()[0] == 800
    # What the bank sends next under its new ids lands on ours.
    assert list(bank.live) == ["access-two"]


def test_older_purchases_that_come_days_after_plaid_says_complete_are_not_stored_again(client, bank, conn):
    """Plaid's own test bank, Jan 1, 2027: "complete" with the last 30 days in, the rest later, in pieces."""
    books = ("Corner Books", 40.0)
    everything = [("Blue Bottle", 5.5, 19), ("Lumen Studio", 90.0, 18), books + (1,), books + (1,), books + (-40,),
                  ("Blue Bottle", 5.5, -41), ("Deli", 12.0, -80)]
    bank.rows = list(everything)
    login = linked(client, bank, conn)
    conn.execute("UPDATE transactions SET note = id")
    conn.commit()
    client.delete("/api/money/logins/{}".format(login))
    assert connect(client, bank, "two").json()["ok"]

    def sends(rows):
        bank.added = [plaid_tx("item-two-chk", r[1], day(r[2]), merchant=r[0], tx_id="item-two-{}".format(n))
                      for n, r in rows]
        read()

    numbered = list(enumerate(everything))
    sends(numbered[:2])
    sends([])
    assert relink.matching(conn.execute("SELECT * FROM logins").fetchone())
    conn.execute("UPDATE logins SET relinked = json_set(relinked, '$.at', '2026-01-01T00:00:00Z')")     # long ago
    conn.commit()
    # A third book the same day, for the same amount, was really bought after he disconnected.
    sends(numbered[2:4] + [(99, books + (1,))])
    sends([])
    sends(numbered[4:])

    assert sorted(counted(conn)) == sorted([r[:2] for r in everything] + [books])
    assert conn.execute("SELECT COUNT(*) FROM transactions WHERE removed = 0 AND note = id").fetchone()[0] == len(everything)
    assert conn.execute("SELECT COUNT(*) FROM relink_held").fetchone()[0] == 0
    assert not relink.matching(conn.execute("SELECT * FROM logins").fetchone())


def test_a_charge_that_never_posted_goes_once_the_bank_has_sent_its_days(client, bank, conn):
    bank.rows = [("Blue Bottle", 5.5, 19), ("Hotel hold", 200.0, 18), ("Lumen Studio", 90.0, 10),
                 ("Garage hold", 50.0, 5), ("Deli", 12.0, -3)]
    login = linked(client, bank, conn)
    conn.execute("UPDATE transactions SET pending = 1 WHERE merchant_name LIKE '%hold'")
    conn.commit()
    client.delete("/api/money/logins/{}".format(login))
    connect(client, bank, "two")

    def sends(*rows):
        bank.added = [plaid_tx("item-two-chk", r[1], day(r[2]), merchant=r[0], tx_id="item-two-" + r[0]) for r in rows]
        read()

    sends(bank.rows[0], bank.rows[2])
    assert ("Hotel hold", 200.0) not in counted(conn)
    assert ("Garage hold", 50.0) in counted(conn)           # its days have not come yet
    sends(bank.rows[4])
    assert ("Garage hold", 50.0) not in counted(conn)
    assert len(counted(conn)) == 3


def test_a_purchase_made_after_the_reconnect_is_not_hidden_for_looking_like_a_private_one(client, bank, conn):
    bank.rows = [("Lumen Studio", 90.0, 1), ("Deli", 12.0, -80)]
    login = linked(client, bank, conn)
    client.delete("/api/money/logins/{}".format(login))
    connect(client, bank, "two")
    read()
    row = conn.execute("SELECT * FROM logins").fetchone()
    now = date.fromisoformat(relink._state(row)["at"][:10])
    for n, when in (("a", 40), ("b", 41), ("c", 0), ("d", 1)):
        store.upsert_transactions(conn, [plaid_tx("item-one-chk", 33.0, (now + timedelta(days=when)).isoformat(),
                                                  merchant="Shop " + n, tx_id=n)])
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Gift' WHERE id IN ('a', 'c')")
    relink.hide_alike(conn, row, ["b", "d"])
    assert [r[0] for r in conn.execute("SELECT private FROM transactions WHERE id IN ('b', 'd') ORDER BY id")] == [0, 1]


def test_a_correction_after_a_reconnect_reaches_the_purchase_kept(client, bank, conn):
    login = linked(client, bank, conn)
    client.delete("/api/money/logins/{}".format(login))
    connect(client, bank, "two")
    read()
    theirs = plaid_tx("item-two-chk", 44.0, day(1), merchant="Corner Books", tx_id="item-two-t0")
    row = relink.Ids(conn).transactions([theirs])[0]
    assert (row["transaction_id"], row["account_id"]) == ("item-one-t0", "item-one-chk")


def test_a_lost_key_carries_on_and_says_what_plaid_still_has(client, bank, conn):
    login = linked(client, bank, conn)
    before = counted(conn)
    conn.execute("UPDATE logins SET token = X'00' WHERE id = ?", (login,))
    conn.commit()
    r = connect(client, bank, "two")
    assert r.status_code == 200 and r.json()["login_id"] == login
    read()
    assert counted(conn) == before
    ending = client.get("/api/money/status").json()["ending"]
    assert [(e["name"], e["unreadable"]) for e in ending] == [("Coastal", True)]
    assert client.post("/api/money/ending/{}/done".format(ending[0]["id"])).status_code == 200
    assert client.get("/api/money/status").json()["ending"] == []


def test_an_account_that_may_be_the_old_one_is_asked_about_and_nothing_is_connected(client, bank, conn):
    login = linked(client, bank, conn)
    before = counted(conn)
    client.delete("/api/money/logins/{}".format(login))
    bank.accounts = [("chk", "depository", "checking", 1000.0, "9999")]        # a new number
    bank.calls.clear()
    asked = connect(client, bank, "two").json()
    assert asked["ok"] is False and [o["login_id"] for o in asked["ask"]["options"]] == [login]
    assert bank.calls == []                                                    # nothing at Plaid to end
    assert connect(client, bank, "two", choice=login).json()["login_id"] == login
    read()
    assert counted(conn) == before


def test_one_that_might_be_here_already_is_held_until_he_says(client, bank, conn):
    login = linked(client, bank, conn)
    client.delete("/api/money/logins/{}".format(login))
    bank.rows[0] = ("Corner Books", 40.0, 3)                                   # the same money, two days on
    connect(client, bank, "two")
    read()
    assert sum(a for n, a in counted(conn) if n == "Corner Books") == 40.0
    items = client.get("/api/money/logins/{}/matches".format(login)).json()["items"]
    assert [(i["name"], i["date"], i["ours"]["date"]) for i in items] == [("Corner Books", day(3), day(1))]
    path = "/api/money/logins/{}/matches/{}".format(login, items[0]["id"])
    assert client.post(path, json={"same": True}).json() == {"items": []}
    assert conn.execute("SELECT id, date FROM transactions WHERE removed = 0 AND merchant_name = 'Corner Books'"
                        ).fetchall()[0][:] == ("item-one-t0", day(3))


def test_one_said_to_be_another_purchase_counts_beside_it(client, bank, conn):
    login = linked(client, bank, conn)
    client.delete("/api/money/logins/{}".format(login))
    bank.rows[0] = ("Corner Books", 40.0, 3)
    connect(client, bank, "two")
    read()
    held = client.get("/api/money/logins/{}/matches".format(login)).json()["items"][0]["id"]
    client.post("/api/money/logins/{}/matches/{}".format(login, held), json={"same": False})
    assert sum(a for n, a in counted(conn) if n == "Corner Books") == 80.0


def test_what_may_be_a_private_purchase_is_never_shown_by_name(client, bank, conn, as_partner):
    login = linked(client, bank, conn)
    client.post("/api/money/transactions/item-one-t3/private", json={"label": "Gift"})
    client.delete("/api/money/logins/{}".format(login))
    bank.rows[3] = ("Lumen Studio", 90.0, 5)
    connect(client, bank, "two")
    read()
    assert "Lumen" not in client.get("/api/money/logins/{}/matches".format(login)).text
    with as_partner():
        assert "Lumen" not in client.get("/api/money/activity?limit=200").text
    held = client.get("/api/money/logins/{}/matches".format(login)).json()["items"][0]["id"]
    client.post("/api/money/logins/{}/matches/{}".format(login, held), json={"same": False})
    with as_partner():
        assert "Lumen" not in client.get("/api/money/activity?limit=200").text


# ── Nothing left live and unrecorded ──────────────────────────────────────────

@pytest.mark.parametrize("break_it", ["accounts", "database"])
def test_a_reconnect_that_fails_leaves_the_history_and_ends_the_new_sign_in(client, bank, conn, monkeypatch, break_it):
    login = linked(client, bank, conn)
    client.delete("/api/money/logins/{}".format(login))
    before = [tuple(r) for r in conn.execute("SELECT * FROM transactions ORDER BY id")]
    was = tuple(conn.execute("SELECT * FROM logins").fetchone())
    if break_it == "accounts":
        bank.fail["/accounts/get"] = ("INTERNAL_SERVER_ERROR", 500)
    else:
        def broken(*_a, **_k):
            raise sqlite3.OperationalError("disk I/O error")
        monkeypatch.setattr(relink.store, "upsert_accounts", broken)
    r = connect(client, bank, "two")
    assert r.status_code in (500, 502) and "othing was connected" in r.json()["detail"]
    assert bank.live == {}
    assert [tuple(r) for r in conn.execute("SELECT * FROM transactions ORDER BY id")] == before
    assert tuple(conn.execute("SELECT * FROM logins").fetchone()) == was
    assert conn.execute("SELECT COUNT(*) FROM plaid_ending").fetchone()[0] == 0


def test_a_sign_in_plaid_would_not_end_is_ended_by_a_later_sync(client, bank, conn):
    login = linked(client, bank, conn)
    client.delete("/api/money/logins/{}".format(login))
    bank.fail = {"/accounts/get": ("INTERNAL_SERVER_ERROR", 500), "/item/remove": ("INTERNAL_SERVER_ERROR", 500)}
    assert "keeps trying" in connect(client, bank, "two").json()["detail"]
    assert list(bank.live) == ["access-two"]
    bank.fail = {}
    sync.run_all("transactions")
    assert bank.live == {}


def test_a_sign_in_that_cannot_be_written_down_is_ended_at_once(client, bank, conn, monkeypatch):
    def broken(*_a, **_k):
        raise sqlite3.OperationalError("database or disk is full")
    monkeypatch.setattr(relink, "record", broken)
    r = connect(client, bank, "one")
    assert r.status_code == 500 and "nothing was connected" in r.json()["detail"] and bank.live == {}


def test_a_disconnect_plaid_did_not_hear_is_said_and_tried_again(client, bank, conn):
    login = linked(client, bank, conn)
    bank.fail["/item/remove"] = ("INTERNAL_SERVER_ERROR", 500)
    r = client.delete("/api/money/logins/{}".format(login)).json()
    assert r["plaid"] == "later" and "tries again" in r["message"]
    bank.fail = {}
    sync.run_all("transactions")
    assert bank.live == {} and client.get("/api/money/status").json()["ending"] == []


def test_a_second_sign_in_to_a_working_bank_is_refused_before_plaid_makes_one(client, bank, conn):
    linked(client, bank, conn)
    bank.calls.clear()
    r = connect(client, bank, "two")
    assert r.status_code == 409 and "already connected" in r.json()["detail"]
    assert "/item/public_token/exchange" not in bank.calls and list(bank.live) == ["access-one"]


# ── Two people, one account ───────────────────────────────────────────────────

def _both_link_it(client, bank, conn, as_partner):
    login = linked(client, bank, conn)
    with as_partner():
        r = connect(client, bank, "hers")
    assert r.status_code == 200 and r.json()["login_id"] != login            # hers is her own, his untouched
    read()
    return login, r.json()["login_id"]


def test_an_account_both_people_linked_counts_once(client, bank, conn, as_partner):
    linked(client, bank, conn)
    alone, worth = counted(conn), views.net_worth(conn)["total"]
    with as_partner():
        assert connect(client, bank, "hers").status_code == 200
    read()
    assert counted(conn) == alone and views.net_worth(conn)["total"] == worth
    copy = conn.execute("SELECT id FROM accounts WHERE duplicate_of IS NOT NULL").fetchone()[0]
    # The owner can say it isn't: everything on it counts.
    assert client.patch("/api/money/accounts/" + copy, json={"same_account": False}).status_code == 200
    assert len(counted(conn)) == 2 * len(alone)


def test_when_the_first_ends_the_other_carries_on_without_a_gap(client, bank, conn, as_partner):
    login, _hers = _both_link_it(client, bank, conn, as_partner)
    before = counted(conn)
    client.delete("/api/money/logins/{}".format(login))
    assert counted(conn) == before
    assert conn.execute("SELECT COUNT(*) FROM accounts WHERE duplicate_of IS NOT NULL").fetchone()[0] == 0


def test_she_never_takes_over_a_bank_he_disconnected(client, bank, conn, as_partner):
    login = linked(client, bank, conn)
    client.delete("/api/money/logins/{}".format(login))
    with as_partner():
        r = connect(client, bank, "hers")
        assert "ask" not in r.json() and r.json()["login_id"] != login
    assert conn.execute("SELECT status FROM logins WHERE id = ?", (login,)).fetchone()[0] == "removed"


def test_an_account_from_before_is_suggested_and_no_figure_moves(client, bank, conn, as_partner):
    linked(client, bank, conn)
    conn.execute("UPDATE accounts SET duplicate_settled = 1")
    conn.commit()
    with as_partner():
        hers = connect(client, bank, "hers").json()["login_id"]
    store.upsert_accounts(conn, hers, bank.shared("item-hers"))
    conn.execute("UPDATE accounts SET duplicate_settled = 1")
    conn.commit()
    read()
    assert len(counted(conn)) == 8
    may = [a for a in views.accounts(conn) if a.get("may_be")]
    assert len(may) == 1 and "purchases are in twice" in relink.report(conn)[0]
    with as_partner():
        assert not [a for a in views.accounts(conn) if a.get("may_be")]
    assert client.patch("/api/money/accounts/" + may[0]["id"], json={"same_account": True}).json()["purchases"] == 4
    assert len(counted(conn)) == 4


def test_the_migration_runs_after_046_too_and_leaves_old_accounts_to_the_owner(tmp_path):
    import shutil

    from core import migrate
    from apps.money import db as money_db
    folder = tmp_path / "m"
    shutil.copytree(money_db.MIGRATIONS_DIR, folder)
    (folder / "045_bank_truth.sql").rename(tmp_path / "045_bank_truth.sql")
    old = sqlite3.connect(tmp_path / "old.db")
    old.row_factory = sqlite3.Row
    migrate.run(old, str(folder))
    old.execute("INSERT INTO logins (item_id, token) VALUES ('i', X'00')")
    old.execute("INSERT INTO accounts (id, login_id, name) VALUES ('a', 1, 'A')")
    old.commit()
    (tmp_path / "045_bank_truth.sql").rename(folder / "045_bank_truth.sql")
    assert migrate.run(old, str(folder)) == ["045_bank_truth.sql"]
    assert old.execute("SELECT duplicate_settled FROM accounts").fetchone()[0] == 1
    old.close()
