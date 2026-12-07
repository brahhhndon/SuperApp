"""A private purchase's category and amount stay out of the partner's category numbers
(2026-11-11, after the pre-deploy review: B2).

The rule: for the partner, a private purchase is in NO category's number, list, share, count or
"left out" note. Its amount may appear only in a category-free place: an overall total, a day, Who
paid, and one 'Private purchases' line with no category. A difference between "the data with the
purchase" and "the data without it" in anything keyed by a category is a leak.

The test builds October with a private groceries purchase ($257.10) and a private internet bill
($70), asks every Money read the partner can reach, removes both purchases, asks again, and requires
that the only differences are the ones the rule allows.
"""

from __future__ import annotations

import json
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import access

TODAY = "2026-11-10"
MONTH = "2026-10"
SECRET_GROCERIES = 257.10
SECRET_BILL = 70.00


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def partner():
    token = access.set_viewer(access.PARTNER)
    yield
    access.reset_viewer(token)


@pytest.fixture
def world(conn):
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", name="Basic")

    def file(amount, day, name, category, merchant, private=False):
        [i] = insert(conn, plaid_tx(chk, amount, day, merchant=merchant, name=name))
        conn.execute("UPDATE transactions SET kind = 'spend', category = ? WHERE id = ?", (category, i))
        if private:
            conn.execute("UPDATE transactions SET private = 1, private_label = 'a surprise', private_source = 'you' "
                         "WHERE id = ?", (i,))
        conn.commit()
        return i

    file(120.00, "2026-10-04", "WHOLE FOODS", "groceries", "Whole Foods")
    file(80.00, "2026-10-12", "TRADER JOES", "groceries", "Trader Joes")
    file(60.00, "2026-10-08", "BLUE BOTTLE", "coffee", "Blue Bottle")
    file(300.00, "2026-10-09", "NOBU", "restaurants", "Nobu")
    file(70.00, "2026-10-06", "FIBER CO", "internet", "Fiber Co")
    file(90.00, "2026-09-12", "WHOLE FOODS", "groceries", "Whole Foods")
    p1 = file(SECRET_GROCERIES, "2026-10-14", "CATBIRD", "groceries", "Catbird", private=True)
    p2 = file(SECRET_BILL, "2026-10-15", "SURPRISE ISP", "internet", "Surprise Isp", private=True)
    return {"private": [p1, p2]}


# Every read the partner can reach that is keyed by a category or carries a total next to one.
READS = [
    "/spending?month={m}&today={t}",
    "/spending?month=2026-07..2026-10&today={t}",
    "/spending/category?category=groceries&month={m}&today={t}",
    "/spending/category?category=bills&month={m}&today={t}",
    "/spending/category?category=internet&month={m}&today={t}",
    "/spending/category/purchases?category=groceries&month={m}",
    "/spending/category/purchases?category=internet&month={m}",
    "/spending/flow?month={m}&today={t}",
    "/spending/shops?month={m}&today={t}",
    "/spending/days?month={m}&today={t}",
    "/who-paid?month={m}&today={t}",
    "/who-paid?month=2026-07..2026-10&today={t}",
    "/activity?category=groceries&start=2026-10-01&end=2026-10-31",
    "/activity?category=internet&start=2026-10-01&end=2026-10-31",
    "/activity?kind=spend&start=2026-10-01&end=2026-10-31",
    "/month-review?month={m}&today={t}",
    "/month-review/months?today={t}",
    "/left-to-spend?today={t}",
    "/overview?today={t}",
    "/categories",
    "/signals",
    "/cashflow?today={t}",
    "/safe?today={t}",
    "/yearly?today={t}",
]

# Where a difference is allowed: category-free totals, a day, a list that names the purchase as 'A
# private purchase' with no category, and the one new 'Private purchases' line. (path regex, per read prefix)
ALLOWED = {
    "/spending?": [r"^total$", r"^history", r"^usual$", r"^private_purchases", r"^current$"],
    "/spending/days": [r"^days\[\d+\]\.spent$"],              # a day's amount, never a category
    "/who-paid": [r"^owners\.\w+\.(spent|count)$", r"^history\[\d+\]\.owners\.\w+\.(spent|count)$"],
    # the purchase itself is listed, as 'A private purchase' with its amount and no category: a row more, and the sums
    "/activity?kind": [r"^(items|summary|count|total|spent|next)\b"],
    "/month-review/months": [r"^items\[\d+\]\.(spent|purchases)$"],
    # category-free: the month's bars and overall usual, the count of new purchases, the day-by-day pace line
    "/overview": [r"^month\.history\[\d+\]\.spent$", r"^month\.usual$", r"^new$", r"^pace\."],
    # /cashflow: last month to the same day can reach the private purchase on Oct 14, so the dotted line
    # (money out by day) and its total move. Both are category-free.
    "/cashflow": [r"^history\[\d+\]\.(out|kept)$", r"^daily\.(this|last)\[\d+\]$", r"^prior\.out$"],
    "/left-to-spend": [r"^(total|left|spent|available|private).*"],
    "/month-review?": [r"^(spent|usual|purchases)$", r"^cashflow\.(out|kept)$"],
    # category-free totals only: `bills` and `bill_types` (a private bill is a category) must not move
    "/spending/flow": [r"^(spending|left|bought|from_before|refunds)$"],
}


def _walk(a, b, path=""):
    """The set of paths where two JSON values differ."""
    if type(a) is not type(b):
        return {path or "$"}
    if isinstance(a, dict):
        out = set()
        for k in set(a) | set(b):
            sub = "{}.{}".format(path, k) if path else str(k)
            if k not in a or k not in b:
                out.add(sub)
            else:
                out |= _walk(a[k], b[k], sub)
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return {path or "$"}
        out = set()
        for i, (x, y) in enumerate(zip(a, b)):
            out |= _walk(x, y, "{}[{}]".format(path, i))
        return out
    return set() if a == b else {path or "$"}


def _allowed(read, path):
    for prefix, patterns in ALLOWED.items():
        if read.startswith(prefix) or read.startswith(prefix.rstrip("?")) and prefix.endswith("?") and False:
            if any(re.match(p, path) for p in patterns):
                return True
    return False


def _normalize(read, doc):
    """Set aside the ONE category-free 'Private purchases' line some answers carry for the partner."""
    if doc is None:
        return doc
    doc = json.loads(json.dumps(doc))
    if read.startswith("/spending/flow"):
        doc["categories"] = [c for c in doc["categories"] if c["id"] != "private"]
    if read.startswith("/spending/shops"):
        doc["items"] = [i for i in doc["items"] if not i.get("private")]
    return doc


def _ask(client, partner, reads):
    out = {}
    for read in reads:
        url = "/api/money" + read.format(m=MONTH, t=TODAY)
        r = client.get(url)
        assert r.status_code in (200, 404, 400), (url, r.status_code, r.text[:200])
        out[read] = r.json() if r.status_code == 200 else None
    return out


class TestNoCategoryNumberMovesWhenAPrivatePurchaseIs:
    def test_partner_responses_differ_only_where_the_rule_allows(self, conn, client, partner, world):
        with_it = _ask(client, partner, READS)
        for tx_id in world["private"]:
            conn.execute("UPDATE transactions SET removed = 1 WHERE id = ?", (tx_id,))
        conn.commit()
        without = _ask(client, partner, READS)
        leaks = []
        for read in READS:
            a, b = _normalize(read, with_it[read]), _normalize(read, without[read])
            if a is None or b is None:
                continue
            for path in sorted(_walk(a, b)):
                if not _allowed(read, path):
                    leaks.append("{}  ->  {}".format(read, path))
        assert not leaks, "the partner's numbers move with a private purchase here:\n  " + "\n  ".join(leaks)

    def test_the_owner_still_sees_the_private_amount_in_its_category(self, conn, client, world):
        # The owner's numbers are not the partner's: his category holds it (and says it is private).
        out = client.get("/api/money/spending?month={}&today={}".format(MONTH, TODAY)).json()
        groceries = next(c for c in out["categories"] if c["id"] == "groceries")
        assert groceries["spent"] == round(120 + 80 + SECRET_GROCERIES, 2)
        assert groceries["private"] == 1

    def test_the_partner_has_one_category_free_private_line_and_the_same_total(self, conn, client, partner, world):
        out = client.get("/api/money/spending?month={}&today={}".format(MONTH, TODAY)).json()
        groceries = next(c for c in out["categories"] if c["id"] == "groceries")
        assert groceries["spent"] == 200.0
        assert "private_omitted" not in json.dumps(out) and "owners_omitted" not in json.dumps(out)
        assert out["private_purchases"]["spent"] == SECRET_GROCERIES and out["private_purchases"]["count"] == 1
        # the month's total is what it is for him: the categories plus the private line
        assert out["total"] == round(sum(c["spent"] for c in out["categories"]) + SECRET_GROCERIES, 2)
        assert "category" not in out["private_purchases"] and "id" not in out["private_purchases"]

    def test_no_response_carries_a_left_out_count_for_the_partner(self, conn, client, partner, world):
        for read in READS:
            text = client.get("/api/money" + read.format(m=MONTH, t=TODAY)).text
            assert "private_omitted" not in text and "owners_omitted" not in text, read


class TestWhichCategoryItIsInChangesNothingForThePartner:
    """The strictest form of the rule, with no allow-list (second review, L4): move a private purchase from
    one category to another of the same kind and every answer the partner can get is the same, byte for byte."""

    def _swap(self, conn, world, moves):
        for tx_id, category in moves:
            conn.execute("UPDATE transactions SET category = ? WHERE id = ?", (category, tx_id))
        conn.commit()

    def test_a_private_spend_purchase_moved_between_spending_categories(self, conn, client, partner, world):
        groceries = world["private"][0]
        before = _ask(client, partner, READS)
        self._swap(conn, world, [(groceries, "coffee")])
        after = _ask(client, partner, READS)
        moved = {r: sorted(_walk(_normalize(r, before[r]), _normalize(r, after[r])))
                 for r in READS if before[r] is not None and after[r] is not None}
        assert {r: p for r, p in moved.items() if p} == {}

    def test_a_private_bill_moved_between_bill_categories(self, conn, client, partner, world):
        bill = world["private"][1]
        before = _ask(client, partner, READS)
        self._swap(conn, world, [(bill, "utilities")])
        after = _ask(client, partner, READS)
        moved = {r: sorted(_walk(_normalize(r, before[r]), _normalize(r, after[r])))
                 for r in READS if before[r] is not None and after[r] is not None}
        assert {r: p for r, p in moved.items() if p} == {}

    def test_her_usual_month_is_the_same_on_every_day_of_the_month(self, conn, client, partner, world):
        """Her usual month is scaled to the day, so it was the sum of each category's usual rounded to the
        cent: on Nov 19 (19/30 of a month) moving the private $257.10 from groceries to coffee moved it by
        a cent, and main went red with the calendar. Every day of November, both reads that carry it."""
        reads = ["/overview?today=2026-11-{:02d}".format(d) for d in range(1, 31)]
        reads += ["/spending?month=2026-11&today=2026-11-{:02d}".format(d) for d in range(1, 31)]

        def usuals():
            out = {}
            for read in reads:
                doc = client.get("/api/money" + read).json()
                out[read] = (doc["month"] if read.startswith("/overview") else doc)["usual"]
            return out

        before = usuals()
        self._swap(conn, world, [(world["private"][0], "coffee")])
        after = usuals()
        assert before["/overview?today=2026-11-19"] is not None
        assert {r: (before[r], after[r]) for r in reads if before[r] != after[r]} == {}
