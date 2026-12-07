#!/usr/bin/env python3
"""One-time cleanup for Discovery rows created before this session's
accuracy fixes existed — the pipeline's own corrections (the placeholder-
name backstop, retroactive premature-snoozing, the out-of-area check) only
ever apply when a matching candidate happens to get re-extracted in a later
run. A row nothing has re-surfaced since just sits exactly as it was.

Two passes, in order:

  1. Deterministic — the exact same rules run_discovery_pipeline already
     enforces on new candidates (see app/services/discoveries.py's
     _looks_like_a_placeholder_name and _snooze_premature), applied here to
     rows that already exist instead of ones just extracted. No judgment
     calls, no LLM call, always safe to run.

  2. LLM-assisted (skippable, needs a configured free-tier key) — for
     active rows with no opening_date and no opening_status at all (the
     genuinely ambiguous ones, since anything with either already went
     through the pipeline's own newer logic). Reviews each one against
     whatever's already stored — name, neighborhood, borough, cuisine,
     summary, source. No article text is available for these old rows; the
     model works from the same information a human reviewing the card by
     eye would have, so it can catch an obviously fabricated name or a
     summary that plainly describes a distant-future plan, but it can't
     recover a date or detail nothing here ever captured. Best-effort: a
     provider failure just skips this pass, same as the pipeline's own
     validation step.

Dry run by default — prints exactly what it would change and why, writes
nothing. Pass --apply to commit.

Usage:
    python3 scripts/cleanup_discoveries.py                # dry run, both passes
    python3 scripts/cleanup_discoveries.py --apply         # apply both passes
    python3 scripts/cleanup_discoveries.py --apply --skip-llm   # deterministic only
"""

import argparse
import sys

sys.path.insert(0, __file__.rsplit("/scripts/", 1)[0])

from sqlalchemy import select  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import Discovery  # noqa: E402
from app.services import discoveries as disco  # noqa: E402
from app.services.llm_providers import ProviderError, call_free_provider  # noqa: E402
from app.services.rate_limit import within_rate_limit  # noqa: E402


def _active_rows(db):
    return [row for row in db.scalars(select(Discovery)).all() if row.is_active]


def _deterministic_pass(rows, apply_changes):
    """Reuses the pipeline's own rule functions directly, not a
    reimplementation — this stays correct automatically if those rules
    change, rather than silently drifting out of sync with them."""
    for row in rows:
        if disco._looks_like_a_placeholder_name(row.name):
            print("DISMISS  {!r} — fabricated placeholder name".format(row.name))
            if apply_changes:
                row.status = "dismissed"
            continue

        if row.opening_date is not None:
            days_ahead = (row.opening_date - disco.now_local().date()).days
            if days_ahead > settings.discovery_max_days_ahead:
                print("SNOOZE   {!r} — opens {} ({} days out)".format(row.name, row.opening_date, days_ahead))
                if apply_changes:
                    disco._snooze_premature(row, row.opening_date)


def _build_recheck_prompt(rows):
    lines = [
        "{}. name: {} | neighborhood: {} | borough: {} | cuisine: {} | summary: {} | source: {}".format(
            i, row.name, row.neighborhood, row.borough, row.cuisine, row.summary, row.source_name
        )
        for i, row in enumerate(rows)
    ]
    listing = "\n".join(lines)
    return """Today's date is {today}. Below are restaurant entries sitting in a "new restaurant openings" review queue, each with whatever was extracted about it when it was first found — no source article text is available anymore, just these stored fields.

{listing}

For each entry, respond with an object: {{"index": <number>, "verdict": "ok", "remove", or "premature"}}.

Rules:
- "remove" when the name is clearly not a real, specific restaurant name — a vague description, a placeholder, an event or a person rather than a place.
- "premature" when the summary itself describes this as a distant future plan (a lease signing, a "someday" announcement, no near-term opening implied) rather than something opening soon or already open.
- "ok" for everything else, including whenever you're genuinely unsure — a human reviews every entry downstream regardless, so only flag what you're confident about.

Respond with ONLY a JSON array, one object per entry, no markdown fences, no preamble.""".format(
        today=disco.now_local().date().isoformat(), listing=listing
    )


def _llm_pass(rows, apply_changes):
    ambiguous = [row for row in rows if row.opening_date is None and row.opening_status is None]
    if not ambiguous:
        print("\nNo rows need the LLM-assisted recheck — every active row already has an opening_date or opening_status.")
        return

    print("\n{} row(s) have no date or status at all — asking the model to recheck them against what's stored:".format(len(ambiguous)))
    try:
        _, verdicts = call_free_provider(_build_recheck_prompt(ambiguous), 2000, within_rate_limit)
    except ProviderError as exc:
        print("  LLM recheck failed, skipping this pass: {}".format(exc))
        return
    if not isinstance(verdicts, list):
        print("  LLM recheck returned something unexpected, skipping this pass.")
        return

    for verdict in verdicts:
        if not isinstance(verdict, dict):
            continue
        index = verdict.get("index")
        if not (isinstance(index, int) and 0 <= index < len(ambiguous)):
            continue
        row = ambiguous[index]
        outcome = (verdict.get("verdict") or "").strip().lower()

        if outcome == "remove":
            print("DISMISS  {!r} — model flagged as not a real, specific opening".format(row.name))
            if apply_changes:
                row.status = "dismissed"
        elif outcome == "premature":
            print("SNOOZE   {!r} — model read the stored summary as a distant-future plan".format(row.name))
            if apply_changes:
                disco._snooze_premature(row, None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="Write the changes (default: dry run, prints only)")
    parser.add_argument("--skip-llm", action="store_true", help="Deterministic pass only, no provider call")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        rows = _active_rows(db)
        print("{} active discoveries to review.\n".format(len(rows)))

        _deterministic_pass(rows, args.apply)
        if not args.skip_llm:
            _llm_pass(rows, args.apply)

        if args.apply:
            db.commit()
            print("\nChanges committed.")
        else:
            db.rollback()
            print("\nDry run — nothing was changed. Re-run with --apply to commit.")
    finally:
        db.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
