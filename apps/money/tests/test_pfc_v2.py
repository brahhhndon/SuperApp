"""Personal finance categories v2 (roadmap X18).

Facts from Plaid's own documentation, read 2026-11-07:

  * plaid.com/docs/transactions/pfc-migration/: existing customers opt in by
    setting `options.personal_finance_category_version` to `v2` on
    /transactions/sync; teams enabled after Dec 3, 2025 get v2 by default;
    re-calling with v2 re-labels earlier transactions only when they are
    fetched again, and the accuracy and confidence improvements are not
    backfilled.
  * plaid.com/documents/pfc-taxonomy-all.csv (tests/pfc_taxonomy_all.csv):
    each v2 label beside the v1 label it replaced; "PFCv2 is a superset of
    PFCv1".
  * plaid.com/docs/api/products/transactions/: `personal_finance_category`
    carries `primary`, `detailed`, `confidence_level` (VERY_HIGH, HIGH,
    MEDIUM, LOW, UNKNOWN) and `version` (v1, v2); `transaction_code` is
    filled for certain US banks, with "late fee", "cash advance",
    "returned item fee", "bank charge" and more.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
from datetime import date
from pathlib import Path

import httpx
import pytest

from apps.money import categories, db, plaid, privacy, signals, sorting, splits, sync
from apps.money.tests.conftest import add_account, add_login, insert, plaid_account, plaid_tx

HERE = Path(__file__).parent


def _taxonomy():
    """(v2 primary, v2 detailed, v1 primary, v1 detailed) for each row of
    Plaid's file, the note row skipped."""
    with open(HERE / "pfc_taxonomy_all.csv", newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    assert rows[0][:2] == ["PFCv2 Primary", "PFCv2 Detailed"] and rows[0][3:5] == ["PFCv1 Primary", "PFCv1 Detailed"]
    out = [(r[0], r[1], r[3], r[4]) for r in rows[1:] if len(r) >= 5 and r[1] and r[0].isupper()]
    assert len(out) >= 120
    return out


def _sync_client(pages):
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append((request.url.path, body))
        if request.url.path == "/transactions/sync":
            return httpx.Response(200, json=pages.pop(0))
        return httpx.Response(200, json={})

    client = plaid.Client(plaid.Config("cid", "secret", "sandbox"), transport=httpx.MockTransport(handler))
    return client, calls


def _resync(conn, login, txs):
    page = {"added": [], "modified": txs, "removed": [], "accounts": [], "next_cursor": "c2", "has_more": False}
    client, _ = _sync_client([page])
    out = sync.sync_transactions(conn, conn.execute("SELECT * FROM logins WHERE id=?", (login,)).fetchone(),
                                 client, claude=False)
    assert out["ok"], out
    return out


def _get(conn, tx_id):
    return conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()


def _v2(tx, version="v2"):
    tx["personal_finance_category"]["version"] = version
    return tx


@pytest.fixture
def card(conn):
    login = add_login(conn)
    add_account(conn, login, "amex", "credit", "credit card", current=500, name="Amex")
    return login


@pytest.fixture
def checking(conn):
    login = add_login(conn, "Coastal")
    add_account(conn, login, "chk", "depository", "checking", current=6000, available=6000, name="Coastal checking")
    return login


class TestTheRequest:
    def test_sync_asks_for_v2_and_the_banks_own_words(self, conn, card):
        page = {"added": [], "modified": [], "removed": [], "accounts": [plaid_account("amex", "credit", "credit card", 1)],
                "next_cursor": "c1", "has_more": False}
        client, calls = _sync_client([page])
        sync.sync_transactions(conn, conn.execute("SELECT * FROM logins WHERE id=?", (card,)).fetchone(),
                               client, claude=False)
        [body] = [body for path, body in calls if path == "/transactions/sync"]
        assert body["options"] == {"include_original_description": True, "personal_finance_category_version": "v2"}


class TestTheMapper:
    def test_every_label_in_both_versions_has_a_home(self):
        homeless = []
        for v2p, v2d, v1p, v1d in _taxonomy():
            for primary, detailed in ((v2p, v2d), (v1p, v1d)):
                if not detailed or " / " in detailed:
                    continue
                kind, category = categories.from_plaid(primary, detailed)
                if kind == "spend" and not category:
                    homeless.append(detailed)
        assert homeless == []

    def test_a_renamed_v1_label_lands_where_its_v2_name_does(self):
        """Plaid's file pairs each v2 label with the v1 label it replaced.
        One row pairs OTHER_OTHER with two v1 transfer labels at once
        ("A / B"); that is not a rename and is skipped."""
        renamed = 0
        for v2p, v2d, v1p, v1d in _taxonomy():
            if not v1d or " / " in v1d:
                continue
            assert categories.from_plaid(v1p, v1d) == categories.from_plaid(v2p, v2d), (v1d, v2d)
            renamed += v1d != v2d
        assert renamed == 3                                   # wages, other income, cash advances and loans
        assert set(categories.V1_RENAMED) == {
            v1d for _p, v2d, _q, v1d in _taxonomy() if v1d and v1d != v2d and " / " not in v1d}

    def test_a_v1_paycheck_and_a_v2_paycheck_are_both_income(self):
        assert categories.from_plaid("INCOME", "INCOME_WAGES") == ("income", None)          # v1
        assert categories.from_plaid("INCOME", "INCOME_SALARY") == ("income", None)         # v2
        assert categories.from_plaid("INCOME", "INCOME_OTHER_INCOME") == ("income", None)   # v1
        assert categories.from_plaid("INCOME", "INCOME_GIG_ECONOMY") == ("income", None)    # new in v2

    def test_borrowed_money_is_a_transfer_in_either_version(self):
        assert categories.from_plaid("TRANSFER_IN", "TRANSFER_IN_CASH_ADVANCES_AND_LOANS") == ("transfer", None)
        assert categories.from_plaid("LOAN_DISBURSEMENTS", "LOAN_DISBURSEMENTS_PERSONAL") == ("transfer", None)
        assert categories.from_plaid("LOAN_DISBURSEMENTS", "LOAN_DISBURSEMENTS_OTHER_DISBURSEMENT") == ("transfer", None)

    def test_v2s_new_transfer_and_loan_labels(self):
        assert categories.from_plaid("TRANSFER_OUT", "TRANSFER_OUT_CRYPTO") == ("saving", None)
        assert categories.from_plaid("TRANSFER_OUT", "TRANSFER_OUT_WIRE") == ("transfer", None)
        assert categories.from_plaid("TRANSFER_OUT", "TRANSFER_OUT_TRANSFER_OUT_FROM_APPS") == ("transfer", None)
        assert categories.from_plaid("LOAN_PAYMENTS", "LOAN_PAYMENTS_BNPL") == ("spend", "shopping")
        assert categories.from_plaid("LOAN_PAYMENTS", "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT") == ("card_payment", None)
        assert categories.from_plaid("BANK_FEES", "BANK_FEES_LATE_FEES") == ("spend", "bank_fees")
        assert categories.from_plaid("RENT_AND_UTILITIES", "RENT_AND_UTILITIES_RENT") == ("spend", "rent")

    def test_a_v1_and_a_v2_coffee_are_the_same_coffee(self):
        assert categories.from_plaid("FOOD_AND_DRINK", "FOOD_AND_DRINK_COFFEE") == ("spend", "coffee")


class TestStored:
    def test_plaids_label_its_confidence_version_and_code_are_kept_as_sent(self, conn, card):
        tx = _v2(plaid_tx("amex", 39, "2026-11-05", tx_id="t", primary="BANK_FEES", detailed="BANK_FEES_LATE_FEES",
                          confidence="HIGH"))
        tx["transaction_code"] = "late fee"
        insert(conn, tx)
        row = _get(conn, "t")
        assert (row["pfc_primary"], row["pfc_detailed"], row["pfc_confidence"], row["pfc_version"],
                row["transaction_code"]) == ("BANK_FEES", "BANK_FEES_LATE_FEES", "HIGH", "v2", "late fee")

    def test_a_purchase_from_before_keeps_its_v1_label(self, conn, checking):
        """Plaid does not re-send what it sent: a v1 paycheck stays v1 and is
        still income."""
        insert(conn, _v2(plaid_tx("chk", -2500, "2025-11-01", tx_id="pay", merchant=None, name="ACME PAYROLL",
                                  primary="INCOME", detailed="INCOME_WAGES"), version="v1"))
        sorting.sort_new(conn, ["pay"], claude=False)
        row = _get(conn, "pay")
        assert (row["pfc_detailed"], row["pfc_version"], row["kind"]) == ("INCOME_WAGES", "v1", "income")

    def test_a_v2_loan_arriving_in_checking_is_not_income(self, conn, checking):
        insert(conn, _v2(plaid_tx("chk", -5000, "2026-11-01", tx_id="loan", merchant=None, name="SOFI LOAN DEPOSIT",
                                  primary="LOAN_DISBURSEMENTS", detailed="LOAN_DISBURSEMENTS_PERSONAL")))
        sorting.sort_new(conn, ["loan"], claude=False)
        assert _get(conn, "loan")["kind"] == "transfer"

    def test_a_private_purchase_hides_the_new_fields_too(self, conn, card):
        tx = _v2(plaid_tx("amex", 80, "2026-11-05", tx_id="p"))
        tx["transaction_code"] = "purchase"
        insert(conn, tx)
        conn.execute("UPDATE transactions SET private=1, private_label='Gift' WHERE id='p'")
        shown = privacy.show(_get(conn, "p"))
        assert shown["pfc_version"] is None and shown["transaction_code"] is None


class TestAReSyncNeverUndoesYours:
    """Plaid re-sends older purchases as modifications with v2 labels; only
    the ones still on Plaid's own answer, not yet looked over, may move."""

    def test_only_automatic_rows_move(self, conn, card):
        def v1(tx_id, merchant, amount=30):
            return _v2(plaid_tx("amex", amount, "2026-10-20", tx_id=tx_id, merchant=merchant,
                                primary="GENERAL_MERCHANDISE",
                                detailed="GENERAL_MERCHANDISE_OTHER_GENERAL_MERCHANDISE", confidence="LOW"), "v1")

        insert(conn, v1("auto", "Kiosk A"), v1("mine", "Kiosk B"), v1("ruled", "Kiosk C"), v1("split", "Kiosk D"),
               v1("named", "Kiosk E"), v1("looked", "Kiosk F"))
        sorting.sort_new(conn, ["auto", "mine", "ruled", "split", "named", "looked"], claude=False)
        assert _get(conn, "auto")["category_source"] == "plaid" and _get(conn, "auto")["guess"] == 1
        conn.execute("UPDATE transactions SET category='gifts', category_source='you', guess=0 WHERE id='mine'")
        sorting.make_rule(conn, _get(conn, "ruled")["merchant_key"], "home")
        splits.set_lines(conn, "split", [{"amount": 10, "category": "home"}, {"amount": 20, "category": "gifts"}])
        conn.execute("UPDATE transactions SET own_name='Corner shop', private=1, private_label='Present' "
                     "WHERE id='named'")
        conn.execute("UPDATE transactions SET looked_at='2026-10-21T00:00:00Z', guess=0 WHERE id='looked'")
        conn.commit()
        before = {i: dict(_get(conn, i)) for i in ("mine", "ruled", "split", "named", "looked")}
        lines = splits.raw(conn, "split")

        def v2(tx_id, merchant):
            return _v2(plaid_tx("amex", 30, "2026-10-20", tx_id=tx_id, merchant=merchant))   # coffee, VERY_HIGH

        _resync(conn, card, [v2(i, m) for i, m in (("auto", "Kiosk A"), ("mine", "Kiosk B"), ("ruled", "Kiosk C"),
                                                   ("split", "Kiosk D"), ("named", "Kiosk E"),
                                                   ("looked", "Kiosk F"))])
        auto = _get(conn, "auto")
        assert (auto["category"], auto["category_source"], auto["guess"], auto["pfc_version"]) == \
            ("coffee", "plaid", 0, "v2")
        for tx_id, was in before.items():
            now = _get(conn, tx_id)
            assert now["pfc_detailed"] == "FOOD_AND_DRINK_COFFEE", "Plaid's own fields are refreshed"
            for col in ("private", "private_label", "private_source", "own_name", "note", "looked_at", "kind"):
                assert now[col] == was[col], (tx_id, col)
            if tx_id != "named":
                for col in ("category", "category_source", "category_reason", "guess"):
                    assert now[col] == was[col], (tx_id, col)
        # Renamed and made private, but its category was still Plaid's own
        # unsure guess: that may move, and the name and the privacy stay.
        named = _get(conn, "named")
        assert (named["category"], named["own_name"], named["private"], named["private_label"]) == \
            ("coffee", "Corner shop", 1, "Present")
        assert splits.raw(conn, "split") == lines

    def test_a_correction_that_changes_the_kind_still_reaches_a_looked_over_row(self, conn, card):
        """Accepting Plaid's "Shopping" for a line that turns out to be a card
        payment must not keep it counting as spending."""
        insert(conn, _v2(plaid_tx("amex", -200, "2026-10-20", tx_id="t", merchant=None, name="PAYMENT THANK YOU",
                                  primary="GENERAL_MERCHANDISE",
                                  detailed="GENERAL_MERCHANDISE_OTHER_GENERAL_MERCHANDISE"), "v1"))
        conn.execute("UPDATE transactions SET kind='spend', category='shopping', category_source='plaid', "
                     "looked_at='2026-10-21T00:00:00Z' WHERE id='t'")
        _resync(conn, card, [_v2(plaid_tx("amex", -200, "2026-10-20", tx_id="t", merchant=None,
                                          name="PAYMENT THANK YOU", primary="LOAN_PAYMENTS",
                                          detailed="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"))])
        row = _get(conn, "t")
        assert (row["kind"], row["category"]) == ("card_payment", None)

    def test_an_unsure_v2_label_on_an_automatic_row_goes_to_need_you(self, conn, card):
        insert(conn, _v2(plaid_tx("amex", 18, "2026-11-01", tx_id="t", merchant="Odd Shop",
                                  primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_OTHER_GENERAL_MERCHANDISE",
                                  confidence="UNKNOWN")))
        sorting.sort_new(conn, ["t"], claude=False)
        row = _get(conn, "t")
        assert (row["category_source"], row["guess"], row["category_reason"]) == ("plaid", 1, "Your bank's guess")


class TestTheBanksFeeCode:
    def test_a_late_fee_code_sorts_as_bank_fees_whatever_the_label(self, conn, card):
        tx = _v2(plaid_tx("amex", 39, "2026-11-05", tx_id="t", merchant=None, name="LATE PAYMENT FEE",
                          primary="GENERAL_SERVICES", detailed="GENERAL_SERVICES_OTHER_GENERAL_SERVICES",
                          confidence="LOW"))
        tx["transaction_code"] = "late fee"
        insert(conn, tx)
        sorting.sort_new(conn, ["t"], claude=False)
        row = _get(conn, "t")
        assert (row["category"], row["category_source"], row["guess"]) == ("bank_fees", "plaid", 0)
        assert row["category_reason"] == "Your bank calls it late fee"

    def test_your_rule_still_beats_the_code(self, conn, card):
        tx = _v2(plaid_tx("amex", 39, "2026-11-05", tx_id="t", merchant="Club"))
        tx["transaction_code"] = "late fee"
        insert(conn, tx)
        sorting.make_rule(conn, _get(conn, "t")["merchant_key"], "gym", apply_to_past=False)
        sorting.sort_new(conn, ["t"], claude=False)
        assert _get(conn, "t")["category"] == "gym"

    def test_the_fee_alert_reads_the_code_and_names_only_the_account(self, conn, card):
        fee = _v2(plaid_tx("amex", 39, "2026-11-05", tx_id="fee", merchant="Secret Shop",
                           primary="GENERAL_SERVICES", detailed="GENERAL_SERVICES_OTHER_GENERAL_SERVICES"))
        fee["transaction_code"] = "late fee"
        cash = _v2(plaid_tx("amex", 200, "2026-11-05", tx_id="cash", merchant="Secret ATM",
                            primary="TRANSFER_IN", detailed="TRANSFER_IN_DEPOSIT"))
        cash["transaction_code"] = "cash advance"
        club = _v2(plaid_tx("amex", 60, "2026-11-05", tx_id="club", merchant="Warehouse Club",
                            primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_SUPERSTORES"))
        club["transaction_code"] = "membership fee"
        hidden = _v2(plaid_tx("amex", 25, "2026-11-05", tx_id="hidden", merchant="Private Place"))
        hidden["transaction_code"] = "late fee"
        insert(conn, fee, cash, club, hidden)
        conn.execute("UPDATE transactions SET private=1, private_label='Gift' WHERE id='hidden'")
        titles = sorted(i["title"] for i in signals.fees(conn, date(2026, 11, 7)))
        assert titles == ["Cash advance charged on Amex", "Late fee charged on Amex"]
        # P3: the words name the fee and the account, never the shop; the
        # private purchase raises nothing at all.
        for item in signals.fees(conn, date(2026, 11, 7)):
            words = item["title"] + " " + item["detail"]
            assert "Secret" not in words and "Private" not in words and "Gift" not in words
            assert "hidden" not in item["id"]

    def test_a_bank_fees_label_still_names_itself(self, conn, card):
        insert(conn, _v2(plaid_tx("amex", 3, "2026-11-05", tx_id="t", merchant=None, name="ATM FEE",
                                  primary="BANK_FEES", detailed="BANK_FEES_ATM_FEES")))
        assert [i["title"] for i in signals.fees(conn, date(2026, 11, 7))] == ["ATM fees charged on Amex"]


def test_migration_025_puts_a_loan_stored_as_income_right_and_nothing_of_yours(tmp_path, monkeypatch):
    """Loans Money filed as income before LOAN_DISBURSEMENTS meant a transfer
    are put right once, as 025 arrives; a kind you set, a category you, a rule
    or a plan chose, and a split purchase stay as they are (review, Nov 8)."""
    before = tmp_path / "before-025"
    before.mkdir()
    for name in sorted(os.listdir(db.MIGRATIONS_DIR)):
        if name.endswith(".sql") and name < "025":
            shutil.copy(os.path.join(db.MIGRATIONS_DIR, name), str(before / name))
    real = db.MIGRATIONS_DIR
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "old-money.db"))
    monkeypatch.setattr(db, "MIGRATIONS_DIR", str(before))
    db.reset_for_tests()
    db.migrate_only()
    conn = db.connect()
    try:
        add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", current=6000, name="Checking")
        loan = dict(primary="LOAN_DISBURSEMENTS", detailed="LOAN_DISBURSEMENTS_PERSONAL", merchant=None)
        insert(conn, plaid_tx("chk", -5000, "2026-10-01", tx_id="auto", name="SOFI LOAN", **loan),
               plaid_tx("chk", -900, "2026-10-02", tx_id="v1", name="CASH ADVANCE", merchant=None,
                        primary="TRANSFER_IN", detailed="TRANSFER_IN_CASH_ADVANCES_AND_LOANS"),
               plaid_tx("chk", -4000, "2026-10-03", tx_id="kind_mine", name="SOFI LOAN", **loan),
               plaid_tx("chk", -3000, "2026-10-04", tx_id="cat_mine", name="SOFI LOAN", **loan),
               plaid_tx("chk", -2000, "2026-10-05", tx_id="ruled", name="SOFI LOAN", **loan),
               plaid_tx("chk", -1000, "2026-10-06", tx_id="split", name="SOFI LOAN", **loan),
               plaid_tx("chk", -2500, "2026-10-07", tx_id="pay", name="ACME PAYROLL", merchant=None,
                        primary="INCOME", detailed="INCOME_WAGES"))
        # As the code before this change filed them: income, Plaid's own answer.
        conn.execute("UPDATE transactions SET kind = 'income', kind_source = 'auto', category = 'other', "
                     "category_source = 'plaid', category_reason = 'Your bank calls it a loan', guess = 0")
        conn.execute("UPDATE transactions SET kind_source = 'you' WHERE id = 'kind_mine'")
        conn.execute("UPDATE transactions SET category_source = 'you' WHERE id = 'cat_mine'")
        conn.execute("UPDATE transactions SET category_source = 'rule' WHERE id = 'ruled'")
        conn.execute("INSERT INTO splits (transaction_id, line, amount, category) VALUES "
                     "('split', 1, -500, 'other'), ('split', 2, -500, 'other')")
        conn.commit()
        conn.close()
        monkeypatch.setattr(db, "MIGRATIONS_DIR", real)
        db.reset_for_tests()
        db.migrate_only()
        conn = db.connect()
        kinds = {r["id"]: (r["kind"], r["category"], r["category_source"])
                 for r in conn.execute("SELECT id, kind, category, category_source FROM transactions")}
        assert kinds["auto"] == ("transfer", None, "none")
        assert kinds["v1"] == ("transfer", None, "none")
        for mine in ("kind_mine", "split", "pay"):
            assert kinds[mine] == ("income", "other", "plaid")
        assert kinds["cat_mine"] == ("income", "other", "you")
        assert kinds["ruled"] == ("income", "other", "rule")
    finally:
        conn.close()
        db.reset_for_tests()
