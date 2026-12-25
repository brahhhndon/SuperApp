"""The Recipe Box and Notion, both ways: Recipes, This Week, Pantry.

Until 2026-10-25 Notion held a one-way nightly snapshot of the recipes, and
edits made there were overwritten. The owner's own assistant works in Notion, so
now a recipe, the week's plan and the pantry can be changed in either place.
Under *Recipe Box* on the SuperApp page (`core/notion_hub.py` finds them):

  * **Recipes** — a row per recipe. A person's fields (title, category,
    status, cuisine, protein, the three times and why the passive one, servings,
    difficulty, rating, favorite, source, notes, swaps, time saver,
    ingredients, instructions) go both ways. The app's fields (equipment, last
    cooked, times cooked, the latest audit, the validator's result in *Check*,
    *Updated*) are written by the app and never read back. The page body is a
    generated view of the recipe for reading, rewritten when the recipe is;
    **ingredients and instructions are properties**, because `validate_recipe`
    and the coverage bar read them a line at a time and a page body cannot be
    read back that reliably.
  * **This Week** — a row per planned meal: date, the recipe (a relation to
    Recipes) or a name for "something with the chicken", note, servings. Meals
    from a week ago on are synced; older ones are left alone on both sides.
  * **Pantry** — a row per item: Item and Kind (Veg, Protein, Pantry).

How each field is decided is `core/two_way.py`: against the last agreement, so
an edit on one side goes to the other and an edit on both keeps Notion's and
says so in Needs-you (`core/sync_notes.py`). Rows added in Notion (no App id)
are created here and the id written back.

A row the app lost is not a row it deleted. A recipe leaves Notion only when
the app's own trash holds it; most of the week or the pantry going missing on
one side at once is put back from the other, and said (`two_way.wholesale`),
unless new rows came in Notion in the same pass: that is a new plan.
A page in Notion's archive is put away, not deleted: neither side is changed.

Two things Notion cannot do to the box:

  * **Delete a recipe.** A recipe gone from Notion stays in the app, and
    Needs-you says so: its cook log and audits are the app's, and nobody
    restores them from Notion's trash. Delete it in the app (it goes to the
    app's trash for 30 days, and its page to Notion's), or restore the page in
    Notion. A recipe restored in the app takes its page back out of Notion's
    trash (`_restore_page`). A planned meal or a pantry item deleted in Notion is deleted
    here — they are a line each.
  * **Make a recipe "valid".** A recipe changed in Notion that fails the
    validator (165°F for poultry, a vessel per step, …) is kept as written,
    shown in *Check*, and raised in Needs-you. The app never fixes it.

A pass runs every five minutes and a few seconds after an edit in the app
(`after_change`). Each kind is one query plus a write per changed row, so an
unchanged box costs three requests.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
from datetime import date as date_type
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from core import attribution, notion_hub, sync_notes, two_way
from core.image_url import safe_image_url_syntax
from core.notion import (NotionError, b_bullet, b_callout, b_heading, b_numbered, flatten, p_checkbox,
                         p_date, p_number, p_relation, p_select, p_text, p_title, p_url)

from kitchen import cookday, deps, repo
from kitchen.db import CookLogEntry, PantryItem, PlannedMeal, Recipe
from kitchen.shape import FIELD_COLUMNS, recipe_to_row
from kitchen.validate import validate_recipe

log = logging.getLogger("kitchen.notion")

SECTION = "kitchen"
RECIPES, WEEK, PANTRY = "Recipes", "This Week", "Pantry"
KEY = notion_hub.KEY
EVERY_MINUTES = 5
AFTER_EDIT_SECONDS = 3
WEEK_BACK_DAYS = 7
DIFFICULTIES = ("Easy", "Medium", "Hard")
KINDS = {"veg": "Veg", "protein": "Protein", "pantry": "Pantry"}
_KIND_OF = {v.casefold(): k for k, v in KINDS.items()}
_HEADER = re.compile(r"^[A-Za-z][A-Za-z &'/-]{0,40}:\s*$")
_NUMBERED = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+")

# A person's recipe fields: the client's name → (Notion property, type).
RECIPE_FIELDS: Dict[str, Tuple[str, str]] = {
    "title": ("Title", "title"),
    "cat": ("Category", "select"),
    "status": ("Status", "select"),
    "cuisine": ("Cuisine", "text"),
    "protein": ("Protein", "text"),
    "prepTime": ("Prep (min)", "number"),
    "cookTime": ("Cook (min)", "number"),
    "passiveTime": ("Passive (min)", "number"),
    "passiveWhy": ("Passive why", "text"),
    "servings": ("Servings", "number"),
    "difficulty": ("Difficulty", "select"),
    "rating": ("Rating", "number"),
    "fav": ("Favorite", "checkbox"),
    "url": ("Source", "url"),
    "imageUrl": ("Photo", "url"),
    "notes": ("Notes", "text"),
    "swaps": ("Swaps", "text"),
    "timeSaver": ("Time saver", "text"),
    "ingredients": ("Ingredients", "text"),
    "instructions": ("Instructions", "text"),
}
# NOT NULL in `recipes`: an empty value from Notion is not taken.
REQUIRED = ("title", "cat", "status")
# Properties written only when the Notion database already defines them.
OPTIONAL_PROPS = frozenset({"Photo"})
# Defaults for a recipe added in Notion without them.
NEW_RECIPE = {"cat": "Dinner", "status": "Idea"}

WEEK_FIELDS = ("date", "recipeId", "title", "note", "servings")

# Edits from a request run on a thread so a save does not wait on Notion;
# tests set this to True and call `sync_kind` themselves.
inline = False


def enabled() -> bool:
    raw = (os.environ.get("KITCHEN_NOTION_SNAPSHOT_ENABLED") or "").strip().lower()
    return raw in ("1", "true", "yes", "on") if raw else True


def _put(kind: str, value: Any) -> Dict[str, Any]:
    return {"title": p_title, "text": p_text, "select": p_select, "number": p_number,
            "checkbox": p_checkbox, "url": p_url}[kind](value)


def _int(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


# ── Recipes: the two shapes ──────────────────────────────────────────────────

def _difficulty(value: Optional[str]) -> Optional[str]:
    name = (value or "").strip().capitalize()
    return name if name in DIFFICULTIES else None


def comparable(recipe: Dict[str, Any]) -> Dict[str, Any]:
    """A recipe's person fields as Notion shows them. Zero rating and zero
    passive time are "none" (`shape.recipe_to_row` treats them so), and
    "n/a" is what the form stores for no protein."""
    out = {f: recipe.get(f) for f in RECIPE_FIELDS}
    out["difficulty"] = _difficulty(out["difficulty"])
    out["fav"] = bool(out["fav"])
    for f in ("rating", "passiveTime"):
        out[f] = out[f] or None
    if (out["protein"] or "").strip().casefold() == "n/a":
        out["protein"] = None
    return {f: two_way.norm(v) for f, v in out.items()}


def _cover_url(page: Optional[Dict[str, Any]]) -> Optional[str]:
    """Read a Notion page's external cover URL using shape-only validation (no DNS during sync)."""
    cover = (page or {}).get("cover")
    if not isinstance(cover, dict):
        return None
    raw = (cover.get("external") or {}).get("url")
    if isinstance(raw, str):
        safe = safe_image_url_syntax(raw)
        if safe:
            return safe
    return None


def from_notion(props: Dict[str, Any]) -> Dict[str, Any]:
    """A Notion row's person fields, in the same shape as `comparable`. Only
    properties the database has: a missing one is not an empty one."""
    out = {}
    for f, (name, kind) in RECIPE_FIELDS.items():
        if name not in props:
            continue
        value = props[name]
        if kind == "number":
            value = _int(value)
        elif kind == "checkbox":
            value = bool(value)
        elif f == "imageUrl":
            if not isinstance(value, str) or not value.strip():
                value = None
            else:
                checked = safe_image_url_syntax(value)
                if not checked:
                    continue
                value = checked
        out[f] = value
    if "difficulty" in out:
        out["difficulty"] = _difficulty(out["difficulty"])
    for f in ("rating", "passiveTime"):
        if f in out:
            out[f] = out[f] or None
    return {f: two_way.norm(v) for f, v in out.items()}


def to_app(recipe: Dict[str, Any], changes: Dict[str, Any]) -> Dict[str, Any]:
    """The recipe with Notion's values in, back in the app's own forms."""
    out = dict(recipe)
    for f, value in changes.items():
        if f in ("rating", "passiveTime"):
            value = value or 0
        elif f == "protein" and not value:
            value = "n/a"
        elif f == "fav":
            value = bool(value)
        elif value is None and RECIPE_FIELDS[f][1] in ("text", "url", "select", "title"):
            value = ""
        out[f] = value
    return out


def _stamp(value: Any) -> Optional[str]:
    return notion_hub.iso_utc(str(value)) if value else None


def _minute(value: Optional[str]) -> Optional[str]:
    """A time as Notion keeps it. A date property holds minutes: the app's
    19:56:01 comes back as 19:56:00.000, so comparing seconds found every
    recipe changed on every pass — the old snapshot rewrote all 63 pages each
    night for that reason."""
    return value[:16] if value else None


def check_text(issues: List[Dict[str, str]]) -> str:
    return "\n".join(i["msg"] for i in issues)


def owned_props(recipe: Dict[str, Any], updated_at: Any, cooked: Tuple[Optional[str], int]) -> Dict[str, Any]:
    """The app's own properties: written, never read back."""
    last, times = cooked
    audit = (recipe.get("audits") or [None])[0]
    audited = None
    if audit and audit.get("auditedAt"):
        audited = datetime.fromtimestamp(audit["auditedAt"] / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "Equipment": p_text(", ".join(recipe.get("equipment") or [])),
        "Last cooked": p_date(last[:10] if last else None),
        "Times cooked": p_number(times),
        "Check": p_text(check_text(validate_recipe(recipe))),
        "Audited": p_date(audited),
        "Audit OK": p_checkbox(bool(audit and audit.get("ok"))),
        "Audit notes": p_text("{}: {}".format(audit["provider"], audit.get("note") or "") if audit else ""),
        "Updated": p_date(_stamp(updated_at)),
        KEY: p_text(recipe["id"]),
    }


def _shown(prop: Dict[str, Any]) -> Any:
    """What a property we would write reads back as, for comparing."""
    (kind, value), = prop.items()
    if kind in ("title", "rich_text"):
        return two_way.norm("".join(p["text"]["content"] for p in value))
    if kind == "date":
        return _minute(value["start"]) if value else None
    return two_way.norm(value)


def _read(name: str, value: Any) -> Any:
    if name in ("Updated", "Audited"):
        return _minute(notion_hub.iso_utc(value))
    if name == "Last cooked":
        return notion_hub.date_start(value) or None
    return two_way.norm(value)


def owned_changes(want: Dict[str, Any], props: Dict[str, Any]) -> Dict[str, Any]:
    return {name: prop for name, prop in want.items()
            if name in props and _read(name, props.get(name)) != _shown(prop)}


def person_props(fields: Dict[str, Any], present: Optional[set] = None) -> Dict[str, Any]:
    out = {}
    for f, value in fields.items():
        name, kind = RECIPE_FIELDS[f]
        if name in OPTIONAL_PROPS:
            if present is not None and name in present:
                out[name] = _put(kind, value)
        elif present is None or name in present:
            out[name] = _put(kind, value)
    return out


def body_of(recipe: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The page: notes first, then ingredients, steps, the timeline, tools."""
    blocks: List[Dict[str, Any]] = []
    for text_, emoji in ((recipe.get("notes"), "📝"), (recipe.get("swaps"), "🔁"), (recipe.get("timeSaver"), "⏱")):
        if (text_ or "").strip():
            blocks.append(b_callout(text_.strip(), emoji))
    lines = [ln.strip() for ln in (recipe.get("ingredients") or "").splitlines() if ln.strip()]
    if lines:
        blocks.append(b_heading("Ingredients"))
        for line in lines:
            blocks.append(b_heading(line.rstrip(":"), 3) if _HEADER.match(line) else b_bullet(line))
    steps = [ln.strip() for ln in (recipe.get("instructions") or "").splitlines() if ln.strip()]
    if steps:
        blocks.append(b_heading("Steps"))
        for line in steps:
            blocks.append(b_numbered(_NUMBERED.sub("", line, count=1)))
    timeline = recipe.get("steps") or []
    if timeline:
        blocks.append(b_heading("Timeline"))
        for step in timeline:
            kind = " ({})".format(step["h"]) if step.get("h") else ""
            blocks.append(b_bullet("T−{} min · {}{}".format(step.get("t", 0), step.get("l", ""), kind)))
    tools = recipe.get("tools") or []
    if tools:
        blocks.append(b_heading("Tools"))
        blocks.extend(b_bullet(t) for t in tools)
    return blocks


def body_hash(recipe: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(body_of(recipe), sort_keys=True).encode()).hexdigest()[:16]


def _cook_log(session: Session) -> Dict[str, Tuple[Optional[str], int]]:
    """Each recipe's last cooked day and times cooked. The day is the local
    one (kitchen/cookday.py): older stamps are UTC, so SQL's MAX over the text
    would put an evening's dinner on the next day."""
    out: Dict[str, Tuple[Optional[str], int]] = {}
    for recipe_id, raw in session.execute(select(CookLogEntry.recipe_id, CookLogEntry.cooked_on)).all():
        last, times = out.get(recipe_id, (None, 0))
        on = cookday.day(raw)
        out[recipe_id] = (max(filter(None, (last, on)), default=None), times + 1)
    return out


def _now(session: Session) -> str:
    return session.execute(text("SELECT datetime('now')")).scalar_one()


def _save_recipe(session: Session, recipe: Dict[str, Any], new: bool = False,
                 fields: Optional[List[str]] = None) -> bool:
    """False when the recipe was deleted in the app since the pass read it. A new recipe whole; an existing one's `fields` only (the ones Notion changed), onto the row as it
    is now. Writing the pass's whole snapshot put back every column an app edit had changed since the
    pass read it, and base then recorded the old value as agreed, so the edit was gone without a note
    (review 2026-11-20, #2). The PATCH route sets only the fields it names in the same way."""
    row = recipe_to_row(recipe["id"], recipe)
    if new:
        session.add(Recipe(**row))
    else:
        existing = session.get(Recipe, recipe["id"], populate_existing=True)
        if existing is None:
            return False
        for field in fields if fields is not None else list(FIELD_COLUMNS):
            column = FIELD_COLUMNS[field]
            setattr(existing, column, row[column])
        existing.updated_at = _now(session)
    session.flush()
    return True


def _here(session: Session, rid: str) -> bool:
    """Whether the app has this recipe now, whatever it had when the pass read the box."""
    return session.get(Recipe, rid, populate_existing=True) is not None


def _changed_since(session: Session, rid: str, ours: Dict[str, Any], fields: Iterable[str]) -> List[str]:
    """The `fields` whose value in the app now is not the pass's snapshot (`ours`): an app edit committed
    while the pass ran. Read from the database, not the session's copy, which is the snapshot."""
    row = session.get(Recipe, rid, populate_existing=True)
    now = comparable(repo.load_full(session, rid)) if row is not None else None
    if now is None:
        return []
    return [f for f in fields if not two_way.same(now.get(f), ours.get(f))]


def _settle(session: Session) -> None:
    """Commit what this pass has written so far, before its next Notion call. A write transaction left
    open across Notion's calls (about three a second, several per changed recipe) held SQLite's lock for
    longer than a request's 5 s busy wait, and a tap on the List or a heart meanwhile failed with
    "database is locked" (review 2026-11-20, #3). A pass that fails part way keeps the rows it finished;
    the next pass finds them agreeing with Notion. Imports write Notion first and the row after, so a
    failure between the two can't leave a recipe whose page has no App id (it would be imported twice)."""
    session.commit()


def _validated(recipe: Dict[str, Any], from_notion_: bool, raised: set) -> None:
    """A recipe Notion changed that fails the validator is raised in
    Needs-you; one that passes again, however it got there, is cleared.
    `raised` is the notes already open, so a clean box costs no writes."""
    key = "kitchen:check:{}".format(recipe["id"])
    errors = [i["msg"] for i in validate_recipe(recipe) if i["sev"] == "error"]
    if errors and from_notion_:
        sync_notes.note(key, "kitchen", "{}, as changed in Notion, fails a check".format(recipe.get("title") or "A recipe"),
                        " ".join(errors), "/kitchen?open={}".format(recipe["id"]))
    elif not errors and key in raised:
        sync_notes.clear(key)


def _conflicts(kind: str, label: str, key: str, conflicts: List[Tuple[str, Any, Any]], href: str) -> None:
    for field, ours, theirs in conflicts:
        sync_notes.note(
            "kitchen:{}:{}:{}".format(kind, key, field), "kitchen",
            "{}: {} changed in the app and in Notion".format(label, field),
            "Kept Notion's ({}). The app had: {}.".format(_brief(theirs), _brief(ours)), href, level="today")


def _brief(value: Any) -> str:
    if value in (None, "", []):
        return "empty"
    value = str(value)
    return value if len(value) <= 160 else value[:157] + "…"


def _replaced(kind: str, label: str, key: str, fields: List[str], notion: Dict[str, Any], href: str) -> None:
    """The app's values went over Notion's with nothing agreed between them (a lost or rebuilt base)."""
    if fields:
        sync_notes.note(
            "kitchen:{}:{}:replaced".format(kind, key), "kitchen",
            "{}: the app's version replaced Notion's".format(label),
            "There was no record of the last sync, so the app's was kept. Notion had: {}.".format(
                "; ".join("{}: {}".format(f, _brief(notion.get(f))) for f in fields)), href, level="today")


def _put_back(kind: str, what: str, count: int, where: str, href: str) -> None:
    """Rows too many to have been deleted by hand, put back from the other side (two_way.wholesale)."""
    sync_notes.note(
        "kitchen:putback:{}:{}".format(kind, "app" if where == "the app" else "notion"), "kitchen",
        "{} {} went missing from {} at once and were put back".format(count, what, where),
        "That looks like a restored or emptied database, not a deletion. If you did mean to delete them, "
        "delete them again a few at a time.", href, level="today")


def sync_recipes(session: Session, client, source: str) -> Dict[str, Any]:
    counts = {"pulled": 0, "pushed": 0, "imported": 0, "exported": 0, "removed": 0, "unchanged": 0}
    session.expire_on_commit = False            # the pass commits per row (_settle); its reads stand
    base = two_way.Base(SECTION, "recipes")
    base.agreed_with(source)
    recipes = {r["id"]: r for r in repo.list_recipes(session)}
    stamps = dict(session.execute(select(Recipe.id, Recipe.updated_at)).all())
    cooked = _cook_log(session)
    pages = list(client.query(source, archived=True))
    flats = [flatten(p) for p in pages]
    notion_hub.require_key(flats, RECIPES)
    if flats:
        present = set(flats[0]["props"])
    elif hasattr(client, "data_source"):
        try:
            ds = client.data_source(source) or {}
            ds_props = ds.get("properties")
            present = set(ds_props) if isinstance(ds_props, dict) else None
        except NotionError:
            present = None
    else:
        present = None
    raised = {n["key"] for n in sync_notes.open_notes()}
    seen: Dict[str, str] = {}
    back: List[str] = []                        # titles the app had lost and Notion still had
    # Who made each page and who last edited it, as Notion says (read only).
    bot = attribution.bot_id(client)

    for page, flat in zip(pages, flats):
        props = flat["props"]
        app_id = (props.get(KEY) or "").strip() if isinstance(props.get(KEY), str) else ""
        recipe = recipes.get(app_id) if app_id else None
        notion = from_notion(props)
        if flat["archived"]:
            if recipe is not None and app_id not in seen:
                seen[app_id] = flat["id"]
                counts["unchanged"] += 1
            continue
        if recipe is None and app_id and app_id not in seen and _here(session, app_id):
            seen[app_id] = flat["id"]           # added, or its delete undone, since the pass read the box
            continue
        agreed_before = recipe is None and bool(app_id) and base.get(app_id) is not None
        trashed = repo.trashed_page(session, app_id) if agreed_before else None
        if trashed is not None:
            # Deleted in the app since the last pass: out of Notion too, to its
            # trash (kept 30 days, as long as the app's own trash keeps the
            # recipe). The page is remembered, so a restore takes it back out.
            # Only what the app's trash holds: a recipe missing without being
            # there was lost, not deleted (a restored or empty database), and
            # Notion's page is the only copy left. That one is taken back below.
            client.update_page(flat["id"], in_trash=True)
            if _here(session, app_id):
                # Undo, while Notion was being told: the page comes straight back out.
                client.update_page(flat["id"], in_trash=False)
                seen[app_id] = flat["id"]
                continue
            trashed.notion_page = flat["id"]
            base.drop(app_id)
            for prefix in ("gone", "check"):
                sync_notes.clear("kitchen:{}:{}".format(prefix, app_id))
            _settle(session)
            counts["removed"] += 1
            continue
        if recipe is None or app_id in seen:
            if not notion.get("title"):
                log.warning("kitchen: a Notion recipe row has no title; left alone (%s)", flat["url"])
                continue
            fresh = {f: None for f in RECIPE_FIELDS}
            fresh.update(NEW_RECIPE)
            # One the app lost comes back under its own id, so its meals and marks still point at it.
            lost = agreed_before and app_id not in seen
            fresh.update({"id": app_id if lost else repo.new_id(), "equipment": [], "tools": [], "steps": [], "audits": []})
            recipe = to_app(fresh, {f: v for f, v in notion.items() if v is not None or f not in REQUIRED})
            for f in REQUIRED:
                recipe[f] = recipe.get(f) or NEW_RECIPE.get(f)
            if not recipe.get("imageUrl"):
                cover = _cover_url(page)
                if cover:
                    recipe["imageUrl"] = cover
            stamps[recipe["id"]] = _now(session)
            want = {**person_props(comparable(recipe), present),
                    **owned_props(recipe, stamps[recipe["id"]], (None, 0))}
            client.update_page(flat["id"], {k: v for k, v in want.items() if present is None or k in present})
            if not lost:
                # One the app lost has no timeline or tools here, and the page still shows them.
                client.replace_children(flat["id"], body_of(recipe))
            _save_recipe(session, recipe, new=True)
            recipes[recipe["id"]] = recipe
            agreed_new = comparable(recipe)
            if present is None or "Photo" not in present:
                agreed_new["imageUrl"] = None
            base.set(recipe["id"], {**agreed_new, "_body": body_hash(recipe)})
            _validated(recipe, True, raised)
            seen[recipe["id"]] = flat["id"]
            attribution.note(session, attribution.observe, "recipe", recipe["id"], page, bot, client=client)
            _settle(session)
            counts["imported"] += 1
            if lost:
                back.append(recipe.get("title") or "A recipe")
            continue

        seen[app_id] = flat["id"]
        attribution.note(session, attribution.observe, "recipe", app_id, page, bot, client=client)
        before = base.get(app_id)
        ours = comparable(recipe)
        fields = [
            f for f in RECIPE_FIELDS
            if RECIPE_FIELDS[f][0] in props and (f != "imageUrl" or f in notion)
        ]
        pull, push, conflicts = two_way.merge(before, ours, notion, fields)
        row_obj = session.get(Recipe, app_id, populate_existing=True)
        if row_obj is None:
            continue                            # deleted in the app since the pass read it; the next one tells Notion
        # A photo removed in the app keeps the page cover from filling it again, but a photo someone
        # puts in Notion's Photo field afterwards is a new choice and comes back (the owner, Nov 27):
        # merge only pulls it when Notion's value moved away from the agreed one.
        photo_removed = bool(getattr(row_obj, "photo_removed", 0))
        # Treat a page's external cover strictly as a read-only fill for an empty
        # app imageUrl; never overwrite a photo already set or explicitly removed.
        if not photo_removed and "imageUrl" not in pull and not ours.get("imageUrl") and not notion.get("imageUrl"):
            cover = _cover_url(page)
            if cover:
                pull["imageUrl"] = cover
                push.pop("imageUrl", None)
        if present is None or "Photo" not in present:
            push.pop("imageUrl", None)
        for f in REQUIRED:
            if f in pull and not pull[f]:
                del pull[f]
                push[f] = ours[f]
        if pull:
            # A field the app changed after the snapshot, Notion changed too: not pulled now, which would
            # put Notion's value over the app's newer one with base calling it agreed, so nobody is told
            # (second review of 2026-11-20, L3). Base keeps its old value, so the next pass sees both
            # sides changed and settles it as the conflict it is, with its note.
            for f in _changed_since(session, app_id, ours, pull):
                del pull[f]
        if pull:
            # `recipe` stays the pass's snapshot with Notion's changes laid over it: what base records as
            # agreed. A field the app changed since the snapshot is not agreed, so base keeps its old value
            # and the next pass sends the app's to Notion.
            recipe = to_app(recipe, pull)
            if not _save_recipe(session, recipe, fields=list(pull)):
                continue
            if photo_removed and row_obj is not None and (pull.get("imageUrl") or "").strip():
                row_obj.photo_removed = 0
            recipes[app_id] = recipe
            stamps[app_id] = _now(session)
            _conflicts("recipe", recipe.get("title") or "A recipe", app_id, conflicts, "/kitchen?open={}".format(app_id))
            counts["pulled"] += 1
        _validated(recipe, bool(pull), raised)
        _settle(session)
        _replaced("recipe", recipe.get("title") or "A recipe", app_id, two_way.replaced(before, push, notion),
                  notion, "/kitchen?open={}".format(app_id))
        writes = person_props(push, present)
        writes.update(owned_changes(owned_props(recipe, stamps.get(app_id), cooked.get(app_id, (None, 0))), props))
        if writes:
            client.update_page(flat["id"], writes)
            if push:
                counts["pushed"] += 1
        digest = body_hash(recipe)
        if before is None:
            # The snapshot wrote this body; it is current if the snapshot saw
            # this version of the recipe, which its Updated stamp says.
            if _minute(notion_hub.iso_utc(props.get("Updated"))) != _minute(_stamp(stamps.get(app_id))) or pull:
                client.replace_children(flat["id"], body_of(recipe))
        elif before.get("_body") != digest:
            client.replace_children(flat["id"], body_of(recipe))
        if not (pull or writes):
            counts["unchanged"] += 1
        agreed = comparable(recipe)
        if "imageUrl" not in fields:
            agreed["imageUrl"] = before.get("imageUrl") if before else None
        base.set(app_id, {**agreed, "_body": digest})

    if back:
        sync_notes.note("kitchen:putback:recipes:app", "kitchen",
                        "{} recipe{} missing from the app came back from Notion".format(
                            len(back), "" if len(back) == 1 else "s"),
                        "The app had no record of deleting: {}. Cook logs, equipment, timelines and audits do not come "
                        "back from Notion; those are in the nightly backup. A page keeps its timeline and tools "
                        "until the recipe is next edited.".format(_brief(", ".join(back))), "/kitchen", level="today")

    for rid, recipe in recipes.items():
        if rid in seen:
            continue
        if base.get(rid) is not None:
            # Gone from Notion, still here: see the module's docstring.
            sync_notes.note("kitchen:gone:{}".format(rid), "kitchen",
                            "{} was deleted in Notion".format(recipe.get("title") or "A recipe"),
                            "It is still in the Recipe Box, with its cook log. Delete it there, or restore the "
                            "page from Notion's trash.", "/kitchen?open={}".format(rid))
            continue
        if not _here(session, rid):
            continue                            # deleted in the app since the pass read it
        want = {**person_props(comparable(recipe), present),
                **owned_props(recipe, stamps.get(rid), cooked.get(rid, (None, 0)))}
        page = _restore_page(session, client, rid, want, recipe)
        if page is None:
            page = client.create_page(source, want, body_of(recipe))
        seen[rid] = page.get("id") or ""
        attribution.note(session, attribution.observe, "recipe", rid, page, bot, client=client)
        _settle(session)
        agreed = comparable(recipe)
        if "Photo" not in want:
            agreed["imageUrl"] = None
        base.set(rid, {**agreed, "_body": None if page.get("_body_unsent") else body_hash(recipe)})
        counts["exported"] += 1
    for rid in list(base.keys()):
        if rid in recipes or rid in seen:
            if rid in seen and "kitchen:gone:{}".format(rid) in raised:
                sync_notes.clear("kitchen:gone:{}".format(rid))
            continue
        # Deleted on both sides.
        base.drop(rid)
        for prefix in ("gone", "check"):
            sync_notes.clear("kitchen:{}:{}".format(prefix, rid))
    session.commit()
    base.save()
    counts["pages"] = seen
    return counts


def _restore_page(session: Session, client, rid: str, want: Dict[str, Any],
                  recipe: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A recipe restored from the app's trash whose page this sync sent to
    Notion's trash: that same page comes back out, with the recipe's values,
    rather than a second page being made. None when there is no such page, or
    Notion says it no longer has it (emptied from its trash): a new page is made.
    Any other failure is raised and tried again by the next pass: "Notion is
    down" made a second page while the first was still in its trash."""
    trashed = repo.trashed_page(session, rid)
    if trashed is None or trashed.restored_at is None:
        return None
    page_id = trashed.notion_page
    if not page_id:
        session.delete(trashed)
        session.flush()
        return None
    try:
        # Notion first, then the row that remembers the page: no write is open across the calls (_settle).
        client.update_page(page_id, want, in_trash=False)
    except NotionError as exc:
        if exc.status not in (400, 404):
            raise
        log.info("kitchen: the restored recipe's old page is gone from Notion; making a new one: %s", exc)
        session.delete(trashed)
        session.flush()
        return None
    # The page is back, with this recipe's App id. A failure from here is not "gone": a second page
    # made now would carry the same App id, and the next pass would import it as a second recipe
    # (second review of 2026-11-20, L4). The page is kept, and its body is left for the next pass,
    # which finds base's body digest missing and sends it again.
    session.delete(trashed)
    session.flush()
    try:
        client.replace_children(page_id, body_of(recipe))
    except NotionError as exc:
        log.warning("kitchen: the restored recipe's page is back but its body was not written; "
                    "the next pass sends it: %s", exc)
        return {"id": page_id, "_body_unsent": True}
    return {"id": page_id}


# ── This Week ────────────────────────────────────────────────────────────────

def _meal(row: PlannedMeal, titles: Dict[str, str]) -> Dict[str, Any]:
    return {f: two_way.norm(v) for f, v in {
        "date": row.date, "recipeId": row.recipe_id,
        "title": row.title or titles.get(row.recipe_id or "", ""),
        "note": row.note, "servings": row.servings}.items()}


def meal_deleted(meal_id: str) -> None:
    """A meal a person took off the week, not one a lost database lacks."""
    two_way.deleted(SECTION, "week", meal_id)


def sync_week(session: Session, client, source: str, pages: Dict[str, str],
              today: Optional[date_type] = None) -> Dict[str, Any]:
    """`pages` is App id → Notion page of every recipe, from `sync_recipes`."""
    counts = {"pulled": 0, "pushed": 0, "imported": 0, "exported": 0, "removed": 0, "unchanged": 0}
    cutoff = ((today or date_type.today()) - timedelta(days=WEEK_BACK_DAYS)).isoformat()
    session.expire_on_commit = False            # commits per row (_settle); its reads stand
    base = two_way.Base(SECTION, "week")
    base.agreed_with(source)
    recipe_of_page = {p.replace("-", ""): rid for rid, p in pages.items() if p}
    titles = dict(session.execute(select(Recipe.id, Recipe.title)).all())
    gone = two_way.deletions(SECTION, "week")
    rows = {r.id: r for r in session.scalars(select(PlannedMeal).where(PlannedMeal.date >= cutoff))}
    seen = set()
    aged: Dict[str, str] = {}                   # App id → page, for rows Notion has before the window

    def notion_of(props: Dict[str, Any]) -> Dict[str, Any]:
        related = [recipe_of_page.get((p or "").replace("-", "")) for p in (props.get("Recipe") or [])]
        rid = next((r for r in related if r), None)
        return {f: two_way.norm(v) for f, v in {
            "date": notion_hub.date_start(props.get("Date")) or None, "recipeId": rid,
            "title": props.get("Name"), "note": props.get("Note"), "servings": _int(props.get("Servings")),
            "_unknown": bool(related) and rid is None}.items()}

    def props_of(meal: Dict[str, Any], key: str) -> Dict[str, Any]:
        page = pages.get(meal.get("recipeId") or "")
        return {"Name": p_title(meal.get("title") or titles.get(meal.get("recipeId") or "", "")),
                "Date": p_date(meal.get("date")), "Recipe": p_relation([page] if page else []),
                "Note": p_text(meal.get("note")), "Servings": p_number(meal.get("servings")), KEY: p_text(key)}

    def apply(row: PlannedMeal, meal: Dict[str, Any]) -> None:
        row.date = meal["date"]
        row.recipe_id = meal.get("recipeId")
        title = meal.get("title")
        # A name that is just the recipe's own is the recipe, not a second name.
        row.title = None if row.recipe_id and title == titles.get(row.recipe_id) else title
        row.note = meal.get("note")
        row.servings = meal.get("servings")

    bot = attribution.bot_id(client)
    found = list(client.query(source, archived=True))
    flats = [flatten(p) for p in found]
    notion_hub.require_key(flats, WEEK)
    there = {(f["props"].get(KEY) or "").strip() for f in flats}
    agreed = [k for k in base.keys() if ((base.get(k) or {}).get("date") or "") >= cutoff]
    agreed = [k for k in agreed if k in rows or k not in gone]
    put_back = base.being_put_back() - (gone - set(rows))
    lost_here = [k for k in agreed if k not in rows and k in there and k not in put_back]
    lost_there = [k for k in agreed if k in rows and k not in there and k not in put_back]
    # Meals planned in Notion since the last pass: the old ones cleared out for them are not a lost table.
    new = [f for f in flats if not f["archived"] and base.get((f["props"].get(KEY) or "").strip()) is None
           and (f["props"].get("Name") or f["props"].get("Recipe"))
           and (notion_hub.date_start(f["props"].get("Date")) or "") >= cutoff]
    for lost, where in ((lost_here, "the app"), (lost_there, "Notion")):
        if two_way.wholesale(len(lost), len(agreed)) and not (
                where == "Notion" and two_way.replan(len(new), len(lost))):
            put_back.update(lost)
            _put_back("week", "planned meals", len(lost), where, "/kitchen#week")
    base.put_back(put_back)
    for page, flat in zip(found, flats):
        props = flat["props"]
        notion = notion_of(props)
        key = (props.get(KEY) or "").strip() if isinstance(props.get(KEY), str) else ""
        if flat["archived"]:
            if key in rows and key not in seen:
                seen.add(key)
                counts["unchanged"] += 1
            continue
        if notion["date"] and notion["date"] < cutoff:
            if key and key not in seen:
                aged[key] = flat["id"]
            continue
        if key and key in seen:
            # A second page with the same App id: Notion's Duplicate copies it.
            # It is another meal, not the same one moved (review, Nov 15 2026).
            key = ""
        row = rows.get(key) if key else None
        if row is None:
            if key and base.get(key) is not None and key not in put_back:
                # Deleted in the app since the last pass.
                client.update_page(flat["id"], in_trash=True)
                base.drop(key)
                counts["removed"] += 1
                continue
            if not notion["date"] or not (notion["title"] or notion["recipeId"]):
                log.warning("kitchen: a This Week row needs a date and a name or recipe; left alone (%s)", flat["url"])
                continue
            row = PlannedMeal(id=key if key in put_back else repo.new_id(), date=notion["date"])
            apply(row, notion)
            client.update_page(flat["id"], {KEY: p_text(row.id)})     # Notion first (_settle)
            session.add(row)
            session.flush()
            rows[row.id] = row
            base.set(row.id, _meal(row, titles))
            seen.add(row.id)
            attribution.note(session, attribution.observe, "meal", row.id, page, bot, client=client)
            _settle(session)
            counts["imported"] += 1
            continue
        seen.add(key)
        attribution.note(session, attribution.observe, "meal", key, page, bot, client=client)
        _settle(session)
        row = session.get(PlannedMeal, key, populate_existing=True)     # as it is now, edits since the pass began too
        if row is None:
            continue                            # taken off the week meanwhile; the next pass tells Notion
        ours = _meal(row, titles)
        before = base.get(key)
        had = (before or ours).get("recipeId")
        if notion["recipeId"] is None and had and (notion["_unknown"] or had not in pages):
            # Notion can't name a recipe whose page it deleted. The recipe is still in the box
            # (sync_recipes says so in Needs-you), so the meal keeps it.
            notion["recipeId"] = had
        pull, push, conflicts = two_way.merge(before, ours, notion, WEEK_FIELDS)
        if pull.get("date") is None:
            pull.pop("date", None)
        if pull:
            apply(row, {**ours, **pull})
            _conflicts("meal", "The meal on {}".format(row.date), key, conflicts, "/kitchen#week")
            counts["pulled"] += 1
        _settle(session)
        _replaced("meal", "The meal on {}".format(row.date), key, two_way.replaced(before, push, notion), notion,
                  "/kitchen#week")
        if push:
            client.update_page(flat["id"], props_of(_meal(row, titles), key))
            counts["pushed"] += 1
        if not (pull or push):
            counts["unchanged"] += 1
        base.set(key, _meal(row, titles))

    for key, row in list(rows.items()):
        if key in seen:
            continue
        row = session.get(PlannedMeal, key, populate_existing=True)
        if row is None:
            continue
        if key in aged:
            # Moved into the window in the app; Notion still has the old date.
            client.update_page(aged[key], props_of(_meal(row, titles), key))
            base.set(key, _meal(row, titles))
            counts["pushed"] += 1
            continue
        if base.get(key) is not None and key not in put_back:
            session.delete(row)                 # deleted in Notion
            _settle(session)
            base.drop(key)
            counts["removed"] += 1
            continue
        made = client.create_page(source, props_of(_meal(row, titles), key))
        if isinstance(made, dict):
            attribution.note(session, attribution.observe, "meal", key, made, bot, client=client)
            _settle(session)
        base.set(key, _meal(row, titles))
        counts["exported"] += 1
    for key in list(base.keys()):
        if key not in rows and ((base.get(key) or {}).get("date") or "") < cutoff:
            base.drop(key)                      # aged out on both sides
    session.commit()
    base.save()
    two_way.undeleted(SECTION, "week", *gone)
    return counts


# ── Pantry ───────────────────────────────────────────────────────────────────

def _pkey(kind: str, item: str) -> str:
    return "{}:{}".format(kind, " ".join((item or "").split()).casefold())


def pantry_keys(session: Session, kinds=None) -> set:
    """The pantry's items as Notion keys them (`_pkey`), of `kinds` or all."""
    return {_pkey(kind, item) for kind, items in repo.read_pantry(session).items()
            if kinds is None or kind in kinds for item in items}


def attribute_pantry(session: Session, before: set, after: set) -> None:
    """Who added each pantry item (core/attribution.py): an item is its own name,
    so one put on the list is the requester's, and one taken off is forgotten, which
    makes putting it back a new addition by whoever does."""
    two_way.undeleted(SECTION, "pantry", *(after - before))
    two_way.deleted(SECTION, "pantry", *(before - after))
    for key in sorted(after - before):
        attribution.note(session, attribution.added, "pantry", key)
    for key in sorted(before - after):
        attribution.note(session, attribution.forget, "pantry", key)


def attribution_backfill(session: Session) -> None:
    """Once: every pantry item already there is the owner's. The pantry's keys are
    names, which SQL cannot reproduce, so this is not in the migration."""
    keys = sorted(pantry_keys(session))

    def run(conn):
        if attribution.once(conn, "pantry_backfilled"):
            for key in keys:
                conn.execute("INSERT OR IGNORE INTO entry_attribution (kind, entry_id) VALUES ('pantry', ?)", (key,))

    attribution.note(session, run, commit=True)


def sync_pantry(session: Session, client, source: str) -> Dict[str, Any]:
    """A set, not rows: an item is kept when both sides have it or one side
    added it since the last pass, and dropped when either side removed it."""
    base = two_way.Base(SECTION, "pantry")
    base.agreed_with(source)
    agreed = set((base.get("all") or {}).get("items") or [])
    gone = two_way.deletions(SECTION, "pantry")
    app: Dict[str, Tuple[str, str]] = {}
    for kind, items in repo.read_pantry(session).items():
        for item in items:
            app.setdefault(_pkey(kind, item), (kind, item))
    notion: Dict[str, Tuple[str, str]] = {}
    pages: Dict[str, str] = {}
    raw: Dict[str, Any] = {}
    extra: List[str] = []
    archived: Dict[str, Tuple[str, str]] = {}   # put away in Notion, which is not taken off the list
    bot = attribution.bot_id(client)
    found = list(client.query(source, archived=True))
    flats = [flatten(p) for p in found]
    notion_hub.require_key(flats, PANTRY)
    for page, flat in zip(found, flats):
        props = flat["props"]
        kind = _KIND_OF.get((props.get("Kind") or "").strip().casefold())
        item = " ".join((props.get("Item") or "").split())
        if not kind or not item:
            log.warning("kitchen: a Pantry row needs an Item and a Kind; left alone (%s)", flat["url"])
            continue
        k = _pkey(kind, item)
        if flat["archived"]:
            if k in app or k in agreed:
                archived[k] = (kind, item)
            continue
        if k in notion:
            extra.append(flat["id"])            # the same item twice
            continue
        notion[k], pages[k], raw[k] = (kind, item), flat["id"], page
        if props.get(KEY) != k:
            client.update_page(flat["id"], {KEY: p_text(k)})
    for k, what in archived.items():
        notion.setdefault(k, what)
    new = [k for k in notion if k not in agreed and k not in app]
    meant = gone - set(app)
    for lost, where in (([k for k in agreed if k not in app and k in notion and k not in meant], "the app"),
                        ([k for k in agreed if k in app and k not in notion], "Notion")):
        if two_way.wholesale(len(lost), len(agreed - meant)) and not (
                where == "Notion" and two_way.replan(len(new), len(lost))):
            agreed -= set(lost)                 # no longer agreed, so the side that has them keeps them
            base.set("all", {"items": sorted(agreed)})      # now: a pass that fails half way must not forget it
            base.save()
            _put_back("pantry", "pantry items", len(lost), where, "/kitchen#pantry")
    keep = [k for k in list(app) + [k for k in notion if k not in app]
            if (k in app and k in notion) or k not in agreed]
    counts = {"added_here": 0, "removed_here": 0, "added_there": 0, "removed_there": len(extra)}
    want = {k: app.get(k) or notion[k] for k in keep}
    if list(app) != keep:
        # The difference, item by item, not the whole pantry from the read
        # above: an item added in the app while Notion was being asked is kept
        # (review, Nov 15 2026), as the PATCH route keeps two phones' edits.
        add: Dict[str, List[str]] = {kind: [] for kind in KINDS}
        remove: Dict[str, List[str]] = {kind: [] for kind in KINDS}
        for k in keep:
            if k not in app:
                add[want[k][0]].append(want[k][1])
        for k, (kind, item) in app.items():
            if k not in want:
                remove[kind].append(item)
        repo.change_pantry(session, add, remove)
        counts["added_here"] = len([k for k in keep if k not in app])
        counts["removed_here"] = len([k for k in app if k not in want])
    _settle(session)                            # before observe, which may ask Notion who someone is
    # Who put each item there, as Notion says for those it holds; one taken off either side is forgotten.
    for k in want:
        if k in raw:
            attribution.note(session, attribution.observe, "pantry", k, raw[k], bot, client=client)
    for k in (set(app) | set(notion)) - set(want):
        attribution.note(session, attribution.forget, "pantry", k)
    _settle(session)
    for k, (kind, item) in want.items():
        if k not in notion:
            client.create_page(source, {"Item": p_title(item), "Kind": p_select(KINDS[kind]), KEY: p_text(k)})
            counts["added_there"] += 1
    for k, page in pages.items():
        if k not in want:
            client.update_page(page, in_trash=True)
            counts["removed_there"] += 1
    for page in extra:
        client.update_page(page, in_trash=True)
    session.commit()
    base.set("all", {"items": sorted(want)})
    base.save()
    two_way.undeleted(SECTION, "pantry", *gone)
    return counts


# ── Running it ───────────────────────────────────────────────────────────────

def sync(session: Session, hub: notion_hub.Hub, kinds: Tuple[str, ...] = ("recipes", "week", "pantry"),
         today: Optional[date_type] = None) -> Dict[str, Any]:
    """One pass of each kind asked for. This Week needs the recipes' pages for
    its relation, so asking for it also runs Recipes first."""
    out: Dict[str, Any] = {}
    if "recipes" in kinds or "week" in kinds:
        out["recipes"] = hub.with_source(SECTION, RECIPES, lambda c, s: sync_recipes(session, c, s))
    if "week" in kinds:
        pages = out["recipes"]["pages"]
        out["week"] = hub.with_source(SECTION, WEEK, lambda c, s: sync_week(session, c, s, pages, today))
    if "pantry" in kinds:
        out["pantry"] = hub.with_source(SECTION, PANTRY, lambda c, s: sync_pantry(session, c, s))
    return out


def describe(result: Dict[str, Any]) -> str:
    parts = []
    if "recipes" in result:
        r = result["recipes"]
        parts.append("Recipes: {} from Notion, {} to Notion, {} new from Notion, {} exported, {} removed".format(
            r["pulled"], r["pushed"], r["imported"], r["exported"], r["removed"]))
    if "week" in result:
        w = result["week"]
        parts.append("This Week: {} from Notion, {} to Notion, {} new, {} exported, {} removed".format(
            w["pulled"], w["pushed"], w["imported"], w["exported"], w["removed"]))
    if "pantry" in result:
        p = result["pantry"]
        parts.append("Pantry: {} added here, {} removed here, {} added there, {} removed there".format(
            p["added_here"], p["removed_here"], p["added_there"], p["removed_there"]))
    return "; ".join(parts) or "nothing to sync"


_run_lock = threading.Lock()


def run_sync_job(kinds: Tuple[str, ...] = ("recipes", "week", "pantry")) -> str:
    """The scheduled half. Raises when Notion could not be read or written, so
    the run is red; says so plainly when there is no token."""
    if not notion_hub.configured():
        return "Notion is not set up (NOTION_TOKEN, NOTION_SUPERAPP_PAGE), so there is nothing to sync with"
    engine = deps.ensure_configured()
    # One pass at a time: the five-minute run and an edit's run would
    # otherwise both import the same new Notion row.
    with _run_lock:
        session = Session(engine)
        try:
            with notion_hub.Hub() as hub:
                result = sync(session, hub, kinds)
        finally:
            session.close()
    log.info("kitchen: %s", describe(result))
    return describe(result)


_pending: Dict[str, threading.Timer] = {}
_pending_lock = threading.Lock()


def after_change(kind: str) -> None:
    """An edit in the app: sync that kind a few seconds from now, after the
    request's session has committed. Edits close together make one pass.
    Never raises; a failure waits for the five-minute pass."""
    if inline or not enabled() or not notion_hub.configured():
        return

    def run() -> None:
        with _pending_lock:
            _pending.pop(kind, None)
        try:
            run_sync_job((kind,))
        except NotionError as exc:
            log.warning("kitchen: could not send the %s edit to Notion; the next pass will: %s", kind, exc)
        except Exception:                       # noqa: BLE001 — a thread must not die silently
            log.exception("kitchen: the %s sync after an edit failed", kind)

    with _pending_lock:
        old = _pending.get(kind)
        if old is not None:
            old.cancel()
        timer = threading.Timer(AFTER_EDIT_SECONDS, run)
        timer.daemon = True
        _pending[kind] = timer
        timer.start()


__all__ = ["NotionError", "after_change", "body_of", "describe", "enabled", "run_sync_job", "sync",
           "sync_pantry", "sync_recipes", "sync_week"]
