"""Check Money's settings and Plaid keys, without printing any of them.

Run inside the container, as the app's user:

    docker exec -u 99:100 super-app python -m apps.money.probe

Settings are shown by name and length only. With PLAID_ENV=sandbox it goes
further: it makes a test login at Plaid's fake bank, pulls its transactions
and card statements, sorts them in memory, prints counts, and removes the
test login. Nothing is written to money.db. With PLAID_ENV=production it only
asks Plaid for a connect token, which proves the keys without touching a bank.

With every device that had Face ID for Money lost, this clears the passkeys
(and nothing else), so the next "Show the shop" sets Face ID up again:

    docker exec -u 99:100 super-app python -m apps.money.probe --forget-passkeys
"""

from __future__ import annotations

import os
import sqlite3
import sys
from collections import Counter

NAMES = ("PLAID_CLIENT_ID", "PLAID_SECRET", "PLAID_ENV", "PLAID_REDIRECT_URI", "MONEY_TOKEN_KEY")


def main() -> int:
    from apps.money import plaid, vault

    print("Settings (by name and length only):")
    for name in NAMES:
        value = os.environ.get(name) or ""
        shown = value if name == "PLAID_ENV" else ("{} characters".format(len(value)) if value else "not set")
        print("  {:<20} {}".format(name, shown))
    print("  token vault          {}".format("ready" if vault.configured() else "NOT READY: " + _vault_problem()))

    config = plaid.Config.from_env()
    problem = config.problem()
    if problem:
        print("\nPlaid: {}".format(problem))
        return 1
    client = plaid.Client(config)
    try:
        client.link_token("bank")
        print("\nPlaid: the keys work ({}).".format(config.env))
        if config.env != "sandbox":
            print("Production: stopping here, so no bank is touched.")
            return 0
        return _sandbox(client)
    except plaid.PlaidError as exc:
        print("\nPlaid said no: {}".format(exc))
        return 1
    finally:
        client.close()


def _vault_problem() -> str:
    from apps.money import vault

    try:
        vault.seal("x", "y")
    except vault.VaultError as exc:
        return str(exc)
    return ""


def _sandbox(client) -> int:
    # plaid too: main()'s import is local to main, and without this one the loans line was a NameError
    # its own catch-all printed as "not available" on every run.
    from apps.money import categories, db, plaid
    from core import migrate

    public = client.sandbox_public_token(products=["transactions", "liabilities"])
    got = client.exchange(public)
    token = got["access_token"]
    try:
        result = client.transactions_sync(token, "")
        print("Sandbox bank: {} accounts, {} transactions (status {}).".format(
            len(result["accounts"]), len(result["added"]), result["status"] or "unknown"))
        if not result["added"]:
            print("  (A new login's history can take a minute to be ready; run this again.)")
        kinds = Counter(categories.from_plaid(
            (t.get("personal_finance_category") or {}).get("primary"),
            (t.get("personal_finance_category") or {}).get("detailed"))[1] or "(a kind, not spending)"
            for t in result["added"])
        for name, n in kinds.most_common():
            print("  {:<28} {}".format(name, n))
        try:
            owed = client.liabilities(token)
            print("Card statements: {}".format(len(owed["credit"])))
            print("Loans: {}".format(", ".join("{} {}".format(kind, len(owed[kind]))
                                               for kind in plaid.LIABILITY_KINDS if kind != "credit")))
        except Exception as exc:                   # noqa: BLE001 — a probe reports, it does not stop
            print("Card statements: not available ({})".format(exc))
        conn = sqlite3.connect(":memory:")
        migrate.run(conn, db.MIGRATIONS_DIR)
        conn.close()
        print("money.db's schema applies cleanly.")
    finally:
        client.remove(token)
        print("Removed the test login.")
    return 0


def forget_passkeys() -> int:
    from apps.money import db, passkeys

    db.migrate_only()
    conn = db.connect()
    try:
        n = passkeys.forget_all(conn)
        conn.commit()
    finally:
        conn.close()
    print("Forgot {} passkey{}. Face ID is still on; the next check sets it up again.".format(n, "" if n == 1 else "s"))
    return 0


if __name__ == "__main__":
    sys.exit(forget_passkeys() if "--forget-passkeys" in sys.argv[1:] else main())
