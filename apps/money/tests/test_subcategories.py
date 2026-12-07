"""Optional subcategories (2026-11-06: "better classify some of the
bills (rent, internet, cell phone, etc.)" and "optional subcategories would
be great for some of the options").

A subcategory counts in its parent everywhere a top-level category is shown;
filtering by a parent includes its types, by a type is that type alone.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, categories, db, insights, recurring, signals, sorting, store, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import migrate

TODAY = date(2026, 11, 20)

INTERNET = dict(merchant="Spectrum", primary="RENT_AND_UTILITIES", detailed="RENT_AND_UTILITIES_INTERNET_AND_CABLE")
RENT = dict(merchant="Harbor Properties", primary="RENT_AND_UTILITIES", detailed="RENT_AND_UTILITIES_RENT")
COFFEE = dict(merchant="Blue Bottle", primary="FOOD_AND_DRINK", detailed="FOOD_AND_DRINK_COFFEE")
DINNER = dict(merchant="Lilia", primary="FOOD_AND_DRINK", detailed="FOOD_AND_DRINK_RESTAURANT")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")


def _put(conn, account, amount, day, category, source="plaid", **shop):
    """A purchase filed under `category` by `source`, as if sorted then."""
    [tx] = insert(conn, plaid_tx(account, amount, day, **shop))
    conn.execute("UPDATE transactions SET kind = 'spend', category = ?, category_source = ? WHERE id = ?",
                 (category, source, tx))
    conn.commit()
    return tx


def _cat(conn, tx):
    return store.transaction(conn, tx)["category"]


# ── The model ────────────────────────────────────────────────────────────────

def test_the_migration_seeds_types_and_leaves_what_was_there(tmp_path, monkeypatch):
    before = tmp_path / "before"
    before.mkdir()
    for name in os.listdir(db.MIGRATIONS_DIR):
        if name.endswith(".sql") and name < "010":
            shutil.copy(os.path.join(db.MIGRATIONS_DIR, name), str(before / name))
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.row_factory = sqlite3.Row
    migrate.run(old, str(before))
    old.execute("UPDATE categories SET name = 'Food out', target = 600 WHERE id = 'eating_out'")
    old.execute("INSERT INTO logins (id, item_id, institution_name, kind, token) VALUES (1, 'i', 'Bank', 'bank', 'x')")
    store.upsert_accounts(old, 1, [{"account_id": "card", "name": "Card", "official_name": None, "mask": "1",
                                    "type": "credit", "subtype": "credit card",
                                    "balances": {"current": 1, "available": 1, "limit": None}}])
    store.upsert_transactions(old, [plaid_tx("card", 6, "2026-11-02", tx_id="mine", **COFFEE),
                                    plaid_tx("card", 7, "2026-11-03", tx_id="bank", **COFFEE),
                                    plaid_tx("card", 90, "2026-11-04", tx_id="bill", **INTERNET)])
    old.execute("UPDATE transactions SET category = 'eating_out', category_source = 'you' WHERE id = 'mine'")
    old.execute("UPDATE transactions SET category = 'eating_out', category_source = 'plaid' WHERE id = 'bank'")
    old.execute("UPDATE transactions SET category = 'bills', category_source = 'claude' WHERE id = 'bill'")
    old.commit()
    cats_before = [tuple(r) for r in old.execute("SELECT * FROM categories ORDER BY id")]
    old.close()

    monkeypatch.setattr(db, "DB_PATH", path)
    db.migrate_only()
    conn = db.connect()
    try:
        after = {r["id"]: r for r in conn.execute("SELECT * FROM categories")}
        # Every category that was there is as it was, with no parent.
        for row in cats_before:
            assert tuple(after[row[0]])[:len(row)] == row and after[row[0]]["parent"] is None
        assert after["eating_out"]["name"] == "Food out" and after["eating_out"]["target"] == 600
        kids = {r["id"]: (r["parent"], r["kind"]) for r in after.values() if r["parent"]}
        assert kids["internet"] == ("bills", "bills") and kids["coffee"] == ("eating_out", "spend")
        assert kids["gym"] == ("health", "spend") and kids["car"] == ("transport", "spend")
        # Migration 010's eighteen, and Pets' three from 031.
        assert len(kids) == 21 and {k for k, v in kids.items() if v[0] == 'pets'} == {'vet', 'pet_care', 'pet_supplies'}
        # Applying it refined once: the bank's label moved Plaid's and
        # Claude's, never yours.
        got = {r["id"]: (r["category"], r["category_source"]) for r in conn.execute("SELECT * FROM transactions")}
        assert got == {"mine": ("eating_out", "you"), "bank": ("coffee", "plaid"), "bill": ("internet", "claude")}
    finally:
        conn.close()


def test_a_type_sits_under_a_top_level_category_and_has_its_kind(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO categories (id, name, kind, parent) VALUES ('fiber', 'Fiber', 'bills', 'internet')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO categories (id, name, kind, parent) VALUES ('cafe', 'Cafe', 'bills', 'eating_out')")


# ── Plaid's labels ───────────────────────────────────────────────────────────

def test_every_mapped_category_exists_and_the_bills_land_in_their_types(conn):
    ids = {r["id"] for r in conn.execute("SELECT id FROM categories")}
    assert set(categories.DETAILED.values()) <= ids
    assert set(categories.PRIMARY.values()) <= ids
    assert categories.from_plaid("RENT_AND_UTILITIES", "RENT_AND_UTILITIES_TELEPHONE") == ("spend", "phone")
    assert categories.from_plaid("RENT_AND_UTILITIES", "RENT_AND_UTILITIES_WATER") == ("spend", "utilities")
    assert categories.from_plaid("LOAN_PAYMENTS", "LOAN_PAYMENTS_STUDENT_LOAN_PAYMENT") == ("spend", "loans")
    assert categories.from_plaid("BANK_FEES", "BANK_FEES_ATM_FEES") == ("spend", "bank_fees")
    assert categories.from_plaid("PERSONAL_CARE", "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS") == ("spend", "gym")
    assert categories.from_plaid("MEDICAL", "MEDICAL_DENTAL_CARE") == ("spend", "doctor")
    assert categories.from_plaid("TRANSPORTATION", "TRANSPORTATION_TOLLS") == ("spend", "car")
    # Unchanged: buy now pay later is shopping, a card payment is no purchase.
    assert categories.from_plaid("LOAN_PAYMENTS", "LOAN_PAYMENTS_BNPL") == ("spend", "shopping")
    assert categories.from_plaid("LOAN_PAYMENTS", "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT") == ("card_payment", None)


def test_a_hidden_type_files_as_its_parent(conn, card):
    conn.execute("UPDATE categories SET hidden = 1 WHERE id = 'coffee'")
    [tx] = insert(conn, plaid_tx(card, 5, "2026-11-02", **COFFEE))
    sorting.sort_new(conn, [tx], claude=False)
    assert _cat(conn, tx) == "eating_out"


def test_claude_is_offered_the_types_by_name(conn, card):
    [tx] = insert(conn, plaid_tx(card, 5, "2026-11-02", **COFFEE))
    prompt = sorting.prompt_for(conn, sorting._rows(conn, [tx]))
    assert "  internet: Internet and TV (a type of Bills)" in prompt
    assert prompt.index("  eating_out: Eating out") < prompt.index("  coffee: Coffee") < prompt.index("  groceries:")


# ── Refining what is there ───────────────────────────────────────────────────

def test_refining_moves_only_what_the_bank_labeled_and_nobody_chose(conn, card):
    moved = {src: _put(conn, card, 5, "2026-11-02", "eating_out", src, **COFFEE)
             for src in ("plaid", "claude", "memory", "none")}
    kept = {src: _put(conn, card, 5, "2026-11-02", "eating_out", src, **COFFEE) for src in ("you", "rule", "plan")}
    elsewhere = _put(conn, card, 5, "2026-11-02", "shopping", "plaid", **COFFEE)      # never across parents
    unlabeled = _put(conn, card, 5, "2026-11-02", "eating_out", "plaid", merchant="Kiosk",
                     primary="FOOD_AND_DRINK", detailed="FOOD_AND_DRINK_OTHER_FOOD_AND_DRINK")
    bill = _put(conn, card, 2400, "2026-11-01", "bills", "claude", **RENT)
    typed = _put(conn, card, 40, "2026-11-03", "restaurants", "plaid", **COFFEE)     # already a type: stays

    assert sorting.refine_subcategories(conn) == 5
    assert {_cat(conn, t) for t in moved.values()} == {"coffee"}
    assert {_cat(conn, t) for t in kept.values()} == {"eating_out"}
    assert (_cat(conn, elsewhere), _cat(conn, unlabeled), _cat(conn, bill), _cat(conn, typed)) == (
        "shopping", "eating_out", "rent", "restaurants")
    # Its source and reason stay: what sorted it hasn't changed.
    assert store.transaction(conn, moved["claude"])["category_source"] == "claude"
    assert sorting.refine_subcategories(conn) == 0                                    # idempotent


def test_refining_skips_a_hidden_type_and_can_be_narrowed(conn, card):
    conn.execute("UPDATE categories SET hidden = 1 WHERE id = 'rent'")
    rent = _put(conn, card, 2400, "2026-11-01", "bills", "plaid", **RENT)
    a = _put(conn, card, 5, "2026-11-02", "eating_out", "plaid", **COFFEE)
    b = _put(conn, card, 5, "2026-11-02", "eating_out", "plaid", **COFFEE)
    assert sorting.refine_subcategories(conn, [a]) == 1
    assert (_cat(conn, rent), _cat(conn, a), _cat(conn, b)) == ("bills", "coffee", "eating_out")
    assert sorting.refine_subcategories(conn, []) == 0


def test_memory_of_a_parent_is_narrowed_by_the_banks_label(conn, card):
    conn.execute("INSERT INTO choices (merchant_key, category, n, last_at) VALUES "
                 "('e:ent-blue-bottle', 'eating_out', 3, '2026-11-01')")
    [tx] = insert(conn, plaid_tx(card, 5, "2026-11-02", **COFFEE))
    sorting.sort_new(conn, [tx], claude=False)
    row = store.transaction(conn, tx)
    assert (row["category"], row["category_source"]) == ("coffee", "memory")


# ── Counting in the parent ───────────────────────────────────────────────────

def _month(conn, card):
    """October: coffee $10, dinner $90, eating out of no type $20, internet
    $80, rent $2,400. November: coffee $5, internet $85."""
    for amount, day, cat, shop in ((10, "2026-10-02", "coffee", COFFEE), (90, "2026-10-03", "restaurants", DINNER),
                                   (20, "2026-10-04", "eating_out", DINNER), (80, "2026-10-05", "internet", INTERNET),
                                   (2400, "2026-10-01", "rent", RENT), (5, "2026-11-02", "coffee", COFFEE),
                                   (85, "2026-11-05", "internet", INTERNET)):
        _put(conn, card, amount, day, cat, **shop)


def test_spending_counts_types_in_their_parent_and_shows_bills_by_type(conn, card):
    _month(conn, card)
    s = views.spending(conn, "2026-10", TODAY)
    rows = {c["id"]: c for c in s["categories"]}
    assert set(rows) == {"eating_out"} and rows["eating_out"]["spent"] == 120
    assert s["total"] == 120                                   # bills stay out of Spending
    assert s["bills"]["spent"] == 2480 and s["bills"]["id"] == "bills"
    assert [(t["id"], t["name"], t["spent"]) for t in s["bills"]["types"]] == [
        ("rent", "Rent", 2400), ("internet", "Internet and TV", 80)]
    nov = views.spending(conn, "2026-11", TODAY)
    assert {c["id"]: c["usual"] for c in nov["categories"]}["eating_out"] == round(120 / 1 * 20 / 30, 2)
    internet = next(t for t in nov["bills"]["types"] if t["id"] == "internet")
    assert internet["spent"] == 85 and internet["usual"] == 80          # a whole month: bills come on their day


def test_a_parents_own_bills_are_no_type(conn, card):
    _put(conn, card, 30, "2026-10-05", "bills", "you", **INTERNET)
    _put(conn, card, 80, "2026-10-05", "internet", **INTERNET)
    s = views.spending(conn, "2026-10", TODAY)
    assert [(t["name"], t["spent"]) for t in s["bills"]["types"]] == [("Internet and TV", 80), (views.NO_TYPE, 30)]


def test_a_target_and_its_rollover_cover_the_types(conn, card):
    _month(conn, card)
    conn.execute("UPDATE categories SET target = 150, rollover = 1, rollover_since = '2026-10' WHERE id = 'eating_out'")
    nov = {c["id"]: c for c in views.spending(conn, "2026-11", TODAY)["categories"]}
    assert nov["eating_out"]["spent"] == 5 and nov["eating_out"]["carried"] == 30      # 150 less 120
    assert insights.MonthlySpend(conn)("2026-10", "eating_out") == 120


def test_a_pace_alert_counts_a_types_purchases_in_its_parent(conn, card):
    conn.execute("UPDATE categories SET target = 100 WHERE id = 'eating_out'")
    _put(conn, card, 95, "2026-11-06", "coffee", **COFFEE)
    alerts = signals.pace(conn, date(2026, 11, 10))
    assert len(alerts) == 1 and alerts[0]["title"].startswith("Eating out: $95 of $100")


def test_where_it_went_fans_bills_out_by_type(conn, card):
    _month(conn, card)
    f = views.flow(conn, "2026-10", TODAY)
    assert f["bills"] == 2480
    assert [(b["id"], b["spent"]) for b in f["bill_types"]] == [("rent", 2400), ("internet", 80)]
    assert [(c["id"], c["spent"]) for c in f["categories"]] == [("eating_out", 120)]
    assert f["income"] + f["refunds"] + f["from_before"] == pytest.approx(
        f["bills"] + f["bought"] + f["saving"] + f["left"])


def test_where_it_went_draws_a_bill_refund_as_money_back(conn, card):
    _put(conn, card, 80, "2026-10-05", "internet", **INTERNET)
    _put(conn, card, 2400, "2026-10-01", "rent", **RENT)
    refund = _put(conn, card, -100, "2026-10-09", "internet", **INTERNET)
    conn.execute("UPDATE transactions SET kind = 'refund' WHERE id = ?", (refund,))
    f = views.flow(conn, "2026-10", TODAY)
    assert f["bills"] == 2400 and f["refunds"] == 20
    assert f["income"] + f["refunds"] + f["from_before"] == pytest.approx(
        f["bills"] + f["bought"] + f["saving"] + f["left"])


def test_a_categorys_year_includes_its_types_and_bills_have_one(conn, card):
    _month(conn, card)
    year = views.category_year(conn, "eating_out", "2026-10", TODAY)
    assert year["history"][-1]["spent"] == 120 and year["parent"] is None
    assert [(t["name"], t["spent"]) for t in year["types"]] == [("Restaurants", 90), (views.NO_TYPE, 20), ("Coffee", 10)]
    assert {s["name"] for s in year["shops"]} == {"Lilia", "Blue Bottle"}
    coffee = views.category_year(conn, "coffee", "2026-10", TODAY)
    assert coffee["history"][-1]["spent"] == 10 and coffee["types"] == []
    assert coffee["parent"] == {"id": "eating_out", "name": "Eating out"}
    bills = views.category_year(conn, "bills", "2026-10", TODAY)       # kind bills, which Spending leaves out
    assert bills["history"][-1]["spent"] == 2480 and [t["id"] for t in bills["types"]] == ["rent", "internet"]
    internet = views.category_year(conn, "internet", "2026-11", TODAY)
    assert [h["spent"] for h in internet["history"][-2:]] == [80, 85] and internet["average"] == 80
    assert internet["shops"] == [{"name": "Spectrum", "spent": 85, "count": 1, "private": False, "key": "e:ent-spectrum"}]


def test_filtering_by_a_parent_includes_its_types_and_by_a_type_is_that_type(conn, card):
    _month(conn, card)
    def ids(category):
        return {i["category"] for i in views.activity(conn, category=category)["items"]}

    assert ids("eating_out") == {"coffee", "restaurants", "eating_out"}
    assert ids("coffee") == {"coffee"}
    assert ids("bills") == {"rent", "internet"}
    assert views.activity(conn, category="bills", start="2026-10-01", end="2026-10-31")["summary"]["spent"] == 2480


def test_a_trip_counts_coffee_in_eating_out(conn, card):
    _month(conn, card)
    conn.execute("INSERT INTO trips (name, start, end) VALUES ('Fall', '2026-10-01', '2026-10-31')")
    trip = insights.trips(conn)["items"][0]
    assert {c["name"]: c["total"] for c in trip["categories"]}["Eating out"] == 120


def test_a_stream_filed_under_a_bill_type_is_a_bill(conn):
    checking = add_account(conn, add_login(conn, "Chase"), "chk", "depository", "checking")
    for day in ("2026-07-05", "2026-08-05", "2026-09-05", "2026-10-05"):
        # A shop Plaid calls general services, filed by hand under Phone.
        _put(conn, checking, 61.0, day, "phone", "you", merchant="Mint Mobile", primary="GENERAL_SERVICES",
             detailed="GENERAL_SERVICES_OTHER_GENERAL_SERVICES")
    recurring.detect(conn, date(2026, 10, 20))
    stream = conn.execute("SELECT kind FROM recurring WHERE merchant_key = 'e:ent-mint-mobile'").fetchone()
    assert stream["kind"] == "bill"


def test_ask_money_sees_types_and_bills_but_never_a_private_purchase(conn, card):
    _month(conn, card)
    secret = _put(conn, card, 300, "2026-10-08", "coffee", **COFFEE)
    conn.execute("UPDATE transactions SET private = 1 WHERE id = ?", (secret,))
    out = agent.t_spending(conn, {"start": "2026-10-01", "end": "2026-10-31"}, TODAY)
    eating = next(c for c in out["categories"] if c["category"] == "Eating out")
    assert eating["spent"] == 120
    assert {t["type"]: t["spent"] for t in eating["types"]} == {"Restaurants": 90, "Coffee": 10, views.NO_TYPE: 20}
    assert out["bills"][0]["category"] == "Bills" and out["bills"][0]["spent"] == 2480
    found = agent.t_purchases(conn, {"start": "2026-10-01", "end": "2026-10-31", "category": "bills"}, TODAY)
    assert sorted(p["amount"] for p in found["purchases"]) == [80, 2400]
    shops = agent.t_top_shops(conn, {"start": "2026-10-01", "end": "2026-10-31", "category": "eating_out"}, TODAY)
    assert {s["shop"]: s["spent"] for s in shops["shops"]} == {"Lilia": 110, "Blue Bottle": 10}
    cats = {c["id"]: c for c in agent.t_categories(conn, {}, TODAY)}
    assert cats["internet"]["subcategory_of"] == "bills" and cats["bills"]["subcategory_of"] is None


# ── The routes ───────────────────────────────────────────────────────────────

def test_categories_list_each_parent_then_its_types(client):
    items = client.get("/api/money/categories").json()["items"]
    order = [c["id"] for c in items]
    assert order[:6] == ["eating_out", "restaurants", "coffee", "takeout", "bars", "groceries"]
    assert order.index("bills") < order.index("rent") < order.index("bank_fees") < order.index("saving")
    by_id = {c["id"]: c for c in items}
    assert by_id["bills"]["children"][:2] == ["rent", "utilities"] and by_id["groceries"]["children"] == []
    assert by_id["phone"]["parent"] == "bills" and "children" not in by_id["phone"]


def test_adding_a_type(client):
    made = client.post("/api/money/categories", json={"name": "  Car insurance ", "parent": "bills"})
    assert made.status_code == 200
    assert {k: made.json()[k] for k in ("id", "name", "kind", "parent")} == {
        "id": "car_insurance", "name": "Car insurance", "kind": "bills", "parent": "bills"}
    again = client.post("/api/money/categories", json={"name": "Car", "parent": "groceries"}).json()
    assert again["id"] == "car_2" and again["kind"] == "spend"            # "car" is Transport's
    items = [c["id"] for c in client.get("/api/money/categories").json()["items"]]
    assert items.index("bank_fees") < items.index("car_insurance") < items.index("saving")


@pytest.mark.parametrize("body", [
    # No parent is a new top-level category now (roadmap N23, test_batch3).
    {"name": "Fiber", "parent": "nowhere"},              # a missing parent
    {"name": "Fiber", "parent": "internet"},             # two levels
    {"name": "", "parent": "bills"},                     # no name
    {"name": "internet and tv", "parent": "bills"},      # already there
])
def test_adding_a_type_refuses(client, body):
    assert client.post("/api/money/categories", json=body).status_code == 400


def test_a_types_target_is_its_parents(client):
    assert client.patch("/api/money/categories/coffee", json={"target": 50}).status_code == 400
    assert client.patch("/api/money/categories/coffee", json={"rollover": True}).status_code == 400
    renamed = client.patch("/api/money/categories/coffee", json={"name": "Cafés", "hidden": True}).json()
    assert (renamed["name"], renamed["hidden"]) == ("Cafés", 1)
    assert client.patch("/api/money/categories/eating_out", json={"target": 400}).json()["target"] == 400


def test_a_purchase_a_rule_and_a_name_rule_take_a_type(client, conn, card):
    [tx] = insert(conn, plaid_tx(card, 90, "2026-11-02", **DINNER))
    sorting.sort_new(conn, [tx], claude=False)
    conn.commit()
    r = client.patch("/api/money/transactions/{}".format(tx), json={"category": "takeout"})
    assert r.status_code == 200 and _cat(conn, tx) == "takeout"
    rule = client.post("/api/money/rules", json={"transaction_id": tx, "category": "bars"})
    assert rule.status_code == 200
    assert client.get("/api/money/transactions/{}/rule".format(tx)).json()["rule"]["category_name"] == "Bars"
    named = client.post("/api/money/name-rules", json={"transaction_id": tx, "pattern": "LILIA", "category": "restaurants"})
    assert named.status_code == 200
