"""Data access for kitchen, kept out of the route handlers.

The Express version put `db.prepare(...)` statements at module scope in each
route file, which worked because better-sqlite3 is synchronous and there is one
connection. That does not translate — SQLAlchemy hands a session per request —
so the queries live here and take a session.

Ordering is preserved exactly from the SQL the routes used, including the
tiebreaks. `recipe_audits.audited_at` has one-second resolution, so `rowid`
breaks ties there: clicking "Audit" twice in the same second must not reorder
the history.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import delete, insert, literal_column, select, text, update
from sqlalchemy.orm import Session

from kitchen.db import (
    CookLogEntry,
    PantryItem,
    PlannedMeal,
    Recipe,
    RecipeAudit,
    RecipeMark,
    RecipeTrash,
    recipe_equipment,
    recipe_steps,
    recipe_tools,
)
from kitchen.shape import row_to_planned_meal, row_to_recipe

PANTRY_KINDS = ("veg", "protein", "pantry")


def new_id() -> str:
    return str(uuid.uuid4())


# ── Planned meals ────────────────────────────────────────────────────────────


def list_planned(session: Session, start: str, end: str) -> List[Dict[str, Any]]:
    """Everything planned between two dates, inclusive, in date order.

    Recipe titles are resolved in one extra query rather than one per row — the
    same mistake `list_recipes` was making, and this list is read on every open
    of the week view.
    """
    rows = list(session.scalars(
        select(PlannedMeal)
        .where(PlannedMeal.date >= start, PlannedMeal.date <= end)
        .order_by(PlannedMeal.date, PlannedMeal.created_at)
    ))
    if not rows:
        return []
    ids = {r.recipe_id for r in rows if r.recipe_id}
    titles = {}
    if ids:
        titles = {
            rid: title for rid, title in session.execute(
                select(Recipe.id, Recipe.title).where(Recipe.id.in_(ids))
            ).all()
        }
    return [row_to_planned_meal(r, titles.get(r.recipe_id, "")) for r in rows]


def get_planned(session: Session, planned_id: str) -> Optional[PlannedMeal]:
    return session.get(PlannedMeal, planned_id)


def add_planned(session: Session, body: Dict[str, Any]) -> Dict[str, Any]:
    row = PlannedMeal(
        id=new_id(),
        date=str(body.get("date") or "").strip(),
        recipe_id=(body.get("recipeId") or None),
        title=(str(body.get("title") or "").strip() or None),
        note=(str(body.get("note") or "").strip() or None),
        servings=body.get("servings"),
    )
    session.add(row)
    session.flush()
    title = ""
    if row.recipe_id:
        found = session.get(Recipe, row.recipe_id)
        title = found.title if found else ""
    return row_to_planned_meal(row, title)


# ── Recipes ──────────────────────────────────────────────────────────────────


def get_recipe_row(session: Session, recipe_id: str) -> Optional[Recipe]:
    return session.get(Recipe, recipe_id)


def _equipment(session: Session, recipe_id: str) -> List:
    return list(
        session.execute(
            select(recipe_equipment).where(recipe_equipment.c.recipe_id == recipe_id)
        )
    )


def _tools(session: Session, recipe_id: str) -> List:
    return list(
        session.execute(
            select(recipe_tools)
            .where(recipe_tools.c.recipe_id == recipe_id)
            .order_by(recipe_tools.c.sort)
        )
    )


def _steps(session: Session, recipe_id: str) -> List:
    """Descending t_minus: the timeline reads backwards from serving."""
    return list(
        session.execute(
            select(recipe_steps)
            .where(recipe_steps.c.recipe_id == recipe_id)
            .order_by(recipe_steps.c.t_minus.desc())
        )
    )


def audits(session: Session, recipe_id: str) -> List[RecipeAudit]:
    """Most recent first. rowid breaks ties because audited_at only has
    one-second resolution and "Audit" can be clicked repeatedly."""
    return list(
        session.scalars(
            select(RecipeAudit)
            .where(RecipeAudit.recipe_id == recipe_id)
            # rowid is SQLite's implicit column, referenced literally rather
            # than mapped — declaring it would create a real column the
            # production schema does not have.
            .order_by(RecipeAudit.audited_at.desc(), literal_column("rowid").desc())
        )
    )


def load_full(session: Session, recipe_id: str) -> Optional[Dict[str, Any]]:
    row = get_recipe_row(session, recipe_id)
    if row is None:
        return None
    return row_to_recipe(
        row,
        _equipment(session, recipe_id),
        _tools(session, recipe_id),
        _steps(session, recipe_id),
        audits(session, recipe_id),
    )


def _group_by_recipe(rows) -> Dict[str, List]:
    out: Dict[str, List] = {}
    for row in rows:
        out.setdefault(row.recipe_id, []).append(row)
    return out


def list_recipes(session: Session) -> List[Dict[str, Any]]:
    """Every recipe, with its children, in five queries rather than 4N + 1.

    It used to call `_equipment`, `_tools`, `_steps` and `audits` per row, which
    on the production box is 60 recipes and **241 queries** for the one request
    the app makes on every open. Nothing was slow enough to notice on a LAN
    against SQLite in-process, which is exactly why it survived — the cost is
    paid over the tunnel, on a phone, on the screen you open most.

    The ordering is the load-bearing part and is preserved exactly: tools by
    `sort`, steps by `t_minus` descending (the timeline reads backwards from
    serving), audits by `audited_at` then `rowid` descending, because
    `audited_at` has one-second resolution and "Audit" can be clicked twice in
    the same second. Sorting in SQL across the whole table gives the same order
    within each recipe as sorting per recipe did — the recipe_id grouping below
    preserves the order rows arrive in.
    """
    rows = list(session.scalars(select(Recipe).order_by(Recipe.created_at.desc())))
    if not rows:
        return []

    equipment = _group_by_recipe(session.execute(select(recipe_equipment)).all())
    tools = _group_by_recipe(
        session.execute(select(recipe_tools).order_by(recipe_tools.c.sort)).all()
    )
    steps = _group_by_recipe(
        session.execute(
            select(recipe_steps).order_by(recipe_steps.c.t_minus.desc())
        ).all()
    )
    audit_rows = _group_by_recipe(
        session.scalars(
            select(RecipeAudit).order_by(
                RecipeAudit.audited_at.desc(), literal_column("rowid").desc()
            )
        ).all()
    )

    return [
        row_to_recipe(
            row,
            equipment.get(row.id, []),
            tools.get(row.id, []),
            steps.get(row.id, []),
            audit_rows.get(row.id, []),
        )
        for row in rows
    ]


CHILDREN = {"equipment": recipe_equipment, "tools": recipe_tools, "steps": recipe_steps}


def write_children(session: Session, recipe_id: str, r: Dict[str, Any],
                   only: Optional[Iterable[str]] = None) -> None:
    """Children are rewritten wholesale, never diffed.

    That is what the Express version did, and it is the right call for lists
    this small: a diff would have to decide identity for rows that have no id.
    `only` names the lists to rewrite (a PATCH that changed the tools leaves
    the equipment and the timeline alone); all three by default.
    """
    names = list(CHILDREN) if only is None else [n for n in CHILDREN if n in set(only)]
    for name in names:
        table = CHILDREN[name]
        session.execute(delete(table).where(table.c.recipe_id == recipe_id))

    equipment = [{"recipe_id": recipe_id, "item": i} for i in (r.get("equipment") or [])]
    if equipment and "equipment" in names:
        session.execute(insert(recipe_equipment), equipment)

    tools = [
        {"recipe_id": recipe_id, "item": item, "sort": index}
        for index, item in enumerate(r.get("tools") or [])
    ]
    if tools and "tools" in names:
        session.execute(insert(recipe_tools), tools)

    steps = [
        {
            "recipe_id": recipe_id,
            "t_minus": s.get("t"),
            "label": s.get("l"),
            "kind": s.get("h") or "",
        }
        for s in (r.get("steps") or [])
    ]
    if steps and "steps" in names:
        session.execute(insert(recipe_steps), steps)


def delete_recipe(session: Session, recipe_id: str) -> None:
    """Children go explicitly rather than relying on the cascade.

    `PRAGMA foreign_keys` is per connection, and a future pooled or replaced
    connection that misses it would leave orphans behind silently. Deleting
    them here costs nothing and does not depend on a pragma being set.
    """
    for table in (recipe_equipment, recipe_tools, recipe_steps):
        session.execute(delete(table).where(table.c.recipe_id == recipe_id))
    session.execute(delete(CookLogEntry).where(CookLogEntry.recipe_id == recipe_id))
    session.execute(delete(RecipeAudit).where(RecipeAudit.recipe_id == recipe_id))
    session.execute(delete(RecipeMark).where(RecipeMark.recipe_id == recipe_id))
    session.execute(delete(Recipe).where(Recipe.id == recipe_id))


# ── Each person's own marks ──────────────────────────────────────────────────
#
# The owner's rating and favorite are the recipe's own columns, the ones Notion
# shows. The partner's are hers, kept in `recipe_marks` and never sent to
# Notion. A recipe as a person sees it carries that person's in `rating`/`fav`
# and the other's in `otherRating`/`otherFav`, so the sheet can say "Jordan: ★4".

PEOPLE = ("me", "partner")


def _marks(session: Session, person: str, ids: Optional[Iterable[str]] = None) -> Dict[str, RecipeMark]:
    query = select(RecipeMark).where(RecipeMark.person == person)
    if ids is not None:
        query = query.where(RecipeMark.recipe_id.in_(list(ids)))
    return {m.recipe_id: m for m in session.scalars(query)}


def set_mark(session: Session, recipe_id: str, person: str, rating: Any = None, fav: Any = None) -> None:
    """The partner's own rating and/or favorite (the owner's are the row's)."""
    mark = session.get(RecipeMark, (recipe_id, person))
    if mark is None:
        mark = RecipeMark(recipe_id=recipe_id, person=person, rating=0, favorite=0)
        session.add(mark)
    if rating is not None:
        mark.rating = int(rating or 0)
    if fav is not None:
        mark.favorite = 1 if fav else 0
    session.flush()


def _added_by_partner(session: Session) -> set:
    """The recipes the partner added (core/attribution.py). Read here only to
    say whether she may delete one: nothing she is sent names who added what."""
    exists = session.execute(text(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'entry_attribution'")).first()
    if not exists:
        return set()
    rows = session.execute(text(
        "SELECT entry_id FROM entry_attribution WHERE kind = 'recipe' AND added_person = 'partner'"))
    return {r[0] for r in rows}


def added_by(session: Session, recipe_id: str) -> str:
    return "partner" if recipe_id in _added_by_partner(session) else "me"


def for_viewer(session: Session, recipes: Any, person: str) -> Any:
    """A recipe (or a list) as `person` sees it: their own rating and favorite,
    the other person's beside them, and whether they may delete it (the owner
    any; the partner the ones she added)."""
    single = isinstance(recipes, dict)
    items = [recipes] if single else list(recipes or [])
    if not items:
        return recipes
    ids = [r["id"] for r in items]
    hers = _marks(session, "partner", ids)
    mine_added = _added_by_partner(session) if person == "partner" else set()
    for r in items:
        his = {"rating": r.get("rating") or 0, "fav": bool(r.get("fav"))}
        mark = hers.get(r["id"])
        her = {"rating": (mark.rating or 0) if mark else 0, "fav": bool(mark.favorite) if mark else False}
        own, other = (her, his) if person == "partner" else (his, her)
        r["rating"], r["fav"] = own["rating"], own["fav"]
        r["otherRating"], r["otherFav"] = other["rating"], other["fav"]
        r["canDelete"] = person != "partner" or r["id"] in mine_added
    return items[0] if single else items


# ── The trash ────────────────────────────────────────────────────────────────
#
# A delete moves the recipe here, whole, for TRASH_DAYS; Undo and Restore put it
# back exactly. Out of `recipes` meanwhile, so nothing that reads the box (the
# week, search, the brief, Notion's sync) has to know about deleted ones. The
# sync sends its Notion page to Notion's trash (30 days there too) and records
# the page here, so a restore takes that same page back out.

TRASH_DAYS = 30


def _row_dict(obj) -> Dict[str, Any]:
    return {c.name: getattr(obj, c.key) for c in obj.__table__.columns}


def trash_recipe(session: Session, recipe_id: str, person: str) -> Optional[RecipeTrash]:
    row = get_recipe_row(session, recipe_id)
    if row is None:
        return None
    children = {
        name: [dict(r._mapping) for r in session.execute(select(table).where(table.c.recipe_id == recipe_id))]
        for name, table in CHILDREN.items()
    }
    payload = {
        "recipe": _row_dict(row),
        "children": children,
        "cook_log": [_row_dict(e) for e in session.scalars(
            select(CookLogEntry).where(CookLogEntry.recipe_id == recipe_id))],
        "audits": [_row_dict(a) for a in session.scalars(
            select(RecipeAudit).where(RecipeAudit.recipe_id == recipe_id)
            .order_by(literal_column("rowid")))],
        "marks": [_row_dict(m) for m in session.scalars(
            select(RecipeMark).where(RecipeMark.recipe_id == recipe_id))],
        "planned": list(session.scalars(select(PlannedMeal.id).where(PlannedMeal.recipe_id == recipe_id))),
    }
    old = session.get(RecipeTrash, recipe_id)
    page = ""
    if old is not None:
        # Restored and deleted again before the sync took its page back out of
        # Notion's trash: the page is still there, still this recipe's.
        page = old.notion_page or ""
        session.delete(old)
        session.flush()
    entry = RecipeTrash(id=recipe_id, title=row.title or "", deleted_by=person,
                        added_by=added_by(session, recipe_id), payload=json.dumps(payload),
                        notion_page=page)
    session.add(entry)
    delete_recipe(session, recipe_id)
    session.flush()
    return entry


def restore_recipe(session: Session, recipe_id: str) -> bool:
    """Put a trashed recipe back as it was. False when there is nothing to
    restore (never trashed, already restored, or purged)."""
    entry = session.get(RecipeTrash, recipe_id)
    if entry is None or entry.restored_at is not None or get_recipe_row(session, recipe_id) is not None:
        return False
    payload = json.loads(entry.payload)
    session.add(Recipe(**payload["recipe"]))
    session.flush()
    for name, rows in (payload.get("children") or {}).items():
        if rows and name in CHILDREN:
            session.execute(insert(CHILDREN[name]), rows)
    for e in payload.get("cook_log") or []:
        session.add(CookLogEntry(**e))
    for a in payload.get("audits") or []:
        session.add(RecipeAudit(**a))
    for m in payload.get("marks") or []:
        session.add(RecipeMark(**m))
    planned = payload.get("planned") or []
    if planned:
        # The meals that pointed at it lost the link (ON DELETE SET NULL); one
        # nobody has re-pointed since gets it back.
        session.execute(update(PlannedMeal)
                        .where(PlannedMeal.id.in_(planned), PlannedMeal.recipe_id.is_(None))
                        .values(recipe_id=recipe_id))
    if entry.notion_page:
        # The sync takes its page back out of Notion's trash, then forgets this.
        entry.restored_at = session.execute(text("SELECT datetime('now')")).scalar_one()
    else:
        session.delete(entry)
    session.flush()
    return True


def _cutoff(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")


def purge_trash(session: Session, days: int = TRASH_DAYS) -> int:
    """Forget what has been in the trash longer than `days`."""
    gone = session.execute(delete(RecipeTrash).where(
        RecipeTrash.restored_at.is_(None), RecipeTrash.deleted_at < _cutoff(days)))
    return gone.rowcount or 0  # ty: ignore[missing-attribute] — a DELETE's result has it


def list_trash(session: Session, person: str) -> List[Dict[str, Any]]:
    """What can still be restored, newest first: everything for the owner, the
    recipes she added for the partner."""
    purge_trash(session)
    query = select(RecipeTrash).where(RecipeTrash.restored_at.is_(None))
    if person == "partner":
        query = query.where(RecipeTrash.added_by == "partner")
    out = []
    for t in session.scalars(query.order_by(RecipeTrash.deleted_at.desc())):
        out.append({"id": t.id, "title": t.title, "deletedAt": t.deleted_at,
                    "deletedBy": t.deleted_by, "addedBy": t.added_by if person == "me" else "partner"})
    return out


def trashed_page(session: Session, recipe_id: str) -> Optional[RecipeTrash]:
    return session.get(RecipeTrash, recipe_id)


def record_audit(
    session: Session, recipe_id: str, provider: str, ok: bool, note: str
) -> RecipeAudit:
    audit = RecipeAudit(
        id=new_id(), recipe_id=recipe_id, provider=provider, ok=1 if ok else 0, note=note or ""
    )
    session.add(audit)
    return audit


# ── Pantry ───────────────────────────────────────────────────────────────────


def read_pantry(session: Session) -> Dict[str, List[str]]:
    """Ordered by rowid — insertion order, which is the order the cook typed."""
    out: Dict[str, List[str]] = {}
    for kind in PANTRY_KINDS:
        rows = session.scalars(
            select(PantryItem)
            .where(PantryItem.kind == kind)
            # Insertion order — the order the cook typed them. rowid is
            # SQLite's implicit column, so it is referenced literally.
            .order_by(literal_column("rowid"))
        )
        out[kind] = [row.item for row in rows]
    return out


def pantry_version(pantry: Dict[str, List[str]]) -> str:
    """A short fingerprint of the pantry as it is, for `If-Match`."""
    return hashlib.sha256(json.dumps(pantry, sort_keys=True).encode()).hexdigest()[:16]


def _item_key(item: Any) -> str:
    return " ".join(str(item or "").split()).casefold()


def change_pantry(session: Session, add: Dict[str, Any], remove: Dict[str, Any]) -> Dict[str, List[str]]:
    """Item by item: take off what `remove` names, then put on what `add` names
    that is not there already (by name, ignoring case and spacing, as Notion's
    keys do). Two phones each sending only what they changed both land: one
    adding spinach while the other takes the kale off keeps both edits."""
    for kind in PANTRY_KINDS:
        gone = {_item_key(i) for i in (remove or {}).get(kind) or [] if _item_key(i)}
        if gone:
            for row in list(session.scalars(select(PantryItem).where(PantryItem.kind == kind))):
                if _item_key(row.item) in gone:
                    session.delete(row)
            session.flush()
        have = {_item_key(row.item) for row in session.scalars(select(PantryItem).where(PantryItem.kind == kind))}
        for item in (add or {}).get(kind) or []:
            name = " ".join(str(item or "").split())
            if name and _item_key(name) not in have:
                session.add(PantryItem(id=new_id(), kind=kind, item=name))
                have.add(_item_key(name))
        session.flush()
    return read_pantry(session)


def replace_pantry(session: Session, body: Dict[str, Any]) -> Dict[str, List[str]]:
    """Replace only the kinds actually supplied.

    A body naming just `veg` must not wipe `protein` — the client sends one
    group at a time.
    """
    for kind in PANTRY_KINDS:
        items = body.get(kind)
        if not isinstance(items, list):
            continue
        session.execute(delete(PantryItem).where(PantryItem.kind == kind))
        for item in items:
            session.add(PantryItem(id=new_id(), kind=kind, item=item))
    session.flush()
    return read_pantry(session)


# ── Cook log ─────────────────────────────────────────────────────────────────


def list_cook_log(session: Session, recipe_id: str) -> List[CookLogEntry]:
    return list(
        session.scalars(
            select(CookLogEntry)
            .where(CookLogEntry.recipe_id == recipe_id)
            .order_by(CookLogEntry.cooked_on.desc())
        )
    )


def get_log_entry(session: Session, recipe_id: str, log_id: str) -> Optional[CookLogEntry]:
    """Scoped to the recipe, so an id from another recipe's log is a 404 rather
    than a cross-recipe edit."""
    return session.scalars(
        select(CookLogEntry).where(
            CookLogEntry.id == log_id, CookLogEntry.recipe_id == recipe_id
        )
    ).first()
