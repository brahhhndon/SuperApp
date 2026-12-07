"""Backlog relief and batch actions (2026-11-07: 237 need him,
2,745 are new; roadmap N9 and N10).

The nightly accept takes only Claude's guesses left alone for 14 days, only
while its switch is on (on unless turned off), as one batch with one Undo.
Need you reaches every row past the old 500-row window. A selection's
category, not recurring, rule and private each run in one transaction, with
Undo where the purchase sheet has one, and never name a private shop.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import batch, db, passkeys, recurring, sorting, store
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

NOW = datetime(2026, 11, 7, 8, 30, tzinfo=timezone.utc)


def _at(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn), "amex", "credit", "credit card", name="Amex")


def _guess(conn, tx_id, days_ago, source="claude", guess=1, looked_at=None, kind="spend", pending=0,
           updated_days_ago=None):
    conn.execute("UPDATE transactions SET category='shopping', category_source=?, guess=?, looked_at=?, kind=?, "
                 "pending=?, first_seen=?, updated_at=? WHERE id=?",
                 (source, guess, looked_at, kind, pending, _at(days_ago),
                  _at(updated_days_ago if updated_days_ago is not None else days_ago), tx_id))


@pytest.fixture
def backlog(conn, card):
    """One of each: what the nightly accept must take, and every near miss."""
    ids = insert(conn, *[plaid_tx(card, 10.0 + i, "2026-10-{:02d}".format(i + 1), merchant="Shop {}".format(i),
                                  tx_id=name)
                         for i, name in enumerate(("old", "old_refund", "young", "plaid", "yours", "looked",
                                                   "pending", "income", "touched"))])
    _guess(conn, "old", 15)
    _guess(conn, "old_refund", 20, kind="refund")
    _guess(conn, "young", 13)                         # 13 days: not yet
    _guess(conn, "plaid", 30, source="plaid")         # the bank's guess, not Claude's
    _guess(conn, "yours", 30, source="you", guess=0)  # you chose it
    _guess(conn, "looked", 30, looked_at=_at(2))      # you looked at it
    _guess(conn, "pending", 30, pending=1)            # not posted yet
    _guess(conn, "income", 30, kind="income")         # not spending
    _guess(conn, "touched", 30, updated_days_ago=3)   # re-sorted three days ago
    conn.commit()
    return ids


class TestNightlyAccept:
    def test_the_switch_is_on_unless_turned_off(self, conn):
        assert db.setting(conn, "auto_accept") == "on"
        assert db.settings(conn)["auto_accept"] == "on"

    def test_it_accepts_only_claudes_untouched_guesses_after_14_days(self, conn, backlog):
        result = batch.auto_accept(conn, now=NOW)
        assert result["accepted"] == 2
        accepted = {r["id"] for r in conn.execute("SELECT id FROM transactions WHERE looked_at = ?", (_at(0),))}
        assert accepted == {"old", "old_refund"}
        # Accepted as they stand: no longer guesses, Claude's category kept.
        row = store.transaction(conn, "old")
        assert row["guess"] == 0 and row["category"] == "shopping" and row["category_source"] == "claude"
        for tx_id in ("young", "plaid", "pending", "income", "touched"):
            assert store.transaction(conn, tx_id)["looked_at"] is None, tx_id

    def test_nothing_happens_while_the_switch_is_off(self, conn, backlog, client):
        client.patch("/api/money/settings", json={"auto_accept": "off"})
        assert batch.auto_accept(conn, now=NOW)["accepted"] == 0
        assert store.transaction(conn, "old")["looked_at"] is None
        assert conn.execute("SELECT COUNT(*) FROM undo_batches").fetchone()[0] == 0
        assert client.patch("/api/money/settings", json={"auto_accept": "maybe"}).status_code == 400

    def test_the_latest_night_shows_in_review_and_undo_puts_them_back(self, conn, backlog, client, monkeypatch):
        done = batch.auto_accept(conn, now=NOW)
        conn.commit()
        monkeypatch.setattr(batch, "_now", lambda now=None: NOW)
        review = client.get("/api/money/review").json()
        assert review["auto"] == {"id": done["id"], "count": 2, "made_at": _at(0)}
        # You look at one before you undo: it stays looked at.
        client.patch("/api/money/transactions/old_refund", json={"looked": True})
        assert client.post("/api/money/review/auto/undo", json={"id": done["id"]}).json()["restored"] == 1
        row = store.transaction(conn, "old")
        assert row["looked_at"] is None and row["guess"] == 1
        assert store.transaction(conn, "old_refund")["looked_at"] is not None
        assert "old" in {r["id"] for r in client.get("/api/money/review").json()["need_you"]}
        assert client.get("/api/money/review").json()["auto"] is None
        # Once only.
        assert client.post("/api/money/review/auto/undo", json={"id": done["id"]}).status_code == 400

    def test_a_week_later_the_undo_line_is_gone(self, conn, backlog):
        batch.auto_accept(conn, now=NOW)
        assert batch.latest_auto(conn, now=NOW + timedelta(days=1)) is not None
        assert batch.latest_auto(conn, now=NOW + timedelta(days=8)) is None

    def test_a_night_with_nothing_to_accept_records_nothing(self, conn, card):
        assert batch.auto_accept(conn, now=NOW) == {"accepted": 0, "id": None}
        assert batch.latest_auto(conn, now=NOW) is None

    def test_the_job_runs_on_its_own_connection(self, conn, backlog, monkeypatch):
        monkeypatch.setattr(batch, "_now", lambda now=None: NOW)
        assert batch.run_auto_accept_job() == "accepted 2 of Claude's guesses"
        db.set_setting(conn, "auto_accept", "off")
        conn.commit()
        assert batch.run_auto_accept_job() == "switched off in Settings"


class TestNeedYouPastFiveHundred:
    def test_every_guess_is_in_reach_however_many_are_new(self, conn, card, client):
        # 600 new from a firm source, newest, and 237 guesses older than all of them:
        # the old window of the newest 500 held none of the 237.
        sorted_ = [plaid_tx(card, 5.0, (date(2026, 11, 1) - timedelta(days=i % 20)).isoformat(),
                            tx_id="s{:03d}".format(i)) for i in range(600)]
        guesses = [plaid_tx(card, 7.0, (date(2026, 6, 1) + timedelta(days=i % 60)).isoformat(),
                            tx_id="g{:03d}".format(i)) for i in range(237)]
        insert(conn, *sorted_, *guesses)
        conn.execute("UPDATE transactions SET kind='spend', guess=CASE WHEN id LIKE 'g%' THEN 1 ELSE 0 END")
        conn.commit()
        review = client.get("/api/money/review").json()
        assert review["need_count"] == 237 and review["sorted_count"] == 600
        seen = [r["id"] for r in review["need_you"]]
        after = review["need_next"]
        while after:
            page = client.get("/api/money/review/need", params={"before": after}).json()
            assert page["count"] == 237
            seen += [r["id"] for r in page["items"]]
            after = page["next"]
        assert len(seen) == len(set(seen)) == 237
        assert len(review["sorted"]) == 500


@pytest.fixture
def picks(conn, card):
    """Three from Blue Bottle (one sorted by hand), one from Catbird."""
    ids = insert(conn, plaid_tx(card, 5.5, "2026-11-01", merchant="Blue Bottle", tx_id="b1"),
                 plaid_tx(card, 6.0, "2026-11-02", merchant="Blue Bottle", tx_id="b2"),
                 plaid_tx(card, 4.0, "2026-10-01", merchant="Blue Bottle", tx_id="b_old"),
                 plaid_tx(card, 186.0, "2026-11-03", merchant="Catbird", tx_id="cat",
                          primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET guess=1, category_source='claude', category_reason='Claude: a cafe' "
                 "WHERE id IN ('b1', 'b2', 'cat')")
    conn.commit()
    return ids


class TestBatchCategory:
    def test_moves_them_all_in_one_go_and_undo_puts_back_exactly_what_was(self, conn, picks, client):
        before = {i: dict(store.transaction(conn, i)) for i in ("b1", "cat")}
        done = client.post("/api/money/transactions/batch",
                           json={"action": "category", "ids": ["b1", "cat"], "category": "groceries"}).json()
        assert done["changed"] == 2 and done["undo"]
        for i in ("b1", "cat"):
            row = store.transaction(conn, i)
            assert (row["category"], row["category_source"], row["guess"]) == ("groceries", "you", 0)
            assert row["looked_at"] is not None
        assert conn.execute("SELECT n FROM choices WHERE merchant_key=? AND category='groceries'",
                            (before["b1"]["merchant_key"],)).fetchone()["n"] == 1
        # One changed again by hand before Undo keeps your later choice.
        client.patch("/api/money/transactions/cat", json={"category": "gifts"})
        undone = client.post("/api/money/transactions/batch/undo", json={"undo": done["undo"]}).json()
        assert undone["restored"] == 1
        row = store.transaction(conn, "b1")
        for field in ("category", "category_source", "category_reason", "guess", "looked_at"):
            assert row[field] == before["b1"][field], field
        assert store.transaction(conn, "cat")["category"] == "gifts"
        assert conn.execute("SELECT 1 FROM choices WHERE merchant_key=? AND category='groceries'",
                            (before["b1"]["merchant_key"],)).fetchone() is None
        assert client.post("/api/money/transactions/batch/undo", json={"undo": done["undo"]}).status_code == 400

    def test_one_bad_id_or_category_changes_nothing(self, conn, picks, client):
        assert client.post("/api/money/transactions/batch",
                           json={"action": "category", "ids": ["b1"], "category": "nope"}).status_code == 400
        assert client.post("/api/money/transactions/batch",
                           json={"action": "category", "ids": [], "category": "groceries"}).status_code == 400
        assert client.post("/api/money/transactions/batch", json={"action": "delete", "ids": ["b1"]}).status_code == 400
        assert store.transaction(conn, "b1")["category_source"] == "claude"


class TestBatchRule:
    def test_preview_counts_what_a_rule_would_move_and_names_nothing(self, conn, picks, client):
        conn.execute("UPDATE transactions SET category='shopping', category_source='you' WHERE id='b_old'")
        conn.commit()
        shared = client.post("/api/money/transactions/batch/preview",
                             json={"ids": ["b1", "b2"], "category": "groceries"})
        body = shared.json()
        assert body["one_shop"] is True and body["count"] == 2
        # b1 and b2 move; b_old was sorted by hand and stays.
        assert body["rule"] == {"would_change": 2, "would_change_total": 11.5}
        assert "blue bottle" not in shared.text.lower()
        mixed = client.post("/api/money/transactions/batch/preview", json={"ids": ["b1", "cat"], "category": "groceries"})
        assert mixed.json()["one_shop"] is False and mixed.json()["rule"] is None

    def test_the_rule_moves_earlier_ones_not_sorted_by_hand(self, conn, picks, client):
        done = client.post("/api/money/transactions/batch",
                           json={"action": "rule", "ids": ["b1", "b2"], "category": "groceries"}).json()
        assert done["ok"] and done["changed"] == 3
        assert {r["category"] for r in conn.execute("SELECT category FROM transactions WHERE id LIKE 'b%'")} == {"groceries"}
        rule = conn.execute("SELECT label, category FROM rules").fetchone()
        assert (rule["label"], rule["category"]) == ("Blue Bottle", "groceries")

    def test_no_rule_across_shops(self, conn, picks, client):
        response = client.post("/api/money/transactions/batch",
                               json={"action": "rule", "ids": ["b1", "cat"], "category": "groceries"})
        assert response.status_code == 400
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0


class TestBatchNotRecurring:
    def test_their_streams_stop_recurring_and_undo_brings_them_back(self, conn, card, client):
        ids = insert(conn, *[plaid_tx(card, 15.99, "2026-{:02d}-12".format(m), merchant="Netflix",
                                      primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")
                             for m in (6, 7, 8, 9, 10)])
        sorting.sort_new(conn, ids, claude=False)
        recurring.detect(conn, date(2026, 10, 31))
        conn.commit()
        stream = recurring.belongs(conn, store.transaction(conn, ids[-1]))
        assert stream is not None
        preview = client.post("/api/money/transactions/batch/preview", json={"ids": ids[-2:]}).json()
        assert preview["recurring"] == 1
        done = client.post("/api/money/transactions/batch", json={"action": "not_recurring", "ids": ids[-2:]}).json()
        assert done["streams"] == 1
        assert conn.execute("SELECT answer FROM recurring WHERE id=?", (stream["id"],)).fetchone()[0] == "not_one"
        client.post("/api/money/transactions/batch/undo", json={"undo": done["undo"]})
        assert conn.execute("SELECT answer FROM recurring WHERE id=?", (stream["id"],)).fetchone()[0] == stream["answer"]


class TestBatchPrivate:
    def test_face_id_first_then_only_labels_and_undo_takes_face_id_too(self, conn, picks, client):
        body = {"action": "private", "ids": ["b1", "cat"], "label": "Gifts"}
        refused = client.post("/api/money/transactions/batch", json=body)
        assert refused.status_code == 423
        assert store.transaction(conn, "b1")["private"] == 0
        token = passkeys.grant(conn)["token"]
        conn.commit()
        headers = {passkeys.HEADER: token}
        done = client.post("/api/money/transactions/batch", json=body, headers=headers)
        assert done.status_code == 200 and done.json()["made_private"] == 2
        assert "blue bottle" not in done.text.lower() and "catbird" not in done.text.lower()
        assert all(store.transaction(conn, i)["private_label"] == "Gifts" for i in ("b1", "cat"))
        # To look over shows the label only (b2, not picked, is still Blue Bottle).
        review = client.get("/api/money/review")
        assert "catbird" not in review.text.lower()
        shown = {r["id"]: r for r in review.json()["need_you"]}
        assert shown["b1"]["name"] == "Gifts" and shown["b1"]["merchant_name"] is None
        assert client.post("/api/money/transactions/batch/undo", json={"undo": done.json()["undo"]}).status_code == 423
        assert client.post("/api/money/transactions/batch/undo", json={"undo": done.json()["undo"]},
                           headers=headers).json()["restored"] == 2
        assert store.transaction(conn, "cat")["private"] == 0

    def test_with_face_id_off_it_needs_no_check(self, conn, picks, client):
        client.patch("/api/money/settings", json={"face_id": "off"})
        done = client.post("/api/money/transactions/batch", json={"action": "private", "ids": ["b2"]})
        assert done.json()["made_private"] == 1

    def test_a_nights_accept_is_not_undone_through_the_selections_undo(self, conn, backlog, client):
        done = batch.auto_accept(conn, now=NOW)
        conn.commit()
        assert client.post("/api/money/transactions/batch/undo", json={"undo": done["id"]}).status_code == 400
        assert client.post("/api/money/transactions/batch/undo", json={"undo": 999}).status_code == 404
