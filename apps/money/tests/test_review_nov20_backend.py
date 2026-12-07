"""The Nov 20 review's Money backend findings (review-nov-20/money-backend.md), each as the partner
meets it (`access.set_viewer(access.PARTNER)`): M1, the rule offer naming a shop he renamed; L1, her tag
on a renamed shop; L2, the night's accept undone by her; L3, her first sync run as her; and Claude's
answer index of -1."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import batch, names, routes, sorting
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import access, cooldown


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def as_partner():
    """Switch to the partner for the rest of a test; returns a function so setup can stay the owner's."""
    tokens = []

    def go():
        tokens.append(access.set_viewer(access.PARTNER))
    yield go
    for t in reversed(tokens):
        access.reset_viewer(t)


def _liquor_barn(conn, entity="ent-joes-liquor-barn", n=4):
    """A shop the bank calls Joes Liquor Barn: `n` purchases, j1 to jn, sorted as the sync sorts them."""
    card = add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")
    ids = insert(conn, *[plaid_tx(card, 20.0, "2026-10-0{}".format(d), merchant="Joes Liquor Barn", entity=entity,
                                  tx_id="j{}".format(d)) for d in range(1, n + 1)])
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()


def _three_changes(client):
    out = None
    for tx in ("j1", "j2", "j3"):
        r = client.patch("/api/money/transactions/" + tx, json={"category": "groceries"})
        assert r.status_code == 200, r.text
        out = r.json()
    return out


class TestRuleOfferForHer:
    """M1: "Make it a rule?" names his renamed shop by his name and her key, never the bank's."""

    @pytest.mark.parametrize("entity", ["ent-joes-liquor-barn", None])
    def test_a_renamed_shop_is_offered_by_its_new_name_and_her_key(self, client, conn, as_partner, entity):
        _liquor_barn(conn, entity=entity)
        names.rename(conn, "j1", "Corner store", "shop")
        conn.commit()
        as_partner()
        out = _three_changes(client)
        offer = out["offer_rule"]
        assert offer is not None and offer["would_change"] == 1
        assert offer["shop"] == "Corner store"
        assert offer["merchant_key"].startswith("h:")
        assert offer["merchant_key"] == out["transaction"]["merchant_key"]
        assert "liquor" not in str(out).lower() and "ent-" not in str(out)
        # Her "Make the rule" still makes it, from the purchase she's on.
        made = client.post("/api/money/rules", json={"transaction_id": "j3", "category": "groceries"})
        assert made.status_code == 200, made.text
        assert "liquor" not in made.text.lower()

    def test_a_purchase_renamed_by_itself_gets_no_offer(self, client, conn, as_partner):
        _liquor_barn(conn)
        names.rename(conn, "j3", "Corner store", "this")
        conn.commit()
        as_partner()
        out = _three_changes(client)
        assert out["offer_rule"] is None
        assert out["transaction"]["merchant_key"] is None
        assert "liquor" not in str(out).lower()

    def test_an_ordinary_shop_is_still_offered_to_her(self, client, conn, as_partner):
        _liquor_barn(conn)
        as_partner()
        offer = _three_changes(client)["offer_rule"]
        assert offer["shop"] == "Joes Liquor Barn" and offer["merchant_key"] == "e:ent-joes-liquor-barn"

    def test_his_offer_is_as_before(self, client, conn):
        _liquor_barn(conn)
        names.rename(conn, "j1", "Corner store", "shop")
        conn.commit()
        offer = _three_changes(client)["offer_rule"]
        assert offer["shop"] == "Corner store" and offer["merchant_key"] == "e:ent-joes-liquor-barn"


def test_she_can_tag_a_shop_he_renamed(client, conn, as_partner):
    """L1: her alias was resolved twice, the second time to "no shop": 400 "Nothing matches"."""
    _liquor_barn(conn, entity=None, n=2)
    names.rename(conn, "j1", "Corner store", "shop")
    conn.commit()
    as_partner()
    key = client.get("/api/money/transactions/j1").json()["merchant_key"]
    assert key.startswith("h:")
    assert client.get("/api/money/shops/" + key).status_code == 200
    r = client.post("/api/money/shops/tag", json={"shop": key, "tag": "party"})
    assert r.status_code == 200, r.text
    assert "liquor" not in r.text.lower()
    tagged = {r[0] for r in conn.execute("SELECT tt.transaction_id FROM transaction_tags tt "
                                         "JOIN tags g ON g.id = tt.tag_id WHERE g.name = 'party'")}
    assert tagged == {"j1", "j2"}


class TestNightsAcceptIsNotHers:
    """L2: a night's accept covers his private purchases, so its Undo is not hers."""

    def _night(self, conn):
        _liquor_barn(conn, n=2)
        conn.execute("UPDATE transactions SET private = 1 WHERE id = 'j2'")
        made = batch._record(conn, "auto_accept", ["j1", "j2"], 2)
        conn.commit()
        return made

    def test_she_cannot_undo_it(self, client, conn, as_partner):
        made = self._night(conn)
        as_partner()
        r = client.post("/api/money/review/auto/undo", json={"id": made})
        assert r.status_code == 403, r.text
        assert conn.execute("SELECT undone_at FROM undo_batches WHERE id = ?", (made,)).fetchone()[0] is None

    def test_her_review_has_no_auto(self, client, conn, as_partner):
        self._night(conn)
        assert client.get("/api/money/review").json()["auto"]["count"] == 2   # his, the instrument works
        as_partner()
        assert client.get("/api/money/review").json()["auto"] is None

    def test_he_still_can(self, client, conn):
        made = self._night(conn)
        assert client.post("/api/money/review/auto/undo", json={"id": made}).status_code == 200


class TestHerFirstSync:
    """L3: the background sync her link or reconnect starts runs as the app, and her reconnect is held
    behind the pull cooldown as /sync is."""

    def test_it_runs_as_the_app_whoever_started_it(self, monkeypatch, as_partner):
        seen = []
        monkeypatch.setattr(routes.sync, "run_all", lambda *a, **k: seen.append(access.viewer()) or {})
        as_partner()
        # In the calling thread: a thread that inherits who asked would be in this one's place.
        routes._first_sync()
        assert seen == [access.OWNER, access.OWNER]

    def test_her_reconnect_within_a_minute_starts_no_second_sync(self, client, conn, monkeypatch, as_partner):
        cooldown.reset()
        login = add_login(conn, "Ally")
        conn.execute("UPDATE logins SET owner = 'partner', status = 'error' WHERE id = ?", (login,))
        conn.commit()
        started = []

        class Counted:
            def __init__(self, *a, **k):
                started.append(k.get("name"))

            def start(self):
                pass
        monkeypatch.setattr(routes.threading, "Thread", Counted)
        as_partner()
        try:
            for _ in range(2):
                assert client.post("/api/money/logins/{}/reconnected".format(login), json={}).status_code == 200
            assert started == ["money-resync"]
        finally:
            cooldown.reset()

    def test_her_reconnect_right_after_a_pull_still_syncs(self, client, conn, monkeypatch, as_partner):
        """Second review Nov 20, M1: the pull that showed her Reconnect took the shared
        money-sync gap, so the reconnect a minute later started no sync of the bank she fixed."""
        cooldown.reset()
        login = add_login(conn, "Ally")
        other = add_login(conn, "Chase")
        conn.execute("UPDATE logins SET owner = 'partner', status = 'error' WHERE id IN (?, ?)", (login, other))
        conn.commit()
        started = []

        class Counted:
            def __init__(self, *a, **k):
                started.append(k.get("name"))

            def start(self):
                pass
        monkeypatch.setattr(routes.threading, "Thread", Counted)
        monkeypatch.setattr(routes.sync, "run_all", lambda kind: {"ok": True})
        as_partner()
        try:
            assert client.post("/api/money/sync").json() == {"ok": True}
            assert cooldown.hold("money-sync"), "the instrument: the pull took the shared gap"
            assert client.post("/api/money/logins/{}/reconnected".format(login), json={}).status_code == 200
            assert started == ["money-resync"]
            # Another login of hers within the same minute is its own reconnect.
            assert client.post("/api/money/logins/{}/reconnected".format(other), json={}).status_code == 200
            assert started == ["money-resync", "money-resync"]
        finally:
            cooldown.reset()


def test_claude_answer_index_minus_one_files_nothing(conn):
    """Lower priority: Python reads -1 as the batch's last purchase; the answer is out of range."""
    card = add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")
    ids = insert(conn, plaid_tx(card, 12.0, "2026-10-01", merchant="Mystery Co", primary=None, detailed=None,
                                confidence=None, tx_id="m1"))
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    rows = sorting.unsure(conn, ids)
    assert rows, "the instrument: an unsure purchase for Claude to answer"
    sorting.ask_claude(conn, rows, call=lambda prompt: ("m", [{"i": -1, "category": "shopping"},
                                                              {"i": 5, "category": "shopping"}]))
    assert conn.execute("SELECT COUNT(*) FROM ai_answers").fetchone()[0] == 0
    sorting.ask_claude(conn, rows, call=lambda prompt: ("m", [{"i": 0, "category": "shopping"}]))
    assert conn.execute("SELECT COUNT(*) FROM ai_answers").fetchone()[0] == 1
