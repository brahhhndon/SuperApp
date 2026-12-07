"""Plaid's categories, mapped onto Money's.

Plaid labels each transaction from its personal finance category (PFC)
taxonomy. Money asks for v2 (plaid.Client.transactions_sync sends
`options.personal_finance_category_version: "v2"`, per
plaid.com/docs/transactions/pfc-migration/): v2 is a superset of v1, with
new detailed labels for income, loan disbursements and repayments, bank fees
and transfers (wires, crypto, payment apps). Plaid does not re-send what it
already sent, so a purchase stored under v1 keeps its v1 label until Plaid
modifies it; `from_plaid` reads both. Plaid's own list, with each v2 label
beside the v1 label it replaced, is `tests/pfc_taxonomy_all.csv`
(plaid.com/documents/pfc-taxonomy-all.csv, downloaded 2026-11-07); its v2
half is `tests/pfc_v2.csv` (2026-11-01). A test fails if any label in either
version has no home here, or if a renamed v1 label lands anywhere its v2
name doesn't.

Two kinds of answer:

  * a **category** for spending (Eating out, Groceries, Bills ...);
  * a **kind** for money that is not spending: income, transfers between your
    own accounts, card payments and saving. Those never count in Spending, or
    every card payment would count twice.
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

# Detailed first, then primary as the fallback. A detailed label may name a
# subcategory (migration 010: "internet" is a kind of Bills, "coffee" a kind of
# Eating out); everywhere a top-level category is shown, it counts in its
# parent (views.TOP), and a hidden one stands in as its parent
# (sorting.categorize).
DETAILED: Dict[str, str] = {
    "FOOD_AND_DRINK_GROCERIES": "groceries",
    "FOOD_AND_DRINK_BEER_WINE_AND_LIQUOR": "groceries",
    "FOOD_AND_DRINK_VENDING_MACHINES": "eating_out",
    "FOOD_AND_DRINK_COFFEE": "coffee",
    "FOOD_AND_DRINK_RESTAURANT": "restaurants",
    "FOOD_AND_DRINK_FAST_FOOD": "takeout",
    "GENERAL_MERCHANDISE_GIFTS_AND_NOVELTIES": "gifts",
    "GENERAL_MERCHANDISE_PET_SUPPLIES": "pet_supplies",
    "GENERAL_MERCHANDISE_SUPERSTORES": "shopping",
    "ENTERTAINMENT_TV_AND_MOVIES": "entertainment",
    "ENTERTAINMENT_MUSIC_AND_AUDIO": "entertainment",
    "MEDICAL_VETERINARY_SERVICES": "vet",
    "MEDICAL_PHARMACIES_AND_SUPPLEMENTS": "pharmacy",
    "MEDICAL_PRIMARY_CARE": "doctor",
    "MEDICAL_DENTAL_CARE": "doctor",
    "MEDICAL_EYE_CARE": "doctor",
    "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS": "gym",
    "PERSONAL_CARE_HAIR_AND_BEAUTY": "shopping",
    "PERSONAL_CARE_LAUNDRY_AND_DRY_CLEANING": "home",
    "PERSONAL_CARE_OTHER_PERSONAL_CARE": "shopping",
    "TRANSPORTATION_TAXIS_AND_RIDE_SHARES": "rideshare",
    "TRANSPORTATION_PUBLIC_TRANSIT": "transit",
    "TRANSPORTATION_GAS": "car",
    "TRANSPORTATION_PARKING": "car",
    "TRANSPORTATION_TOLLS": "car",
    "RENT_AND_UTILITIES_RENT": "rent",
    "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY": "utilities",
    "RENT_AND_UTILITIES_WATER": "utilities",
    "RENT_AND_UTILITIES_SEWAGE_AND_WASTE_MANAGEMENT": "utilities",
    "RENT_AND_UTILITIES_OTHER_UTILITIES": "utilities",
    "RENT_AND_UTILITIES_INTERNET_AND_CABLE": "internet",
    "RENT_AND_UTILITIES_TELEPHONE": "phone",
    "GENERAL_SERVICES_INSURANCE": "insurance",
    "GENERAL_SERVICES_AUTOMOTIVE": "transport",
    "GENERAL_SERVICES_EDUCATION": "other",
    "GENERAL_SERVICES_CHILDCARE": "other",
    "GENERAL_SERVICES_POSTAGE_AND_SHIPPING": "other",
    "GENERAL_SERVICES_STORAGE": "home",
    "GENERAL_SERVICES_ACCOUNTING_AND_FINANCIAL_PLANNING": "other",
    "GENERAL_SERVICES_CONSULTING_AND_LEGAL": "other",
    "GOVERNMENT_AND_NON_PROFIT_DONATIONS": "gifts",
    "GOVERNMENT_AND_NON_PROFIT_TAX_PAYMENT": "taxes",
    "BANK_FEES_ATM_FEES": "bank_fees",
    "BANK_FEES_INSUFFICIENT_FUNDS": "bank_fees",
    "BANK_FEES_INTEREST_CHARGE": "bank_fees",
    "BANK_FEES_FOREIGN_TRANSACTION_FEES": "bank_fees",
    "BANK_FEES_OVERDRAFT_FEES": "bank_fees",
    "BANK_FEES_LATE_FEES": "bank_fees",
    "BANK_FEES_CASH_ADVANCE": "bank_fees",
    "BANK_FEES_OTHER_BANK_FEES": "bank_fees",
    "LOAN_PAYMENTS_BNPL": "shopping",
    "LOAN_PAYMENTS_CAR_PAYMENT": "loans",
    "LOAN_PAYMENTS_MORTGAGE_PAYMENT": "loans",
    "LOAN_PAYMENTS_PERSONAL_LOAN_PAYMENT": "loans",
    "LOAN_PAYMENTS_STUDENT_LOAN_PAYMENT": "loans",
    "LOAN_PAYMENTS_OTHER_PAYMENT": "loans",
    "LOAN_PAYMENTS_CASH_ADVANCES": "loans",
    "LOAN_PAYMENTS_EWA": "loans",
}

PRIMARY: Dict[str, str] = {
    "FOOD_AND_DRINK": "eating_out",
    "GENERAL_MERCHANDISE": "shopping",
    "ENTERTAINMENT": "entertainment",
    "TRANSPORTATION": "transport",
    "TRAVEL": "travel",
    "HOME_IMPROVEMENT": "home",
    "MEDICAL": "health",
    "PERSONAL_CARE": "health",
    "GENERAL_SERVICES": "other",
    "GOVERNMENT_AND_NON_PROFIT": "other",
    "RENT_AND_UTILITIES": "bills",
    "BANK_FEES": "bills",
    "LOAN_PAYMENTS": "bills",
    "OTHER": "other",
}

# Groups that are not spending at all. The category stays empty.
KIND_BY_DETAILED: Dict[str, str] = {
    "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT": "card_payment",
    "TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS": "saving",
    "TRANSFER_OUT_SAVINGS": "saving",
    # New in v2: buying crypto, which v1 had no label of its own for. Money
    # put into an investment is saving, as a brokerage transfer is.
    "TRANSFER_OUT_CRYPTO": "saving",
}
KIND_BY_PRIMARY: Dict[str, str] = {
    "INCOME": "income",
    "TRANSFER_IN": "transfer",
    "TRANSFER_OUT": "transfer",
    # New in v2. Borrowed money is not income: v1 called the same money
    # TRANSFER_IN_CASH_ADVANCES_AND_LOANS, a transfer, and so does Money.
    "LOAN_DISBURSEMENTS": "transfer",
}

# v1 labels that v2 renamed or moved, as (v2 primary, v2 detailed), from
# Plaid's taxonomy file (tests/pfc_taxonomy_all.csv). Every other v1 label
# is spelled the same in v2. A purchase stored under v1 is read as v2.
V1_RENAMED: Dict[str, Tuple[str, str]] = {
    "INCOME_WAGES": ("INCOME", "INCOME_SALARY"),
    "INCOME_OTHER_INCOME": ("INCOME", "INCOME_OTHER"),
    "TRANSFER_IN_CASH_ADVANCES_AND_LOANS": ("LOAN_DISBURSEMENTS", "LOAN_DISBURSEMENTS_OTHER_DISBURSEMENT"),
}

# Amazon's grocery delivery (the owner, 2026-11-11: Whole Foods orders come by
# delivery and post as "Amazon.com*..." in Shopping). The bank's own merchant
# category code tells them apart: a delivery is charged as a grocery store (5411)
# where ordinary Amazon retail is 5942 and third-party sellers 5942 too, and its
# tip posts apart as "Amazon Tips*...". Checked on 13 months of his card: 58
# grocery charges at 5411, none of the 126 other "Amazon.com*" ones, and every
# tip had a delivery. A name that is not Amazon's is left to Plaid's own reading.
GROCERY_STORE_MCC = "5411"


def grocery_delivery(name: Optional[str], merchant: Optional[str], mcc: Optional[str]) -> Optional[str]:
    """Why this purchase is a grocery delivery bought through Amazon, or None."""
    text = "{} {}".format(name or "", merchant or "").lower()
    if "amazon tips" in text:
        return "A tip on a grocery delivery"
    if "amazon" in text and str(mcc or "").strip() == GROCERY_STORE_MCC:
        return "Amazon grocery delivery (your bank codes it as a grocery store)"
    return None


# The same test as `grocery_delivery`, for a query over `transactions` (unaliased): migration 033 and
# the places a shop rule is applied to purchases already here (sorting.make_rule, rule_preview,
# rule_would_change) share it, so a rule you save for "Amazon" cannot take the deliveries back.
GROCERY_DELIVERY_SQL = (
    "(lower(coalesce(name, '') || ' ' || coalesce(merchant_name, '')) LIKE '%amazon tips%' "
    "OR (lower(coalesce(name, '') || ' ' || coalesce(merchant_name, '')) LIKE '%amazon%' "
    "AND trim(coalesce(mcc, '')) = '5411'))")


def keeps_deliveries(category: Optional[str]) -> str:
    """The clause that leaves a grocery delivery alone when a rule applies `category` to past
    purchases: nothing, for a rule that says Groceries (they are there already)."""
    return "" if category == "groceries" else " AND NOT " + GROCERY_DELIVERY_SQL


# Plaid's `transaction_code` (a separate field from the PFC, filled by some
# US banks; codes added Jul 2026): the bank's own word for what a line is.
# These three are fees whatever the PFC says, so they sort as Bank fees and
# raise the fee alert. A cash advance is not itself a fee, but it costs from
# the first day, so it raises the alert too. "membership fee" is left out:
# Plaid calls it "Annual or recurring membership fee", which is as likely a
# warehouse club's as a card's.
FEE_CODES: Dict[str, str] = {
    "late fee": "Late fee",
    "returned item fee": "Returned item fee",
    "bank charge": "Bank charge",
}
ALERT_CODES: Dict[str, str] = {**FEE_CODES, "cash advance": "Cash advance"}

CONFIDENT = ("VERY_HIGH", "HIGH")

# How a reason line names Plaid's group, for "Your bank calls it Coffee".
_WORDS = {"AND": "and", "TV": "TV", "ATM": "ATM", "BNPL": "BNPL", "EWA": "EWA"}


def describe(detailed: str) -> str:
    """FOOD_AND_DRINK_COFFEE -> 'Coffee'; the detailed name less its group."""
    if not detailed:
        return ""
    for primary in sorted(set(PRIMARY) | set(KIND_BY_PRIMARY), key=len, reverse=True):
        if detailed.startswith(primary + "_"):
            detailed = detailed[len(primary) + 1:]
            break
    words = [_WORDS.get(w, w.lower()) for w in detailed.split("_")]
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def to_v2(primary: Optional[str], detailed: Optional[str]) -> Tuple[str, str]:
    """A v1 label in v2's words; a v2 label (or anything else) as it is."""
    primary = primary or ""
    detailed = detailed or ""
    return V1_RENAMED.get(detailed) or (primary, detailed)


def from_plaid(primary: Optional[str], detailed: Optional[str]) -> Tuple[str, Optional[str]]:
    """(kind, category) for one of Plaid's labels, v1 or v2. Category is None
    for a kind that is not spending, or when Plaid gave nothing."""
    primary, detailed = to_v2(primary, detailed)
    kind = KIND_BY_DETAILED.get(detailed) or KIND_BY_PRIMARY.get(primary)
    if kind:
        return kind, None
    return "spend", DETAILED.get(detailed) or PRIMARY.get(primary)


def is_fee(detailed: Optional[str], code: Optional[str] = None) -> bool:
    """A charge the fee alert names: Plaid's Bank fees group, or a bank's own
    fee or cash advance code."""
    return (bool(detailed) and detailed.startswith("BANK_FEES_")) or (code or "") in ALERT_CODES


def fee_name(detailed: Optional[str], code: Optional[str] = None) -> str:
    """'Late fees' from the PFC when it's a bank fee, else the bank's code."""
    if detailed and detailed.startswith("BANK_FEES_"):
        return describe(detailed)
    return ALERT_CODES.get(code or "", "") or describe(detailed or "")
