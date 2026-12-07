"""Every model call, written down (docs/specs/ai.md: "every call to ai_log").

The table has been in the mirror database since phase 2 (`mirror_migrations/
002_mirror.sql`) and nothing wrote to it. The capture filer is the first
feature to: feature, model, the prompt and the reply, how long it took, and
how it ended. It stays on this server — the mirror database is the app's own
file, backed up with the rest — so a personal prompt logged here goes nowhere
it had not already gone.

Never raises: a call that worked must not fail because its log line could not
be written.
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from core import pricing

log = logging.getLogger("core.ai_log")

# Enough to see what was asked and answered; a pasted page is not kept whole.
# An email's text is kept as the model was sent it (core.mail_extract cuts it to
# MODEL_TEXT_CHARS first), and Disconnect deletes it with the bodies (`forget`).
MAX_TEXT = 8000

# How long a call is kept (decided Nov 15): long enough to look back over a
# season of use, short enough that the file stops growing. Pruned nightly by
# the mirror's sweep, and at most once a day by `record` itself, so the log is
# held to this even where the mirror's jobs are off (review Nov 15, core F2).
RETAIN_DAYS = 90
_pruned_on = ""


def _int(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def record(feature: str, model: str, prompt: str, response: str, latency_ms: int, outcome: str,
           tokens_in: int = 0, tokens_out: int = 0, cached_tokens: int = 0,
           cache_write_tokens: int = 0, cost_usd: Optional[float] = None) -> None:
    """One call. Tokens are what the provider reported (0 when it sent none):
    `tokens_in` everything the model read, of which `cached_tokens` came from
    the cache and `cache_write_tokens` were written to it. `cost_usd` is what
    the call cost, priced per response by core.llm; when a caller does not
    say, it is priced here from the tokens (core/pricing.py)."""
    if "PYTEST_CURRENT_TEST" in os.environ and not os.environ.get("MIRROR_DB_PATH"):
        # A test that makes a model call without pointing the mirror somewhere
        # would otherwise write into the repository's own data/mirror.db. The
        # tests about this log set MIRROR_DB_PATH, so they still write.
        return
    if cost_usd is None:
        cost_usd = pricing.cost(model, tokens_in, tokens_out, cached_tokens, cache_write_tokens)
    # Counted before the insert is tried, so a row the mirror cannot take
    # ("database is locked" during a long sweep) still counts against the cap.
    _add_to_tally(cost_usd)
    try:
        from core import mirror

        conn = mirror.connect()
        try:
            conn.execute(
                "INSERT INTO ai_log (id, feature, model, prompt, response, tokens_in, tokens_out, "
                "cached_tokens, cache_write_tokens, cost_usd, latency_ms, outcome, at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (uuid.uuid4().hex, feature or "unattributed", model or "", (prompt or "")[:MAX_TEXT],
                 (response or "")[:MAX_TEXT], _int(tokens_in), _int(tokens_out), _int(cached_tokens),
                 _int(cache_write_tokens), round(max(0.0, float(cost_usd or 0.0)), 6),
                 int(latency_ms), outcome, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:                          # noqa: BLE001 — a log line never fails the call
        log.warning("ai_log: could not record a %s call: %s: %s", feature, type(exc).__name__, exc)
        return
    global _pruned_on
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if _pruned_on != today:
        _pruned_on = today
        prune()


def prune(days: int = RETAIN_DAYS) -> int:
    """Delete calls older than `days`. Never raises; returns how many went."""
    try:
        from core import mirror

        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn = mirror.connect()
        try:
            cur = conn.execute("DELETE FROM ai_log WHERE at < ?", (cutoff,))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()
    except Exception as exc:                          # noqa: BLE001 — pruning never fails a caller
        log.warning("ai_log: could not prune: %s: %s", type(exc).__name__, exc)
        return 0


def forget(feature: str) -> int:
    """Blank the prompt and the reply of every call a feature made (mail's
    Disconnect: the email text in a prompt goes with the bodies). Never
    raises; returns how many were blanked.

    The rows stay, with their model, tokens and dollars: deleting them took
    today's mail spend out of the daily cap's sum, so a Disconnect and
    reconnect let the cap through again (review Nov 20, L1). The text is
    what Disconnect promised to remove, and it is gone."""
    try:
        from core import mirror

        conn = mirror.connect()
        try:
            cur = conn.execute("UPDATE ai_log SET prompt = '', response = '' WHERE feature = ? "
                               "AND (prompt != '' OR response != '')", (feature,))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()
    except Exception as exc:                          # noqa: BLE001
        log.warning("ai_log: could not forget %s: %s: %s", feature, type(exc).__name__, exc)
        return 0


def _cost(row: Dict[str, Any]) -> float:
    """What a row cost: as recorded, or, for a row logged before the ledger
    (cost_usd NULL), priced from its tokens now."""
    if row.get("cost_usd") is not None:
        return float(row["cost_usd"])
    return pricing.cost(row.get("model") or "", row.get("tokens_in") or 0, row.get("tokens_out") or 0,
                        row.get("cached_tokens") or 0, row.get("cache_write_tokens") or 0)


_COLUMNS = ("feature", "model", "latency_ms", "outcome", "at", "tokens_in", "tokens_out", "cached_tokens",
            "cache_write_tokens", "cost_usd")


def recent(limit: int = 50, feature: str = "") -> list:
    from core import mirror

    conn = mirror.connect()
    try:
        sql = "SELECT {} FROM ai_log".format(", ".join(_COLUMNS))
        args: tuple = ()
        if feature:
            sql += " WHERE feature = ?"
            args = (feature,)
        rows = conn.execute(sql + " ORDER BY at DESC LIMIT ?", args + (limit,)).fetchall()
        out = [dict(zip(_COLUMNS, r)) for r in rows]
    finally:
        conn.close()
    for row in out:
        row["cost_usd"] = _cost(row)
    return out


def _rows_since(since: str) -> List[Dict[str, Any]]:
    from core import mirror

    conn = mirror.connect()
    try:
        rows = conn.execute("SELECT {} FROM ai_log WHERE at >= ? ORDER BY at".format(", ".join(_COLUMNS)),
                            (since,)).fetchall()
    finally:
        conn.close()
    return [dict(zip(_COLUMNS, r)) for r in rows]


def summary(days: int = 7) -> list:
    """Per feature over the last `days`: calls, failures, the typical
    (median) time and what it cost, newest feature activity first."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    by: dict = {}
    for row in _rows_since(since):
        entry = by.setdefault(row["feature"], {"feature": row["feature"], "calls": 0, "failed": 0,
                                               "latencies": [], "last": row["at"],
                                               "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0})
        entry["tokens_in"] += row["tokens_in"] or 0
        entry["tokens_out"] += row["tokens_out"] or 0
        entry["cost_usd"] += _cost(row)
        entry["calls"] += 1
        entry["failed"] += row["outcome"] not in ("ok",)
        entry["latencies"].append(row["latency_ms"])
        entry["last"] = row["at"]
    out = []
    for entry in by.values():
        lat = sorted(entry.pop("latencies"))
        entry["typical_ms"] = lat[len(lat) // 2] if lat else 0
        entry["cost_usd"] = round(entry["cost_usd"], 6)
        out.append(entry)
    return sorted(out, key=lambda e: e["last"], reverse=True)


# ── Dollars per day ─────────────────────────────────────────────────────────


def _zone():
    """The app's day: TZ (America/New_York on the server)."""
    from zoneinfo import ZoneInfo

    try:
        return ZoneInfo((os.environ.get("TZ") or "America/New_York").strip())
    except Exception:                                 # noqa: BLE001 — an odd TZ is not worth a crash
        return ZoneInfo("America/New_York")


def _local_midnight_utc(days_back: int = 0) -> str:
    """Local midnight `days_back` days ago, as the UTC stamp ai_log stores."""
    zone = _zone()
    local = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_back)
    # Rebuilt from the date, so a day that crossed a DST change gets its own offset.
    local = datetime(local.year, local.month, local.day, tzinfo=zone)
    return local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# What this process has recorded today, whether or not the row was written
# (review Nov 20, L1). The cap uses the larger of this and the ledger: the
# ledger alone under-counts when an insert fails, and this alone forgets what
# was spent before a restart. Keyed by the mirror's path as well as the day,
# so a test pointing the mirror at a fresh file starts from nothing.
_tally_lock = threading.Lock()
_tally: Dict[Any, float] = {}


def _tally_key():
    from core import mirror

    return (datetime.now(_zone()).strftime("%Y-%m-%d"), mirror.path())


def _add_to_tally(cost_usd: Optional[float]) -> None:
    try:
        amount = max(0.0, float(cost_usd or 0.0))
        key = _tally_key()
    except Exception:                                 # noqa: BLE001 — never fails the call
        return
    if not amount:
        return
    with _tally_lock:
        for stale in [k for k in _tally if k[0] != key[0]]:
            del _tally[stale]
        _tally[key] = _tally.get(key, 0.0) + amount


def tallied_today() -> float:
    with _tally_lock:
        return round(_tally.get(_tally_key(), 0.0), 6)


def spent_today() -> float:
    """Dollars spent on model calls since local midnight (core/budget.py's
    daily cap): the ledger's sum, or this process's own tally when that is
    larger. 0 for a test that has not pointed the mirror anywhere. Raises
    when the ledger cannot be read; the cap decides what that means."""
    if "PYTEST_CURRENT_TEST" in os.environ and not os.environ.get("MIRROR_DB_PATH"):
        return 0.0
    ledger = round(sum(_cost(r) for r in _rows_since(_local_midnight_utc())), 6)
    return max(ledger, tallied_today())


def daily(days: int = 7) -> list:
    """Per local day, newest first, over the last `days` (today included):
    calls, how many were paid, and dollars."""
    zone = _zone()
    by: Dict[str, Dict[str, Any]] = {}
    for back in range(days):
        day = (datetime.now(zone) - timedelta(days=back)).strftime("%Y-%m-%d")
        by[day] = {"day": day, "calls": 0, "paid_calls": 0, "cost_usd": 0.0}
    for row in _rows_since(_local_midnight_utc(days - 1)):
        try:
            at = datetime.strptime(row["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        entry = by.get(at.astimezone(zone).strftime("%Y-%m-%d"))
        if entry is None:
            continue
        entry["calls"] += 1
        entry["paid_calls"] += pricing.is_paid(row["model"] or "")
        entry["cost_usd"] += _cost(row)
    for entry in by.values():
        entry["cost_usd"] = round(entry["cost_usd"], 6)
    return sorted(by.values(), key=lambda e: e["day"], reverse=True)
