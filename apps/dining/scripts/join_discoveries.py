#!/usr/bin/env python3
"""Clean up the Discoveries rows made before a place was recognized under more
than one wording (app/services/place_match.py).

Two steps, so that what is changed is exactly what was looked at:

    python3 scripts/join_discoveries.py --plan plan.json     # changes nothing
    python3 scripts/join_discoveries.py --apply plan.json    # changes what the plan lists

The plan says, for every row, what would happen and why:

  joined      another row is the same restaurant; that one stays
  event       lasts a day, a few nights, a week or two
  pop_up      a pop-up or a residency
  phrase      the name is a description, not a name
  made_up     the article is a headline, and the name isn't in it
  unsure      nothing is done; a person should look

A row the owner dismissed, approved or snoozed keeps that choice, and it holds
for the copies joined to it. Rows from NYC Today are left alone.

--apply skips a row that has changed since the plan was made. It first writes
every row it touches to <plan>.undo.json; `--undo <plan>.undo.json` puts them
back.
"""

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from difflib import SequenceMatcher
from itertools import combinations
from typing import Any, Dict, List
from urllib.parse import urlsplit

sys.path.insert(0, __file__.rsplit("/scripts/", 1)[0])

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models import Discovery  # noqa: E402
from app.services import discoveries as disco  # noqa: E402
from app.services import place_match as match  # noqa: E402
from app.services.news_search import fetch_google_news_rss  # noqa: E402

# A name that isn't in its own headline but kept turning up may have been named by
# other articles since: too many sightings to call it made up.
SEEN_OFTEN = 6
COLUMNS = [c.name for c in Discovery.__table__.columns]
FILLED_FROM_COPIES = ("neighborhood", "borough", "cuisine", "summary", "buzz_note", "opening_status")


def current_headlines() -> Dict[str, str]:
    """Link to headline, for the articles Google News still serves. The queue
    keeps an article's link but not its title."""
    found: Dict[str, str] = {}
    for _tier, query in disco._tiers():
        for article in fetch_google_news_rss(query, limit=100):
            if article.link:
                found[article.link] = disco._headline_key(article)
    return found


def _is_headline_only(row: Discovery) -> bool:
    return urlsplit(row.source_url or "").hostname == "news.google.com"


def _why_not_a_place(row: Discovery, headlines: Dict[str, str]):
    if match.says_it_is_temporary(row.summary):
        return "pop_up" if match.mentions_a_pop_up(row.summary) else "event", row.summary
    if disco._looks_like_a_placeholder_name(row.name) or match.is_a_description(row.name, _is_headline_only(row)):
        return "phrase", "a description, not a name"
    headline = headlines.get(row.source_url or "")
    if headline and not any(match.is_grounded(row.name, h) for h in headlines.values()):
        if (row.times_seen or 0) >= SEEN_OFTEN:
            return "unsure", "not in its headline, but seen {} times: {}".format(row.times_seen, headline)
        return "made_up", "the headline is: {}".format(headline)
    return None


def _clusters(rows: List[Discovery], headlines: Dict[str, str]) -> List[List[Discovery]]:
    index = match.PlaceIndex.of(rows)
    leader = {row.id: row.id for row in rows}

    def top(i: int) -> int:
        while leader[i] != i:
            i = leader[i]
        return i

    for row in rows:
        for other in index.find(match.place_of(row), headlines.get(row.source_url or "")):
            leader[top(other.id)] = top(row.id)
    groups = defaultdict(list)
    for row in rows:
        groups[top(row.id)].append(row)
    return [group for group in groups.values() if len(group) > 1]


def _spread_out(group: List[Discovery]) -> bool:
    seen = [match.place_of(r) for r in group]
    return any(match._elsewhere(a, b) for a in seen for b in seen)


def _alike(rows: List[Discovery]) -> List[List[Discovery]]:
    """Pairs in one neighborhood the rules keep apart and a person might not."""
    seen = [match.place_of(r) for r in rows]
    return [
        [a.row, b.row] for a, b in combinations(seen, 2)
        if a.neighborhood and a.neighborhood == b.neighborhood and (
            (a.core and a.core == b.core)
            or SequenceMatcher(None, a.key, b.key).ratio() >= 0.86
        )
    ]


def _keeper(group: List[Discovery]) -> Discovery:
    """The owner's own decision first, then the row the news has mentioned
    most, then the plainest name."""
    decided = {"approved": 0, "dismissed": 1, "new": 2}
    return min(group, key=lambda r: (
        decided.get(r.status, 2), -(r.times_seen or 0), len(match._telling_words(r.name)), r.id,
    ))


def make_plan(rows: List[Discovery], headlines: Dict[str, str]) -> Dict[str, Any]:
    rows = [r for r in rows if not (r.source_name or "").startswith("NYC Today")]
    remove: List[Dict[str, Any]] = []
    unsure: List[Dict[str, Any]] = []
    places: List[Discovery] = []
    for row in rows:
        why = _why_not_a_place(row, headlines) if row.status == "new" else None
        if why and why[0] == "unsure":
            unsure.append({"ids": [row.id], "names": [row.name], "why": why[1]})
        elif why:
            remove.append({"id": row.id, "name": row.name, "group": why[0], "why": why[1]})
        else:
            places.append(row)
            if row.status == "new" and match.mentions_a_pop_up(row.summary):
                unsure.append({"ids": [row.id], "names": [row.name],
                               "why": "reads as lasting, kept: {}".format(row.summary)})

    join: List[Dict[str, Any]] = []
    groups = []
    for group in _clusters(places, headlines):
        if not _spread_out(group):
            groups.append(group)
            continue
        # A row that doesn't say where it is can tie two branches together. It
        # is set aside, and the rest looked at again.
        placed = [r for r in group if match.place_of(r).neighborhood]
        again = _clusters(placed, headlines)
        groups.extend(g for g in again if not _spread_out(g))
        loose = [r for r in group if r not in placed or any(r in g for g in again if _spread_out(g))]
        if loose:
            unsure.append({"ids": [r.id for r in loose], "names": [r.name for r in loose],
                           "why": "same name as a place elsewhere, and not clear which it is"})
    for group in groups:
        keep = _keeper(group)
        copies = [r for r in group if r is not keep and r.status == "new"]
        if copies:
            join.append({"keep": keep.id, "name": keep.name, "status": keep.status,
                         "copies": [{"id": r.id, "name": r.name} for r in copies]})

    joined = {c["id"] for j in join for c in j["copies"]}
    for pair in _alike([r for r in places if r.status == "new" and r.id not in joined]):
        unsure.append({"ids": [r.id for r in pair], "names": [r.name for r in pair],
                       "why": "alike and in one neighborhood, kept apart"})
    unchecked = defaultdict(list)
    for row in places:
        if row.status == "new" and row.id not in joined and _is_headline_only(row) \
                and row.source_url not in headlines:
            unchecked[row.source_url].append(row)
    for group in unchecked.values():
        if len(group) > 1:
            unsure.append({"ids": [r.id for r in group], "names": [r.name for r in group],
                           "why": "all from one headline that is no longer served, so not checked"})
    return {"made_at": disco.now_local().isoformat(), "rows": len(rows),
            "join": join, "remove": remove, "unsure": unsure}


def _saved(row: Discovery) -> Dict[str, Any]:
    out = {}
    for column in COLUMNS:
        value = getattr(row, column)
        out[column] = value.isoformat() if isinstance(value, (date, datetime)) else value
    return out


def _restored(saved: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(saved)
    for column in Discovery.__table__.columns:
        kind = column.type.python_type
        if out.get(column.name) is not None and kind in (date, datetime):
            out[column.name] = kind.fromisoformat(out[column.name])
    return out


def _fill_from(keep: Discovery, copy: Discovery) -> None:
    for column in FILLED_FROM_COPIES:
        if getattr(keep, column) is None:
            setattr(keep, column, getattr(copy, column))
    if disco._precision_rank(copy.opening_date, copy.opening_date_precision) > disco._precision_rank(
        keep.opening_date, keep.opening_date_precision
    ):
        keep.opening_date, keep.opening_date_precision = copy.opening_date, copy.opening_date_precision
    until = copy.snoozed_until if copy.is_snoozed else None
    if until is not None and (keep.snoozed_until is None or until > keep.snoozed_until):
        keep.snoozed_until = until


def apply_plan(db, plan: Dict[str, Any], save_undo) -> Dict[str, int]:
    """Carry out a plan. `save_undo` is given every row about to change, before
    any does."""
    def unchanged(item, status="new"):
        row = db.get(Discovery, item["id"])
        return row if row is not None and row.name == item["name"] and row.status == status else None

    joins, removals, skipped = [], [], 0
    for entry in plan["join"]:
        keep = unchanged({"id": entry["keep"], "name": entry["name"]}, entry["status"])
        copies = [unchanged(c) for c in entry["copies"]]
        if keep is None:
            skipped += len(copies)
            continue
        joins.append((keep, [c for c in copies if c is not None]))
        skipped += copies.count(None)
    for entry in plan["remove"]:
        row = unchanged(entry)
        if row is None:
            skipped += 1
        else:
            removals.append(row)

    touched = [k for k, _ in joins] + [c for _, copies in joins for c in copies] + removals
    save_undo([_saved(row) for row in touched])
    for keep, copies in joins:
        for copy in copies:
            if keep.status == "new":
                _fill_from(keep, copy)
            db.delete(copy)
    for row in removals:
        db.delete(row)
    db.commit()
    return {"joined": sum(len(c) for _, c in joins), "removed": len(removals), "skipped": skipped}


def undo(db, saved: List[Dict[str, Any]]) -> int:
    for row in saved:
        db.merge(Discovery(**_restored(row)))
    db.commit()
    return len(saved)


def _print(plan: Dict[str, Any]) -> None:
    copies = sum(len(j["copies"]) for j in plan["join"])
    groups = Counter(r["group"] for r in plan["remove"])
    print("{} rows looked at. {} copies would join {} places; {} would be removed ({}); {} groups to look at.".format(
        plan["rows"], copies, len(plan["join"]), len(plan["remove"]),
        ", ".join("{} {}".format(n, g) for g, n in groups.most_common()) or "none", len(plan["unsure"])))
    for j in plan["join"]:
        print("JOIN     {!r} takes {}".format(j["name"], ", ".join(repr(c["name"]) for c in j["copies"])))
    for r in sorted(plan["remove"], key=lambda r: r["group"]):
        print("REMOVE   {:8} {!r}: {}".format(r["group"], r["name"], r["why"]))
    for u in plan["unsure"]:
        print("UNSURE   {}: {}".format(", ".join(map(repr, u["names"])), u["why"]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--plan", metavar="FILE", help="Write what would change, and change nothing")
    what.add_argument("--apply", metavar="FILE", help="Carry out a plan")
    what.add_argument("--undo", metavar="FILE", help="Put back what --apply changed")
    parser.add_argument("--headlines", metavar="FILE", help="With --plan: a saved link-to-headline JSON file")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        if args.plan:
            if args.headlines:
                with open(args.headlines) as f:
                    headlines = json.load(f)
            else:
                headlines = current_headlines()
            plan = make_plan(list(db.scalars(select(Discovery).order_by(Discovery.id)).all()), headlines)
            with open(args.plan, "w") as f:
                json.dump(plan, f, indent=1, ensure_ascii=False)
            _print(plan)
        elif args.apply:
            with open(args.apply) as f:
                plan = json.load(f)

            def save_undo(saved):
                # "x": a second --apply must not write over the first one's way back.
                with open(args.apply + ".undo.json", "x") as f:
                    json.dump(saved, f, ensure_ascii=False)

            print("{joined} joined, {removed} removed, {skipped} skipped (changed since the plan).".format(
                **apply_plan(db, plan, save_undo)))
        else:
            with open(args.undo) as f:
                print("{} rows put back.".format(undo(db, json.load(f))))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
