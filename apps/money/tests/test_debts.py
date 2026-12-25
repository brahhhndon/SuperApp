"""Debts (roadmap X11): the loans in Liabilities' answer are kept (migration
022), and GET /debts lists every card and loan with its rate and payment for
the payoff planner. Plaid-shaped answers follow its Liabilities reference
(field names checked 2026-11-07); no test reaches the network."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import debts, plaid, routes, store, sync

from .conftest import add_account, add_login, plaid_account

TODAY = date(2026, 11, 7)

MORTGAGE = {
    "account_id": "home", "interest_rate": {"percentage": 6.125, "type": "fixed"},
    "next_monthly_payment": 2140.5, "next_payment_due_date": "2026-12-01",
    "origination_principal_amount": 400000, "maturity_date": "2054-06-01", "loan_term": "30 year",
    "loan_type_description": "conventional", "last_payment_amount": 2140.5, "last_payment_date": "2026-11-01",
    "past_due_amount": 0, "property_address": {"street": "1 Example St"},
}
STUDENT = {
    "account_id": "school", "interest_rate_percentage": 4.5, "minimum_payment_amount": 210,
    "next_payment_due_date": "2026-11-20", "origination_principal_amount": 30000,
    "expected_payoff_date": None, "loan_status": {"type": "repayment", "end_date": "2032-05-01"},
    "loan_name": "Direct Unsubsidized", "outstanding_interest_amount": 41.2, "is_overdue": True,
    "last_payment_amount": 210, "last_payment_date": "2026-10-20",
}
AUTO = {
    "account_id": "car", "interest_rate": {"percentage": 7.9, "type": "fixed"}, "next_payment_amount": 455,
    "next_payment_due_date": "2026-11-15", "origination_principal_amount": 28000, "maturity_date": "2029-03-15",
    "loan_term_months": 60,
}
LINE = {
    "account_id": "heloc", "interest_rate": {"percentage": 9.25, "type": "variable"},
    "minimum_payment_amount": None, "next_payment_amount": 120, "next_payment_due_date": "2026-11-25",
}


def _http():
    app = FastAPI()
    app.include_router(routes.api_router, prefix="/api/money")
    return TestClient(app)


def _plaid(handler) -> plaid.Client:
    return plaid.Client(plaid.Config(client_id="cid", secret="SECRET-VALUE", env="sandbox"),
                        transport=httpx.MockTransport(handler))


ANSWER = {
    "accounts": [
        plaid_account("home", "loan", "mortgage", 352000.0, name="Mortgage"),
        plaid_account("school", "loan", "student", 18250.0, name="Student loan"),
        plaid_account("car", "loan", "auto", 14980.0, name="Car"),
        plaid_account("heloc", "credit", "line of credit", 3000.0, name="Home equity line", limit=20000),
        plaid_account("amex", "credit", "credit card", 1200.0, name="Gold", limit=10000),
    ],
    "liabilities": {
        "credit": [{"account_id": "amex", "last_statement_issue_date": "2026-10-28", "last_statement_balance": 1100,
                    "minimum_payment_amount": 40, "next_payment_due_date": "2026-11-22",
                    "aprs": [{"apr_type": "purchase_apr", "apr_percentage": 24.99, "interest_charge_amount": 0}]}],
        "mortgage": [MORTGAGE], "student": [STUDENT], "loan": [AUTO], "line_of_credit": [LINE],
    },
}


class TestPlaidAnswer:
    def test_the_client_hands_back_every_kind_of_debt(self):
        def handler(request):
            assert request.url.path == "/liabilities/get"
            assert json.loads(request.content)["access_token"] == "access-1"
            return httpx.Response(200, json=ANSWER)

        got = _plaid(handler).liabilities("access-1")
        assert [len(got[k]) for k in plaid.LIABILITY_KINDS] == [1, 1, 1, 1, 1]
        assert len(got["accounts"]) == 5

    def test_a_bank_with_only_cards_answers_empty_loans(self):
        got = _plaid(lambda r: httpx.Response(200, json={"accounts": [], "liabilities": {"credit": []}})) \
            .liabilities("access-1")
        assert got["mortgage"] == got["student"] == got["loan"] == got["line_of_credit"] == []


class TestKept:
    def test_the_daily_sync_keeps_loans_beside_card_statements(self, conn):
        login = add_login(conn, "Example Bank")
        client = _plaid(lambda r: httpx.Response(200, json=ANSWER))
        row = conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone()
        assert sync._statements(conn, row, client, "access-1") == 5       # one statement and four loans
        conn.commit()
        loans = {r["account_id"]: dict(r) for r in conn.execute("SELECT * FROM loans")}
        assert set(loans) == {"home", "school", "car", "heloc"}
        home = loans["home"]
        assert (home["kind"], home["rate"], home["rate_type"], home["minimum"], home["due"], home["payoff"],
                home["original"], home["term"], home["kind_name"], home["overdue"]) == (
            "mortgage", 6.125, "fixed", 2140.5, "2026-12-01", "2054-06-01", 400000.0, "30 year", "conventional", 0)
        school = loans["school"]
        # A student loan's rate is its own field; no payoff date given, so the
        # repayment's end date; overdue said by the lender.
        assert (school["rate"], school["rate_type"], school["minimum"], school["payoff"],
                school["outstanding_interest"], school["overdue"], school["kind_name"]) == (
            4.5, None, 210.0, "2032-05-01", 41.2, 1, "Direct Unsubsidized")
        car = loans["car"]
        assert (car["rate"], car["minimum"], car["payoff"], car["term"]) == (7.9, 455.0, "2029-03-15", "60 months")
        # A line of credit with no minimum gives its next payment instead.
        assert (loans["heloc"]["minimum"], loans["heloc"]["rate_type"], loans["heloc"]["original"]) == (
            120.0, "variable", None)
        assert conn.execute("SELECT apr FROM statements WHERE account_id = 'amex'").fetchone()[0] == 24.99
        # The address Plaid sends with a mortgage is not kept.
        assert "Example St" not in json.dumps(loans)

    def test_the_next_answer_replaces_the_terms(self, conn):
        login = add_login(conn)
        store.upsert_accounts(conn, login, ANSWER["accounts"])
        store.upsert_loans(conn, {"mortgage": [MORTGAGE]})
        store.upsert_loans(conn, {"mortgage": [dict(MORTGAGE, next_monthly_payment=2200, maturity_date=None)]})
        rows = conn.execute("SELECT minimum, payoff FROM loans").fetchall()
        assert [tuple(r) for r in rows] == [(2200.0, None)]

    @pytest.mark.parametrize("why, january, want", [
        # (read on, year-to-date interest, last payment), in order; then what is kept, by year.
        ("started again", [("2027-01-04", 1790.0, "2027-01-02")], {2026: 21500.0, 2027: 1790.0}),
        ("still December's, then started again",
         [("2027-01-02", 21500.0, "2026-12-01"), ("2027-01-20", 1790.0, "2027-01-15")], {2026: 21500.0, 2027: 1790.0}),
        ("a late December payment", [("2027-01-03", 23290.0, "2026-12-30")], {2026: 23290.0}),
        ("above December's with a payment this year: can't say",
         [("2027-01-05", 23290.0, "2027-01-02")], {2026: 21500.0}),
        ("the lender doesn't say when it was paid", [("2027-01-05", 21500.0, None)], {2026: 21500.0}),
        ("never started again by March", [("2027-03-05", 21500.0, "2027-03-01")], {2026: 21500.0}),
        ("nothing paid yet", [("2027-01-05", 0, "2026-12-01")], {2026: 21500.0, 2027: 0.0}),
        ("not shared any more", [("2027-01-05", None, "2027-01-02")], {2026: 21500.0}),
        # An interest-only loan pays the same each year: the new year ends on last year's very figure.
        ("the same total a year on", [("2027-02-05", 3000.0, "2027-02-01"), ("2027-12-28", 21500.0, "2027-12-01")],
         {2026: 21500.0, 2027: 21500.0}),
    ])
    def test_interest_is_kept_by_the_year_it_was_paid(self, conn, why, january, want):
        login = add_login(conn)
        store.upsert_accounts(conn, login, ANSWER["accounts"])
        for day, paid, last in [("2026-12-30", 21500.0, "2026-12-01")] + january:
            store.upsert_loans(conn, {"mortgage": [dict(MORTGAGE, ytd_interest_paid=paid, last_payment_date=last)]},
                               date.fromisoformat(day))
        got = {r["year"]: r["paid"] for r in conn.execute("SELECT year, paid FROM loan_interest")}
        assert got == want, why

    def test_a_loan_first_read_in_january_waits_to_know_the_year(self, conn):
        store.upsert_accounts(conn, add_login(conn), ANSWER["accounts"])

        def read(day, paid, last):
            store.upsert_loans(conn, {"student": [dict(STUDENT, ytd_interest_paid=paid, last_payment_date=last)]},
                               date.fromisoformat(day))
            return {r["year"]: r["paid"] for r in conn.execute("SELECT year, paid FROM loan_interest")}

        assert read("2027-01-10", 900.0, "2027-01-05") == {}
        assert read("2027-02-10", 140.0, "2027-02-05") == {2027: 140.0}

    def test_last_years_interest_is_on_the_debt_in_the_new_year(self, conn):
        login = add_login(conn, "Example Bank")
        row = conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone()
        for day, paid, last in (("2026-12-31", 21500.0, "2026-12-01"), ("2027-01-20", 1790.0, "2027-01-15")):
            answer = dict(ANSWER, liabilities=dict(ANSWER["liabilities"], mortgage=[
                dict(MORTGAGE, ytd_interest_paid=paid, last_payment_date=last)]))
            client = _plaid(lambda r, a=answer: httpx.Response(200, json=a))
            sync._statements(conn, row, client, "access-1", date.fromisoformat(day))
        conn.commit()
        items = {d["id"]: d for d in debts.debts(conn, date(2027, 1, 21))["items"]}
        assert items["home"]["interest_paid"] == [{"year": 2027, "paid": 1790.0, "read_on": "2027-01-20"},
                                                  {"year": 2026, "paid": 21500.0, "read_on": "2026-12-31"}]
        assert items["school"]["interest_paid"] == items["amex"]["interest_paid"] == []

    def test_a_loan_without_its_account_is_passed_over(self, conn):
        assert store.upsert_loans(conn, {"loan": [dict(AUTO, account_id="not-here")], "student": [{}]}) == 0
        assert conn.execute("SELECT COUNT(*) FROM loans").fetchone()[0] == 0

    def test_a_removed_account_takes_its_loan_with_it(self, conn):
        login = add_login(conn)
        store.upsert_accounts(conn, login, ANSWER["accounts"])
        store.upsert_loans(conn, ANSWER["liabilities"])
        conn.execute("DELETE FROM accounts WHERE id = 'car'")
        assert conn.execute("SELECT COUNT(*) FROM loans WHERE account_id = 'car'").fetchone()[0] == 0


def _world(conn):
    login = add_login(conn, "Example Bank")
    store.upsert_accounts(conn, login, ANSWER["accounts"])
    store.upsert_statements(conn, ANSWER["liabilities"]["credit"])
    store.upsert_loans(conn, ANSWER["liabilities"])
    conn.commit()
    return login


class TestDebts:
    def test_every_card_and_loan_with_its_rate_and_payment_largest_first(self, conn):
        _world(conn)
        got = debts.debts(conn, TODAY)
        assert [d["id"] for d in got["items"]] == ["home", "school", "car", "heloc", "amex"]
        by = {d["id"]: d for d in got["items"]}
        assert (by["amex"]["kind"], by["amex"]["rate"], by["amex"]["rate_from"], by["amex"]["minimum"],
                by["amex"]["due"], by["amex"]["used"]) == ("card", 24.99, "statement", 40.0, "2026-11-22", 0.12)
        assert (by["car"]["kind"], by["car"]["kind_words"], by["car"]["rate_from"]) == ("auto", "Auto loan", "lender")
        assert by["heloc"]["kind"] == "line_of_credit" and by["heloc"]["kind_words"] == "Line of credit"
        assert by["school"]["overdue"] is True and by["school"]["payoff"] == "2032-05-01"
        assert by["home"]["original"] == 400000.0
        assert got["total"] == 352000 + 18250 + 14980 + 3000 + 1200
        assert got["minimums"] == round(2140.5 + 210 + 455 + 120 + 40, 2)
        assert (got["without_rate"], got["without_minimum"], got["paid_off"]) == (0, 0, 0)
        # Cards and the line of credit (Plaid's `credit` type) against their limits.
        assert got["cards_used"] == round(4200 / 30000, 3)

    def test_unknowns_are_said_and_paid_off_debts_counted_not_planned(self, conn):
        login = add_login(conn)
        add_account(conn, login, "cap", "credit", "credit card", current=300, name="Capital One")   # no statement
        add_account(conn, login, "zero", "credit", "credit card", current=0, name="Paid card")
        add_account(conn, login, "old", "loan", "auto", current=5000, name="Old car loan")          # no Liabilities
        add_account(conn, login, "gone", "credit", "credit card", current=900, name="Hidden", hidden=1)
        got = debts.debts(conn, TODAY)
        assert [d["id"] for d in got["items"]] == ["old", "cap"]
        old = got["items"][0]
        assert (old["kind"], old["rate"], old["minimum"], old["rate_from"]) == ("auto", None, None, None)
        assert (got["without_rate"], got["without_minimum"], got["paid_off"]) == (2, 2, 1)
        assert got["cards_used"] is None                # no limit shared

    def test_the_partners_own_are_listed_apart_never_in_the_total_or_the_plan(self, conn):
        """Her cards and loans are hers, as Safe to spend and Left to spend
        treat her accounts (review, Nov 8); joint ones count."""
        _world(conn)
        conn.execute("UPDATE accounts SET owner = 'partner' WHERE id IN ('car', 'amex')")
        conn.execute("UPDATE accounts SET owner = 'both' WHERE id = 'heloc'")
        login = add_login(conn)
        add_account(conn, login, "herzero", "credit", "credit card", current=0, name="Her paid card", owner="partner")
        got = debts.debts(conn, TODAY)
        assert [d["id"] for d in got["items"]] == ["home", "school", "heloc"]
        assert [(d["id"], d["owner"], d["balance"]) for d in got["partners"]] == [
            ("car", "partner", 14980.0), ("amex", "partner", 1200.0)]
        assert got["total"] == 352000 + 18250 + 3000
        assert got["minimums"] == round(2140.5 + 210 + 120, 2)
        assert got["paid_off"] == 0                     # her paid card isn't his to count
        assert got["cards_used"] == round(3000 / 20000, 3)

    def test_a_removed_login_is_not_owed_twice(self, conn):
        login = _world(conn)
        conn.execute("UPDATE logins SET status = 'removed' WHERE id = ?", (login,))
        assert debts.debts(conn, TODAY)["items"] == []

    def test_the_route_answers_read_only(self, conn):
        _world(conn)
        response = _http().get("/api/money/debts", params={"today": "2026-11-07"})
        assert response.status_code == 200
        body = response.json()
        assert body["today"] == "2026-11-07" and len(body["items"]) == 5
        # Only reads: the route has no write counterpart.
        assert not [r for r in routes.api_router.routes
                    if getattr(r, "path", "").startswith("/debts") and set(r.methods) - {"GET", "HEAD"}]
