"""The partner's owner value, renamed (migration 021), and her name a setting.

Migration 021 rebuilds `accounts` (it once renamed the partner's stored value;
011 now writes 'partner' from the start). What is held here:

  * a database as it stood at 020, filled the way the app fills it (accounts
    of all three owners, purchases, balances, statements, holdings, a heads-up,
    streams, a split, a tag), keeps every row of every table, every foreign
    key and both triggers, and ends with 'partner' where the old value was;
  * on that migrated database the privacy rule holds exactly as before: the
    partner's own accounts never reach Claude (Ask Money's tools, the monthly
    subscription check, Claude's sorting), joint ones only with "Let Claude see
    joint accounts" on;
  * `partner_name` labels her accounts and is checked before it is kept.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, db, recurring, sorting, store, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 5)
SHOPPING = dict(primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")
STREAM = dict(primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")
HERS, JOINT_SHOP, JOINT_SUB = "sam only boutique", "joint grocer", "shared stream"
OLD = "partner"   # the partner's value as 011 writes it, before 021 rebuilds the table


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


def _tables(conn):
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def _counts(conn):
    return {t: conn.execute('SELECT COUNT(*) FROM "{}"'.format(t)).fetchone()[0] for t in _tables(conn)}


@pytest.fixture
def at_020(tmp_path, monkeypatch):
    """A fresh money database migrated to 020 only, the way a server that had
    not yet pulled 021 has it, then filled through the app's own writers."""
    before = tmp_path / "before-021"
    before.mkdir()
    for name in sorted(os.listdir(db.MIGRATIONS_DIR)):
        if name.endswith(".sql") and name < "021":
            shutil.copy(os.path.join(db.MIGRATIONS_DIR, name), str(before / name))
    real = db.MIGRATIONS_DIR
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "old-money.db"))
    monkeypatch.setattr(db, "MIGRATIONS_DIR", str(before))
    db.reset_for_tests()
    db.migrate_only()
    conn = db.connect()

    card = add_account(conn, add_login(conn, "American Express"), "amex", "credit", "credit card",
                       name="Amex Gold", current=900)
    joint = add_account(conn, add_login(conn, "Capital One"), "joint", "depository", "checking",
                        current=1000, available=1000, name="Joint checking")
    her_login = add_login(conn, "Ally")
    hers = add_account(conn, her_login, "kchk", "depository", "checking", current=5000, available=5000,
                       name="Ally checking")
    her_card = add_account(conn, her_login, "kcard", "credit", "credit card", current=300, name="Ally card")
    conn.execute("UPDATE accounts SET owner = 'both' WHERE id = ?", (joint,))
    conn.execute("UPDATE accounts SET owner = ? WHERE id IN (?, ?)", (OLD, hers, her_card))
    ids = insert(conn,
                 plaid_tx(card, 120.0, "2026-10-03", merchant="Uniqlo", **SHOPPING),
                 plaid_tx(hers, 75.0, "2026-10-14", merchant="Sam Only Boutique", **SHOPPING),
                 plaid_tx(hers, 640.0, "2026-11-03", merchant="Sam Only Boutique", **SHOPPING),
                 *[plaid_tx(her_card, 11.99, "2026-{:02d}-08".format(m), merchant="Sam Only Boutique", **STREAM)
                   for m in (7, 8, 9, 10)],
                 plaid_tx(joint, 55.0, "2026-10-20", merchant="Joint Grocer", **SHOPPING),
                 *[plaid_tx(joint, 9.99, "2026-{:02d}-12".format(m), merchant="Shared Stream", **STREAM)
                   for m in (7, 8, 9, 10)])
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, TODAY)
    for key in ("e:ent-sam-only-boutique", "e:ent-joint-grocer"):
        sorting.record_choice(conn, key, "shopping")
    # The rest of what hangs off an account, so the rebuild is tried on each.
    conn.execute("INSERT INTO balances (account_id, day, current, available) VALUES (?, '2026-11-01', 4900, 4900)",
                 (hers,))
    conn.execute("INSERT INTO statements (account_id, issued, balance, due, minimum) "
                 "VALUES (?, '2026-10-25', 300, '2026-11-20', 35)", (her_card,))
    conn.execute("INSERT INTO heads_up (account_id, amount, opens, closes, label) "
                 "VALUES (?, 80, '2026-11-01', '2026-11-30', 'A present')", (her_card,))
    store.upsert_securities(conn, [{"security_id": "s-vt", "name": "Total World", "ticker_symbol": "VT",
                                    "type": "etf"}])
    store.upsert_holdings(conn, "2026-10-31", [{"account_id": joint, "security_id": "s-vt", "quantity": 3,
                                                "institution_price": 120, "institution_value": 360,
                                                "cost_basis": 300}])
    conn.execute("UPDATE transactions SET shared = 1, note = 'dinner' WHERE id = ?", (ids[0],))
    conn.commit()
    yield {"conn": conn, "real": real, "ids": ids, "card": card, "joint": joint, "hers": hers,
           "her_card": her_card, "monkeypatch": monkeypatch}
    conn.close()
    db.reset_for_tests()


def _migrate(world):
    world["conn"].close()
    world["monkeypatch"].setattr(db, "MIGRATIONS_DIR", world["real"])
    db.reset_for_tests()
    db.migrate_only()
    world["conn"] = db.connect()
    return world["conn"]


class TestTheMigration:
    def test_every_row_stays_and_hers_say_partner(self, at_020):
        old = at_020["conn"]
        assert {r["owner"] for r in old.execute("SELECT owner FROM accounts WHERE id IN ('kchk', 'kcard')")} == {OLD}
        before = _counts(old)
        category_ids = {r[0] for r in old.execute("SELECT id FROM categories")}
        columns = [r[1] for r in old.execute("PRAGMA table_info(accounts)")]
        rows = {r["id"]: dict(r) for r in old.execute("SELECT * FROM accounts")}

        conn = _migrate(at_020)
        assert "021_partner_owner.sql" in {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        after = _counts(conn)
        # Every table there at 020 keeps its rows (a later migration may add
        # tables of its own: 022's loans, 023's shop_merges, 026's goals, and
        # rows of its own to categories: 031's Pets).
        assert {t: n for t, n in after.items() if t not in ("schema_migrations", "categories") and t in before} == \
            {t: n for t, n in before.items() if t not in ("schema_migrations", "categories")}
        assert category_ids <= {r[0] for r in conn.execute("SELECT id FROM categories")}
        assert before["transactions"] == 12 and before["recurring"] >= 2 and before["holdings"] == 1
        # The columns it had, in their order (a later migration may add its
        # own on the end: 029's paid_from and paid_from_name, 037's unshared_at, 045's four, empty for every row).
        later = ["paid_from", "paid_from_name", "unshared_at", "persistent_id", "duplicate_of", "duplicate_hid",
                 "duplicate_settled"]
        assert [r[1] for r in conn.execute("PRAGMA table_info(accounts)")] == columns + later
        moved = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM accounts")}
        for account_id, row in rows.items():
            expected = dict(row, owner="partner" if row["owner"] == OLD else row["owner"],
                            paid_from=None, paid_from_name="", unshared_at=None, persistent_id=None, duplicate_of=None,
                            duplicate_hid=0, duplicate_settled=1)
            assert moved[account_id] == expected, account_id
        assert {i: r["owner"] for i, r in moved.items()} == {
            "amex": "me", "joint": "both", "kchk": "partner", "kcard": "partner"}
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    def test_the_rebuilt_table_keeps_its_rules(self, at_020):
        conn = _migrate(at_020)
        triggers = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' "
                                               "AND tbl_name = 'accounts'")}
        assert triggers == {"accounts_owner_sets_joint", "accounts_joint_sets_owner"}
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE accounts SET owner = 'someone' WHERE id = 'amex'")
        conn.execute("UPDATE accounts SET owner = 'partner' WHERE id = 'amex'")
        assert tuple(conn.execute("SELECT owner, joint FROM accounts WHERE id = 'amex'").fetchone()) == ("partner", 1)
        conn.execute("UPDATE accounts SET joint = 0 WHERE id = 'amex'")
        assert tuple(conn.execute("SELECT owner, joint FROM accounts WHERE id = 'amex'").fetchone()) == ("me", 0)
        # Foreign keys still cascade from the rebuilt table.
        conn.execute("DELETE FROM accounts WHERE id = 'kcard'")
        assert conn.execute("SELECT COUNT(*) FROM transactions WHERE account_id = 'kcard'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM statements WHERE account_id = 'kcard'").fetchone()[0] == 0
        conn.rollback()


class TestPrivacyAfterTheMigration:
    def _seen(self, conn):
        args = {"start": "2026-01-01", "end": "2026-12-31"}
        return json.dumps([agent.TOOLS[name]["run"](conn, args, TODAY) for name in agent.READING]).lower()

    def test_ask_money_never_sees_hers_and_joint_only_with_the_switch(self, at_020):
        conn = _migrate(at_020)
        assert db.setting(conn, "claude_joint") == "off"
        seen = self._seen(conn)
        assert "uniqlo" in seen
        for never in (HERS, JOINT_SHOP, JOINT_SUB, "ally"):
            assert never not in seen, never
        db.set_setting(conn, "claude_joint", "on")
        seen = self._seen(conn)
        assert JOINT_SHOP in seen and JOINT_SUB in seen
        for never in (HERS, "ally"):
            assert never not in seen, never

    def test_the_monthly_check_never_sees_hers(self, at_020):
        conn = _migrate(at_020)
        assert any(r["merchant_key"] == "e:ent-sam-only-boutique" for r in recurring.active(conn, "out")), \
            "the test needs her subscription found"
        sent = []

        def call(system, prompt, schema, config):
            sent.append(prompt.lower())
            return {"findings": []}

        agent.audit(conn, TODAY, call=call)
        assert all(HERS not in p and JOINT_SUB not in p for p in sent)
        db.set_setting(conn, "claude_joint", "on")
        names = {i["name"].lower() for i in agent.recurring_for_claude(conn)}
        assert JOINT_SUB in names and HERS not in names
        agent.audit(conn, TODAY, call=call)
        assert sent and JOINT_SUB in sent[-1] and HERS not in sent[-1]

    def test_claude_sorting_never_asks_about_hers(self, at_020):
        conn = _migrate(at_020)
        her_row, joint_row = sorting._rows(conn, [at_020["ids"][1], at_020["ids"][7]])
        assert (her_row["account_owner"], joint_row["account_owner"]) == ("partner", "both")
        assert sorting.may_ask_claude(conn, her_row) is False
        assert sorting.may_ask_claude(conn, joint_row) is False
        db.set_setting(conn, "claude_joint", "on")
        assert sorting.may_ask_claude(conn, her_row) is False
        assert sorting.may_ask_claude(conn, joint_row) is True
        assert db.claude_may_see(conn, "partner") is False and db.claude_may_see(conn, OLD) is False

    def test_sorting_examples_never_name_her_shop(self, at_020):
        conn = _migrate(at_020)
        for _ in range(2):
            sorting.record_choice(conn, "e:ent-uniqlo", "shopping")
        [row] = sorting._rows(conn, [at_020["ids"][0]])
        off = sorting.prompt_for(conn, [row]).lower()
        assert "uniqlo -> shopping" in off and HERS not in off and JOINT_SHOP not in off
        db.set_setting(conn, "claude_joint", "on")
        on = sorting.prompt_for(conn, [row]).lower()
        assert "joint grocer -> shopping" in on and HERS not in on


class TestTheOldValueIsStillUnderstood:
    @pytest.fixture
    def world(self, conn, client):
        mine = add_account(conn, add_login(conn, "Coastal"), "chk", name="Coastal checking")
        hers = add_account(conn, add_login(conn, "Ally"), "kchk", name="Ally checking")
        insert(conn, plaid_tx(mine, 20.0, "2026-11-01", merchant="Uniqlo", **SHOPPING),
               plaid_tx(hers, 30.0, "2026-11-02", merchant="Sam Only Boutique", **SHOPPING))
        return {"mine": mine, "hers": hers}


class TestThePartnersName:
    def test_partner_until_set(self, client):
        assert client.get("/api/money/settings").json()["partner_name"] == "Partner"
        assert client.get("/api/money/status").json()["partner_name"] == "Partner"

    def test_set_tidied_and_shown(self, client, conn):
        body = client.patch("/api/money/settings", json={"partner_name": "  Sam   Lee "}).json()
        assert body["partner_name"] == "Sam Lee"
        assert client.get("/api/money/status").json()["partner_name"] == "Sam Lee"
        assert views.owner_words(conn) == {"partner": "Sam Lee's", "both": "Joint"}

    @pytest.mark.parametrize("bad", ["", "   ", "x" * 31, "Sam\u0007", None, 7])
    def test_a_bad_name_is_a_400_and_nothing_changes(self, client, bad):
        r = client.patch("/api/money/settings", json={"partner_name": bad})
        assert r.status_code == 400 and "partner_name" in r.text
        assert client.get("/api/money/settings").json()["partner_name"] == "Partner"

    def test_the_export_labels_her_account_with_the_name(self, client, conn):
        hers = add_account(conn, add_login(conn, "Ally"), "kchk", name="Ally checking")
        insert(conn, plaid_tx(hers, 30.0, "2026-11-02", merchant="Uniqlo", **SHOPPING))
        client.patch("/api/money/accounts/kchk", json={"owner": "partner"})
        client.patch("/api/money/settings", json={"partner_name": "Sam"})
        rows = views.export_rows(conn)
        assert rows[0][4].endswith("· Sam's")
