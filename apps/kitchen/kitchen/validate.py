"""The recipe validator, in Python.

A faithful port of `lib/validate.js` — the most-debugged code in the original
app, with a documented false-positive history (MIGRATION-PLAN.md §3). Its
regression controls were ported to `pytests/test_validate.py` before this file
was written, because CLAUDE.md is explicit that changing this without running
them is how old bugs come back.

Message text is reproduced exactly, including punctuation and number
formatting. That is not fussiness: `pytests/test_parity.py` compares this
implementation's output against the JavaScript one string-for-string, and a
prettier phrasing would be a silent behavioral change wearing a tidy hat.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# ── Reference tables ─────────────────────────────────────────────────────────
# Tier 1: deterministic structural checks.
# Tier 2: reference-table bands for method/temp/time.
# Context-aware exceptions included (acidic batters legitimately need more soda).

REF: Dict[str, List[Dict[str, Any]]] = {
    "ovenBands": [
        {"cue": re.compile(r"chicken thigh", re.I), "lo": 375, "hi": 450, "label": "chicken thighs"},
        {"cue": re.compile(r"chicken breast", re.I), "lo": 350, "hi": 450, "label": "chicken breasts"},
        {"cue": re.compile(r"salmon", re.I), "lo": 350, "hi": 450, "label": "salmon"},
    ],
    "sousVide": [
        {"cue": re.compile(r"chicken", re.I), "lo": 140, "hi": 155, "label": "chicken"},
        {"cue": re.compile(r"salmon", re.I), "lo": 110, "hi": 132, "label": "salmon"},
    ],
}

PASSIVE_RE = re.compile(r"(chill|refrigerate|rise|proof|rest|cool|marinate|soak|sit|stand)", re.I)

DUR_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:-|to|–)?\s*(\d+(?:\.\d+)?)?\s*(hours?|hrs?|minutes?|mins?)", re.I
)

_ACTIVE_COOKING = re.compile(r"simmer|boil|saut|fry|sear|bake|roast|grill|stir|cook", re.I)
_OPTIONAL_CEILING = re.compile(r"up to|or up|as long as")
_TEMP_RE = re.compile(r"(\d{3})\s*°?F")
_OVEN_SKIP_BEFORE = re.compile(r"internal|reaches|reads|until it|sous vide|circulator", re.I)
_OVEN_SKIP_AFTER = re.compile(r"\s*internal", re.I)
_OVEN_CUE = re.compile(r"bake|roast|oven|preheat|broil|air fry", re.I)
_SECTION_HEADER = re.compile(r"^(dough|filling|syrup|sauce|frosting|for rolling|glaze)\s*:")

MODIFIER = re.compile(
    r"\b(cups?|tbsp|tsp|oz|lb|lbs|cans?|large|small|medium|finely|roughly|thinly|chopped"
    r"|diced|sliced|minced|grated|shredded|fresh|softened|melted|drained|rinsed|divided"
    r"|halved|peeled|cubed|boneless|skinless|ground|plus|more|optional|taste|into|inch"
    r"|about|pieces?|and|or|for|the|with|well|room|temperature|packed|warm|cold|dry"
    r"|neutral|all|purpose)\b"
)

EQUIPMENT_CUES = {
    "Air Fryer": re.compile(r"air fry", re.I),
    "Slow Cooker": re.compile(r"slow cooker", re.I),
    "Sous Vide": re.compile(r"sous vide|circulator", re.I),
    "Grill": re.compile(r"\bgrill", re.I),
    "Instant Pot": re.compile(r"instant pot|pressure cook", re.I),
    "Cast Iron": re.compile(r"cast iron", re.I),
}

_ACIDIC = re.compile(
    r"molasses|buttermilk|brown sugar|yogurt|sour cream|cocoa|vinegar|lemon juice|carrot|banana",
    re.I,
)


# ── JavaScript-compatible helpers ────────────────────────────────────────────


def _js_number(value: float) -> str:
    """Format a number the way JavaScript string interpolation does.

    JS prints 2 for 2.0 and 1.5 for 1.5; Python's str() prints "2.0". Messages
    are compared against the JavaScript implementation character for character,
    so this difference is not cosmetic.
    """
    if value == int(value):
        return str(int(value))
    return repr(float(value))


def fmt_time(minutes: Optional[float]) -> str:
    """Port of lib/format.js's fmtTime."""
    if minutes is None or minutes == "":
        return "—"
    minutes = float(minutes)
    if minutes < 60:
        return _js_number(minutes) + "m"
    hours = int(minutes // 60)
    rem = minutes % 60
    if rem:
        return "{}h {}m".format(hours, _js_number(rem))
    return "{}h".format(hours)


def scan_durations(text: str) -> List[Dict[str, Any]]:
    """Durations mentioned in a line, in minutes.

    A range ("2 to 3 hours") reports its *upper* bound, matching `m[2] || m[1]`.
    """
    out = []
    for m in DUR_RE.finditer(text):
        value = float(m.group(2) or m.group(1))
        if m.group(3).lower().startswith("h"):
            value *= 60
        out.append({"min": value, "text": m.group(0)})
    return out


def oven_temps(text: str) -> List[int]:
    """Oven temperatures, excluding doneness and internal readings.

    The three guards are the false-positive history in miniature: a doneness
    check ("until it reaches 165°F"), an internal reading, and a temperature
    with no bake/roast cue near it are all not oven settings.
    """
    out = []
    for m in _TEMP_RE.finditer(text):
        before = text[max(0, m.start() - 55) : m.start()]
        after = text[m.start() : m.start() + 30]
        if _OVEN_SKIP_BEFORE.search(before):
            continue
        # `.search`, not `.match`: the JavaScript is `/\s*internal/i.test(after)`,
        # and `.test` looks anywhere in the string. Anchoring at the start here
        # let "130°F internally" through as an oven temperature.
        if _OVEN_SKIP_AFTER.search(after):
            continue
        if not _OVEN_CUE.search(before):
            continue
        out.append(int(m.group(1)))
    return out


def _leavening_number(line: str) -> Optional[float]:
    """The quantity on an ingredient line, mixed fractions included."""
    fraction = re.search(r"(?:(\d+)\s+)?(\d)/(\d)", line)
    if fraction:
        whole = int(fraction.group(1) or 0)
        return whole + int(fraction.group(2)) / int(fraction.group(3))
    number = re.search(r"(\d+(?:\.\d+)?)", line)
    return float(number.group(1)) if number else None


# ── The validator ────────────────────────────────────────────────────────────


_POULTRY = re.compile(r"\b(chicken|turkey)\b", re.I)
_NOT_RAW = re.compile(r"\b(broth|stock|bouillon|soup|fat|seasoning|cooked|rotisserie|leftover|cans?|canned|deli|smoked|bacon|vegan|vegetarian|meatless|plant-based)\b", re.I)


def raw_poultry(ingredients: str) -> bool:
    """Whether a line of the ingredients is chicken or turkey to cook, whatever Protein says: a recipe filed as
    "n/a" or Pork went unchecked. Not broth, nor what is bought cooked."""
    return any(_POULTRY.search(line) and not _NOT_RAW.search(line) for line in ingredients.split("\n"))


def validate_recipe(recipe: Dict[str, Any]) -> List[Dict[str, str]]:
    """Deterministic checks that run on every save. Returns issues, most
    severe first only insofar as the checks happen to run in that order —
    ordering is preserved from the JavaScript, not imposed."""
    issues: List[Dict[str, str]] = []

    def add(sev: str, msg: str) -> None:
        issues.append({"sev": sev, "msg": msg})

    steps = recipe.get("instructions") or ""
    ings = recipe.get("ingredients") or ""
    prep = recipe.get("prepTime") or 0
    cook = recipe.get("cookTime") or 0
    passive = recipe.get("passiveTime") or 0

    if not steps.strip() or not ings.strip():
        add("warn", "No ingredients or instructions yet — idea only.")
        return issues

    equipment = recipe.get("equipment") or []
    is_sous_vide = "Sous Vide" in equipment

    # ── passive time uncounted ──
    for line in steps.split("\n"):
        if not PASSIVE_RE.search(line):
            continue
        # a line that also describes active cooking isn't unattended waiting
        if _ACTIVE_COOKING.search(line):
            continue
        for duration in scan_durations(line):
            # "or up to 24 hours" is an optional ceiling, not a required wait
            at = line.find(duration["text"])
            before = line[max(0, at - 14) : at].lower()
            if _OPTIONAL_CEILING.search(before):
                continue
            if duration["min"] >= 30 and duration["min"] > passive + cook:
                add(
                    "error",
                    'Step says "{}" of waiting, but Wait time is only {}.'.format(
                        duration["text"].strip(), fmt_time(passive)
                    ),
                )

    # ── food safety ──
    protein = (recipe.get("protein") or "").lower()
    if (protein in ("chicken", "turkey") or raw_poultry(ings)) and not is_sous_vide and not re.search(r"165", steps):
        add("error", "Poultry recipe never states a 165°F doneness check.")
    if protein == "salmon" and not is_sous_vide and not re.search(r"1[23]\d\s*°?F", steps):
        add("warn", "No internal temp given for salmon (125-130°F moist, 145°F firm).")

    # ── equipment consistency ──
    for item in equipment:
        cue = EQUIPMENT_CUES.get(item)
        if cue and not cue.search(steps):
            add("warn", 'Tagged "{}" but the steps never use it.'.format(item))

    # ── ingredient cross-reference ──
    body = steps.lower()
    for line in ings.split("\n"):
        low = line.strip().lower()
        if not low or _SECTION_HEADER.match(low):
            continue
        cleaned = re.sub(r"\([^)]*\)", " ", low)
        cleaned = re.sub(r"[\d/¼½¾.\-]+", " ", cleaned)
        cleaned = MODIFIER.sub(" ", cleaned)
        cleaned = re.sub(r"[^a-z\s]", " ", cleaned)
        words = [w for w in cleaned.split() if len(w) >= 3]
        if not words:
            continue
        found = False
        for word in words:
            stemmed = re.sub(r"(ies|es|s)$", "", word, count=1)
            if word in body or (len(stemmed) >= 3 and stemmed in body):
                found = True
                break
        if not found:
            add(
                "warn",
                'Ingredient may be unused in the steps: "{}"'.format(line.strip()[:44]),
            )

    # ── oven temp bands ──
    if re.search(r"roast|bake", steps, re.I):
        for band in REF["ovenBands"]:
            if not band["cue"].search(ings):
                continue
            for temp in oven_temps(steps):
                if temp < band["lo"] or temp > band["hi"]:
                    add(
                        "warn",
                        "{} at {}°F is outside the usual {}-{}°F range.".format(
                            band["label"], temp, band["lo"], band["hi"]
                        ),
                    )

    # ── sous vide bands ──
    if is_sous_vide:
        found_temps = [int(m.group(1)) for m in _TEMP_RE.finditer(steps)]
        for band in REF["sousVide"]:
            if not band["cue"].search(ings):
                continue
            bad = [f for f in found_temps if f < band["lo"] or f > band["hi"]]
            if bad:
                add(
                    "warn",
                    "Sous vide {}: {}°F outside {}-{}°F.".format(
                        band["label"], ", ".join(str(b) for b in bad), band["lo"], band["hi"]
                    ),
                )

    # ── shrimp overcook ──
    if re.search(r"shrimp", ings, re.I):
        for line in steps.split("\n"):
            if not re.search(r"per side", line, re.I) or not re.search(r"shrimp", line, re.I):
                continue
            for duration in scan_durations(line):
                if duration["min"] > 4:
                    add(
                        "warn",
                        '"{} per side" is long for shrimp.'.format(duration["text"].strip()),
                    )

    # ── portion sanity ──
    portion = re.search(
        r"(\d+(?:\.\d+)?)\s*lb\s+[a-z,\s]*?(chicken|turkey|shrimp|salmon)", ings, re.I
    )
    servings = recipe.get("servings")
    if portion and servings and recipe.get("cat") not in ("Baking", "Dessert"):
        oz = float(portion.group(1)) * 16 / servings
        if oz < 4 or oz > 9:
            add(
                "warn",
                "{:.1f} oz {} per serving (typical is 4-9 oz).".format(oz, portion.group(2)),
            )

    # ── leavening, acid-aware ──
    if recipe.get("cat") in ("Baking", "Dessert"):
        flour = None
        soda = None
        for line in ings.split("\n"):
            low = line.lower()
            quantity = _leavening_number(line)
            if quantity is None:
                continue
            if re.search(r"flour", low) and re.search(r"cup", low) and flour is None:
                flour = quantity
            if re.search(r"baking soda", low):
                soda = quantity
        acidic = bool(_ACIDIC.search(ings))
        if flour and soda and not acidic and soda / flour > 0.6:
            add(
                "warn",
                "{} tsp soda per {} cups flour is high without an acidic ingredient.".format(
                    _js_number(soda), _js_number(flour)
                ),
            )

    # ── prep timeline consistency ──
    timeline = recipe.get("steps") or []
    if timeline:
        times = [s["t"] for s in timeline]
        start = max(times)
        active = prep + cook
        if active and abs(start - active) > max(8, active * 0.2):
            add(
                "warn",
                "Timeline starts at {} but prep+cook is {}.".format(
                    fmt_time(start), fmt_time(active)
                ),
            )
        for i in range(1, len(timeline)):
            if timeline[i]["t"] >= timeline[i - 1]["t"]:
                add("warn", "Timeline steps are not in descending order.")
                break

    if not issues:
        add("ok", "No issues found.")
    return issues
