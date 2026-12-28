"""Split a purchase (roadmap X6): the lines add up to the purchase, every
category total reads them in its place, Activity still lists it once, Undo
gives back the purchase as it was, and a private one's lines say only what
the purchase says."""

from __future__ import annotations

import csv
import io
import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, batch, db, insights, recurring, sorting, splits, store, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 10, 31)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def world(conn):
    card = add_account(conn, add_login(conn, "American Express"), "amex", "credit", "credit card",
                       current=900, name="Amex")
    insert(
        conn,
        plaid_tx(card, 120.0, "2026-10-10", merchant="Target", primary="GENERAL_MERCHANDISE",
                 detailed="GENERAL_MERCHANDISE_SUPERSTORES", tx_id="target"),
        plaid_tx(card, 80.0, "2026-10-12", merchant="Carbone", primary="FOOD_AND_DRINK",
                 detailed="FOOD_AND_DRINK_RESTAURANT", tx_id="dinner"),
        plaid_tx(card, 5.5, "2026-10-14", merchant="Blue Bottle", tx_id="coffee"),
        plaid_tx(card, 186.0, "2026-10-20", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                 detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES", tx_id="ring"),
    )
    for tx_id, category in (("target", "shopping"), ("dinner", "restaurants"), ("coffee", "coffee"),
                            ("ring", "gifts")):
        conn.execute("UPDATE transactions SET category = ?, category_source = 'claude', guess = 1 WHERE id = ?",
                     (category, tx_id))
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Christmas present', private_source = 'you', "
                 "note = 'her ring size' WHERE id = 'ring'")
    conn.commit()
    return {"card": card}


def split(conn, tx_id, *lines):
    out = splits.set_lines(conn, tx_id, [dict(zip(("amount", "category", "shared", "note"), x)) for x in lines])
    conn.commit()
    return out


def by_id(rows):
    return {r["id"]: r for r in rows}


class TestTheLines:
    def test_they_must_add_up_to_the_purchase(self, conn, world):
        with pytest.raises(ValueError, match="add up to \\$100.00; the purchase is \\$120.00"):
            split(conn, "target", (60, "shopping"), (40, "groceries"))
        with pytest.raises(ValueError, match="two lines"):
            split(conn, "target", (120, "shopping"))
        with pytest.raises(ValueError, match="no category"):
            split(conn, "target", (60, "shopping"), (60, "nope"))
        with pytest.raises(ValueError, match="above \\$0"):
            split(conn, "target", (120, "shopping"), (0, "groceries"))
        with pytest.raises(ValueError, match="isn't split"):
            splits.set_lines(conn, "target", [])
        assert splits.raw(conn, "target") == []

    def test_lines_keep_the_purchases_sign_and_cents(self, conn, world):
        out = split(conn, "target", (70.33, "shopping"), (49.67, "groceries", False, "milk and eggs"))
        assert [(x["amount"], x["category"], x["note"]) for x in out["lines"]] == [
            (70.33, "shopping", ""), (49.67, "groceries", "milk and eggs")]
        assert out["split"] and out["undo"]
        row = store.transaction(conn, "target")
        # The purchase itself is untouched: its category is what Undo returns to.
        assert (row["amount"], row["category"], row["split"]) == (120.0, "shopping", 1)
        # And it counts as looked over, as a category you chose does.
        assert row["looked_at"] and row["guess"] == 0


class TestEveryTotalReadsTheLines:
    def test_spending_categories_and_totals(self, conn, world):
        before = views.spending(conn, "2026-10", TODAY)
        split(conn, "target", (70, "shopping"), (50, "groceries"))
        after = views.spending(conn, "2026-10", TODAY)
        cats = by_id(after["categories"])
        assert cats["shopping"]["spent"] == 70.0 and cats["groceries"]["spent"] == 50.0
        assert after["total"] == before["total"]
        assert after["history"][-1]["spent"] == before["history"][-1]["spent"]
        # The calendar and the pace line add up the same.
        assert sum(d["spent"] for d in views.days(conn, "2026-10", TODAY)["days"]) == after["total"]
        assert views.pace(conn, TODAY)["spent"][-1] == after["total"]

    def test_a_bills_line_leaves_spending_for_bills(self, conn, world):
        split(conn, "target", (100, "shopping"), (20, "phone"))
        s = views.spending(conn, "2026-10", TODAY)
        assert by_id(s["categories"])["shopping"]["spent"] == 100.0
        assert s["bills"]["spent"] == 20.0
        assert [t["id"] for t in s["bills"]["types"]] == ["phone"]
        flow = views.flow(conn, "2026-10", TODAY)
        assert flow["bills"] == 20.0
        # The Sankey still balances against cash flow's money out.
        assert round(flow["bills"] + flow["bought"] - flow["refunds"], 2) == insights._flows(
            conn, date(2026, 10, 1), TODAY)["out"]

    def test_the_category_sheet(self, conn, world):
        split(conn, "target", (70, "shopping"), (50, "groceries"))
        year = views.category_year(conn, "groceries", "2026-10", TODAY)
        assert year["history"][-1]["spent"] == 50.0
        assert [s["name"] for s in year["shops"]] == ["Target"]
        bought = views.category_purchases(conn, "groceries", "2026-10")
        assert bought["items"] == [{"id": "target", "date": "2026-10-10", "amount": 50.0, "category": "groceries",
                                    "category_name": "Groceries", "pending": False, "private": False,
                                    "name": "Target", "line": 2}]
        assert (bought["count"], bought["spent"]) == (1, 50.0)

    def test_two_lines_in_one_category_are_one_purchase_there(self, conn, world):
        split(conn, "dinner", (40, "restaurants"), (40, "restaurants", True))
        shop = [s for s in views.shops(conn, "2026-10", "eating_out") if s["name"] == "Carbone"][0]
        assert (shop["spent"], shop["count"]) == (80.0, 1)
        bought = views.category_purchases(conn, "eating_out", "2026-10")
        assert bought["count"] == 2 and len(bought["items"]) == 3      # coffee, and dinner's two lines

    def test_month_review_and_its_archive(self, conn, world):
        before = insights.month_review(conn, "2026-10", date(2026, 11, 2))
        split(conn, "target", (100, "shopping"), (20, "phone"))
        after = insights.month_review(conn, "2026-10", date(2026, 11, 2))
        assert after["spent"] == round(before["spent"] - 20, 2)
        assert {b["id"]: b["amount"] for b in after["biggest"]}["target"] == 100.0
        months = insights.review_months(conn, date(2026, 11, 2))["items"]
        assert months[0] == {"month": "2026-10", "spent": after["spent"], "purchases": 4}

    def test_targets_carry_by_line(self, conn, world):
        conn.execute("UPDATE categories SET target = 100, rollover = 1, rollover_since = '2026-10', "
                     "rollover_carry = 0 WHERE id = 'shopping'")
        split(conn, "target", (70, "shopping"), (50, "groceries"))
        spend = insights.MonthlySpend(conn)
        assert spend("2026-10", "shopping") == 70.0
        cat = conn.execute("SELECT * FROM categories WHERE id = 'shopping'").fetchone()
        assert insights.carried(cat, "2026-11", spend) == 30.0

    def test_a_trip_counts_its_categories_by_line(self, conn, world):
        conn.execute("INSERT INTO trips (name, start, end, source) VALUES ('Away', '2026-10-09', '2026-10-11', 'you')")
        split(conn, "target", (70, "shopping"), (50, "travel"))
        trip = insights.trips(conn)["items"][0]
        assert {c["id"]: c["total"] for c in trip["categories"]} == {"shopping": 70.0, "travel": 50.0}
        assert trip["during"] == 120.0

    def test_recurring_detection_keeps_the_whole_charge(self, conn, world):
        ids = insert(conn, *[plaid_tx(world["card"], 15.99, "2026-{:02d}-03".format(m), merchant="Spotify",
                                      primary="ENTERTAINMENT", detailed="ENTERTAINMENT_MUSIC_AND_AUDIO")
                             for m in (7, 8, 9, 10)])
        split(conn, ids[-1], (8, "entertainment"), (7.99, "entertainment", True))
        recurring.detect(conn, TODAY)
        stream = conn.execute("SELECT * FROM recurring WHERE name LIKE 'Spotify%'").fetchone()
        assert stream["last_amount"] == 15.99 and stream["count"] == 4


class TestActivity:
    def test_listed_once_with_a_split_mark(self, conn, world):
        split(conn, "target", (70, "shopping"), (50, "groceries"))
        page = views.activity(conn)
        assert [t["id"] for t in page["items"]].count("target") == 1
        assert by_id(page["items"])["target"]["split"] == 1
        assert by_id(page["items"])["coffee"]["split"] == 0
        assert page["summary"]["count"] == 4
        assert page["summary"]["spent"] == round(120 + 80 + 5.5 + 186, 2)

    def test_a_category_filter_finds_it_by_any_line_and_adds_up_only_those(self, conn, world):
        split(conn, "target", (70, "shopping"), (50, "groceries"))
        page = views.activity(conn, category="groceries")
        assert [t["id"] for t in page["items"]] == ["target"]
        assert (page["summary"]["count"], page["summary"]["spent"]) == (1, 50.0)
        assert [t["id"] for t in views.activity(conn, category="shopping")["items"]] == ["target"]

    def test_export_is_a_row_per_line_and_adds_up(self, conn, world):
        split(conn, "target", (70, "shopping"), (50, "groceries", False, "milk and eggs"))
        rows = views.export_rows(conn)
        target = [r for r in rows if r[1] == "Target"]
        assert [(r[2], r[3], r[6], r[8]) for r in target] == [(-70.0, "Shopping", "", "1 of 2"),
                                                            (-50.0, "Groceries", "milk and eggs", "2 of 2")]
        assert round(sum(r[2] for r in rows), 2) == -round(120 + 80 + 5.5 + 186, 2)
        only = views.export_rows(conn, category="groceries")
        assert [(r[1], r[2]) for r in only] == [("Target", -50.0)]

    def test_a_selections_category_leaves_a_split_purchase_its_lines(self, conn, world):
        split(conn, "target", (70, "shopping"), (50, "groceries"))
        out = batch.set_category(conn, ["target", "coffee"], "other")
        assert (out["changed"], out["kept_split"]) == (1, 1)
        assert store.transaction(conn, "target")["category"] == "shopping"
        assert by_id(views.spending(conn, "2026-10", TODAY)["categories"])["groceries"]["spent"] == 50.0


class TestWithThePartner:
    def test_fifty_fifty_shows_her_half_as_shared(self, conn, world):
        split(conn, "dinner", (40, "restaurants"), (40, "restaurants", True, "Sam's half"))
        shared = views.with_partner(conn, "2026-10", TODAY)["shared"]
        assert (shared["total"], shared["count"]) == (40.0, 1)
        # Her line is her half already: halving shared purchases doesn't halve it again.
        db.set_setting(conn, "split_shared", "on")
        conn.execute("UPDATE transactions SET shared = 1 WHERE id = 'coffee'")
        shared = views.with_partner(conn, "2026-10", TODAY)["shared"]
        assert (shared["total"], shared["count"], shared["half"]) == (45.5, 2, 42.75)
        # And the Shared with the partner list finds it.
        assert {t["id"] for t in views.activity(conn, flag="shared")["items"]} == {"dinner", "coffee"}
        assert views.activity(conn, flag="shared")["summary"]["spent"] == 45.5

    def test_the_purchases_own_shared_switch_waits_while_split(self, conn, world):
        conn.execute("UPDATE transactions SET shared = 1 WHERE id = 'dinner'")
        split(conn, "dinner", (40, "restaurants"), (40, "restaurants"))
        assert views.with_partner(conn, "2026-10", TODAY)["shared"]["count"] == 0


class TestUndo:
    def test_undo_gives_back_the_purchase_as_it_was(self, conn, world):
        before = dict(store.transaction(conn, "target"))
        out = split(conn, "target", (70, "shopping"), (50, "groceries"))
        assert batch.undo(conn, out["undo"])["restored"] == 1
        after = dict(store.transaction(conn, "target"))
        assert splits.raw(conn, "target") == []
        assert after == dict(before, split=0)
        assert by_id(views.spending(conn, "2026-10", TODAY)["categories"])["shopping"]["spent"] == 120.0

    def test_undo_of_a_change_puts_back_the_lines_before(self, conn, world):
        split(conn, "target", (70, "shopping"), (50, "groceries"))
        again = split(conn, "target", (60, "shopping"), (30, "groceries"), (30, "home"))
        batch.undo(conn, again["undo"])
        assert [(x["amount"], x["category"]) for x in splits.raw(conn, "target")] == [
            (70.0, "shopping"), (50.0, "groceries")]

    def test_undo_leaves_a_later_change_alone(self, conn, world):
        first = split(conn, "target", (70, "shopping"), (50, "groceries"))
        split(conn, "target", (60, "shopping"), (60, "groceries"))
        assert batch.undo(conn, first["undo"])["restored"] == 0
        assert [x["amount"] for x in splits.raw(conn, "target")] == [60.0, 60.0]

    def test_unsplit_and_its_undo(self, conn, world):
        split(conn, "target", (70, "shopping"), (50, "groceries"))
        out = splits.set_lines(conn, "target", [])
        assert out["lines"] == [] and not out["split"]
        batch.undo(conn, out["undo"])
        assert len(splits.raw(conn, "target")) == 2


class TestTheBankChangesIt:
    def test_a_new_amount_keeps_each_lines_share(self, conn, world):
        split(conn, "dinner", (40, "restaurants"), (40, "restaurants", True))
        insert(conn, plaid_tx(world["card"], 96.01, "2026-10-12", merchant="Carbone", primary="FOOD_AND_DRINK",
                              detailed="FOOD_AND_DRINK_RESTAURANT", tx_id="dinner"))
        assert [x["amount"] for x in splits.raw(conn, "dinner")] == [48.01, 48.0]

    def test_a_pending_charges_lines_go_with_it_when_it_posts(self, conn, world):
        insert(conn, plaid_tx(world["card"], 50.0, "2026-10-29", merchant="Joe's Pizza", tx_id="pend", pending=True))
        split(conn, "pend", (25, "restaurants"), (25, "restaurants", True))
        insert(conn, plaid_tx(world["card"], 60.0, "2026-10-30", merchant="Joe's Pizza", tx_id="posted",
                              pending_id="pend"))
        assert splits.raw(conn, "pend") == []
        assert [(x["amount"], x["shared"]) for x in splits.raw(conn, "posted")] == [(30.0, False), (30.0, True)]


    def test_what_you_chose_for_the_lines_outlives_the_banks_second_thoughts(self, conn, world):
        """The bank calls it a card payment now: a purchase you split is not sorted again."""
        payment = "UPDATE transactions SET pfc_primary = 'LOAN_PAYMENTS', pfc_detailed = " \
                  "'LOAN_PAYMENTS_CREDIT_CARD_PAYMENT' WHERE id IN ('target', 'dinner')"
        split(conn, "target", (70, "shopping"), (50, "groceries"))
        conn.execute(payment)
        assert sorting.unsort_for_resort(conn, ["target", "dinner"]) == ["dinner"]
        assert store.transaction(conn, "target")["category"] == "shopping"

    def test_a_split_pending_charge_keeps_its_category_when_it_posts(self, conn, world):
        """Nobody chose the category, and it no longer counts as looked over: the split alone keeps it."""
        insert(conn, plaid_tx(world["card"], 50.0, "2026-10-29", merchant="Joe's Pizza", tx_id="pend", pending=True))
        conn.execute("UPDATE transactions SET category = 'restaurants', category_source = 'claude' WHERE id = 'pend'")
        split(conn, "pend", (25, "restaurants"), (25, "restaurants", True))
        conn.execute("UPDATE transactions SET looked_at = NULL WHERE id = 'pend'")
        insert(conn, plaid_tx(world["card"], 50.0, "2026-10-30", merchant="Joe's Pizza", tx_id="posted",
                              pending_id="pend"))
        assert store.transaction(conn, "posted")["category"] == "restaurants"

class TestPrivate:
    def test_its_lines_show_by_its_label_and_never_their_notes(self, conn, world, client):
        split(conn, "ring", (100, "gifts", False, "the one with the sapphire"), (86, "shopping"))
        answer = client.get("/api/money/transactions/ring/split")
        assert answer.status_code == 200
        body = answer.json()
        assert [x["note"] for x in body["lines"]] == [None, None]
        assert "sapphire" not in answer.text and "catbird" not in answer.text.lower()
        bought = views.category_purchases(conn, "gifts", "2026-10")
        assert [(x["name"], x["amount"]) for x in bought["items"]] == [("Private purchase", 100.0)]

    def test_a_resave_without_notes_keeps_them(self, conn, world):
        split(conn, "ring", (100, "gifts", False, "the one with the sapphire"), (86, "shopping"))
        splits.set_lines(conn, "ring", [{"amount": 90, "category": "gifts"}, {"amount": 96, "category": "shopping"}])
        assert splits.raw(conn, "ring")[0]["note"] == "the one with the sapphire"

    def test_claude_sees_no_line_of_a_private_purchase(self, conn, world):
        split(conn, "ring", (100, "gifts", False, "the one with the sapphire"), (86, "shopping"))
        split(conn, "target", (70, "shopping"), (50, "groceries", False, "milk and eggs"))
        seen = json.dumps([
            agent.t_spending(conn, {"start": "2026-10-01", "end": "2026-10-31"}, TODAY),
            agent.t_purchases(conn, {"start": "2026-10-01", "end": "2026-10-31", "limit": 50}, TODAY),
            agent.t_top_shops(conn, {"start": "2026-10-01", "end": "2026-10-31"}, TODAY),
        ]).lower()
        for word in ("catbird", "sapphire", "christmas", "milk and eggs"):
            assert word not in seen
        spent = agent.t_spending(conn, {"start": "2026-10-01", "end": "2026-10-31"}, TODAY)
        assert {c["category"]: c["spent"] for c in spent["categories"]}["Groceries"] == 50.0


class TestRoutes:
    def test_split_and_undo_by_route(self, client, conn, world):
        answer = client.put("/api/money/transactions/target/split", json={"lines": [
            {"amount": 60, "category": "shopping"}, {"amount": 60, "category": "home", "note": "lamp"}]})
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert body["transaction"]["split"] == 1
        assert [x["category_name"] for x in body["lines"]] == ["Shopping", "Home"]
        bad = client.put("/api/money/transactions/target/split", json={"lines": [
            {"amount": 60, "category": "shopping"}, {"amount": 50, "category": "home"}]})
        assert bad.status_code == 400 and "add up" in bad.json()["detail"]
        assert client.put("/api/money/transactions/nope/split", json={"lines": []}).status_code == 404
        undone = client.post("/api/money/transactions/target/split/undo", json={"undo": body["undo"]})
        assert undone.status_code == 200, undone.text
        assert undone.json()["lines"] == [] and undone.json()["transaction"]["split"] == 0

    def test_income_isnt_split(self, client, conn, world):
        conn.execute("UPDATE transactions SET kind = 'income' WHERE id = 'coffee'")
        conn.commit()
        answer = client.put("/api/money/transactions/coffee/split", json={"lines": [
            {"amount": 2.75, "category": "coffee"}, {"amount": 2.75, "category": "coffee"}]})
        assert answer.status_code == 400

    def test_the_export_says_split(self, client, conn, world):
        split(conn, "target", (70, "shopping"), (50, "groceries"))
        answer = client.post("/api/money/activity/export", json={}, params={"today": "2026-11-07"})
        table = list(csv.reader(io.StringIO(answer.json()["csv"])))
        assert table[0][8] == "split"
        assert sorted(r[8] for r in table[1:] if r[1] == "Target") == ["1 of 2", "2 of 2"]


class TestWithRenamedShops:
    def test_a_split_purchase_shows_its_shops_name_and_its_own(self, conn, world):
        """Renamed shops (migration 018) read the same through the lines."""
        key = conn.execute("SELECT merchant_key FROM transactions WHERE id = 'target'").fetchone()[0]
        conn.execute("INSERT INTO shop_names (merchant_key, name) VALUES (?, 'Target (Atlantic Ave)')", (key,))
        split(conn, "target", (70, "shopping"), (50, "groceries"))
        assert [x["name"] for x in views.category_purchases(conn, "groceries", "2026-10")["items"]] == [
            "Target (Atlantic Ave)"]
        assert [s["name"] for s in views.category_year(conn, "groceries", "2026-10", TODAY)["shops"]] == [
            "Target (Atlantic Ave)"]
        conn.execute("UPDATE transactions SET own_name = 'Dorm stuff' WHERE id = 'target'")
        assert {r[1] for r in views.export_rows(conn) if r[8]} == {"Dorm stuff"}
        assert views.category_purchases(conn, "shopping", "2026-10")["items"][0]["name"] == "Dorm stuff"
