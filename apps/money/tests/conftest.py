"""Money's tests: a fresh database each, no scheduler, no network, a real key.

`plaid_tx` builds a transaction the way Plaid's /transactions/sync sends one
(field names from its API reference), so the code under test reads the same
shape it will read from the bank.
"""

from __future__ import annotations

import base64
import itertools
import os
import shutil
from typing import Any, Dict, Optional

import pytest

from apps.money import db, store, vault

_ids = itertools.count(1)


@pytest.fixture(autouse=True)
def no_scheduler(monkeypatch):
    monkeypatch.setenv("BACKUP_ENABLED", "false")
    monkeypatch.setenv("MONEY_SYNC_ENABLED", "false")


# No real network: the repo-root conftest.py blocks it, sync and async. A fixture here of the same name,
# `no_real_network`, shadowed that one for every Money test and blocked only the sync transport (second
# review, Nov 20); keep that name free.


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("MONEY_TOKEN_KEY", base64.urlsafe_b64encode(b"k" * 32).decode())


@pytest.fixture(scope="session")
def migrated(tmp_path_factory):
    """One empty, migrated database for the run. Replaying every migration for each of 1,500 tests was
    about half the time they took."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(db, "DB_PATH", str(tmp_path_factory.mktemp("money") / "migrated.db"))
        db.migrate_only()
        # Closing the last connection folds the -wal file in, so the one file is all of it.
        assert not os.path.exists(db.DB_PATH + "-wal")
        return db.DB_PATH


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch, migrated):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "money.db"))
    db.reset_for_tests()
    shutil.copyfile(migrated, db.DB_PATH)
    yield
    db.reset_for_tests()


@pytest.fixture
def conn():
    c = db.connect()
    yield c
    c.close()


def add_login(conn, name="American Express", kind="bank", item_id=None, token="access-sandbox-1") -> int:
    item_id = item_id or "item-{}".format(next(_ids))
    cur = conn.execute("INSERT INTO logins (item_id, institution_name, kind, token) VALUES (?,?,?,?)",
                       (item_id, name, kind, vault.seal(token, item_id)))
    conn.commit()
    return cur.lastrowid


def plaid_account(account_id: str, type_: str, subtype: str, current: float, available: Optional[float] = None,
                  name: str = "", mask: str = "0000", limit: Optional[float] = None) -> Dict[str, Any]:
    return {"account_id": account_id, "name": name or account_id, "official_name": None, "mask": mask,
            "type": type_, "subtype": subtype,
            "balances": {"current": current, "available": available, "limit": limit, "iso_currency_code": "USD"}}


def add_account(conn, login_id: int, account_id: str, type_: str = "depository", subtype: str = "checking",
                current: float = 1000.0, available: Optional[float] = None, name: str = "", **flags) -> str:
    store.upsert_accounts(conn, login_id, [plaid_account(account_id, type_, subtype, current, available, name)])
    for k, v in flags.items():
        conn.execute("UPDATE accounts SET {}=? WHERE id=?".format(k), (v, account_id))
    conn.commit()
    return account_id


def plaid_tx(account_id: str, amount: float, day: str, merchant: Optional[str] = "Blue Bottle",
             primary: Optional[str] = "FOOD_AND_DRINK", detailed: Optional[str] = "FOOD_AND_DRINK_COFFEE",
             confidence: Optional[str] = "VERY_HIGH", tx_id: Optional[str] = None, pending: bool = False,
             pending_id: Optional[str] = None, entity: Optional[str] = None, name: Optional[str] = None,
             authorized_datetime: Optional[str] = None, country: Optional[str] = "US") -> Dict[str, Any]:
    return {
        "transaction_id": tx_id or "tx-{}".format(next(_ids)),
        "account_id": account_id,
        "amount": amount,
        "iso_currency_code": "USD",
        "unofficial_currency_code": None,
        "date": day,
        "authorized_date": day,
        "authorized_datetime": authorized_datetime,
        "datetime": None,
        "name": name or (merchant or "UNKNOWN").upper(),
        "merchant_name": merchant,
        "merchant_entity_id": entity or ("ent-" + merchant.lower().replace(" ", "-") if merchant else None),
        "logo_url": "https://logo.example/{}.png".format((merchant or "x").lower().replace(" ", "")),
        "website": "{}.example".format((merchant or "x").lower().replace(" ", "")),
        "location": {"address": "1 Main St", "city": "New York", "region": "NY", "postal_code": "10001",
                     "country": country, "lat": 40.7, "lon": -74.0, "store_number": None},
        "payment_channel": "in store",
        "pending": pending,
        "pending_transaction_id": pending_id,
        "personal_finance_category": ({"primary": primary, "detailed": detailed, "confidence_level": confidence}
                                      if primary else None),
        "merchant_category_code": "5814",
        "counterparties": [],
    }


def insert(conn, *txs) -> list:
    ids = store.upsert_transactions(conn, txs)
    conn.commit()
    return ids


def add_holding(conn, security_id: str = "s-aapl", day: str = "2026-10-31") -> str:
    """One brokerage account holding one stock, for the route walks that need
    a real `{security_id}` to fill in GET /holdings/{security_id}."""
    login = add_login(conn, "Robinhood", kind="investments")
    add_account(conn, login, "rh-{}".format(security_id), "investment", "brokerage", current=2000, name="Individual")
    store.upsert_securities(conn, [{"security_id": security_id, "name": "Apple", "ticker_symbol": "AAPL",
                                    "type": "equity"}])
    store.upsert_holdings(conn, day, [{"account_id": "rh-{}".format(security_id), "security_id": security_id,
                                       "quantity": 10, "institution_price": 200, "institution_value": 2000,
                                       "cost_basis": 1500}])
    conn.commit()
    return security_id
