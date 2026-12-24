"""Ingredient lines as amounts, added up across a week, sorted by aisle.

The shopping list used to stop at "which meals want this line", on purpose:
"2 cups flour, plus more for dusting" read as a number you would trust and get
wrong. What makes summing safe is being strict about when two amounts are the
same kind of thing:

  * **Parse** a line into an amount, a unit and the thing (`parse_line`). The
    number grammar is `parseAmount` in `web/src/sections/kitchen/utils.js`
    (the one cook mode scales with): "1 1/2", "1½", "2½", "0.75", "½", and a
    range "2-3" / "2 to 3", which shops for its larger end.
  * **Combine** only what is certainly the same (`combine`): the same unit, or
    units with a fixed ratio inside one system (tsp/tbsp/cup/fl oz/pint/quart/
    gallon; ml/l; oz/lb; g/kg). Anything else (cups and grams, a can and an
    ounce, a measured line and "salt to taste") is listed side by side, never
    converted by a guess at density.
  * **Aisle** by a small fixed word map (`aisle_for`), which a person's
    correction overrides per item (the `shopping_aisles` table).

Pure functions only; `kitchen/shopping.py` is the persisted list built on them.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .matcher import ing_tokens

# ── Amounts ─────────────────────────────────────────────────────────────────

VULGAR = {"¼": 0.25, "½": 0.5, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3, "⅛": 0.125,
          "⅜": 0.375, "⅝": 0.625, "⅞": 0.875}
_G = "¼½¾⅓⅔⅛⅜⅝⅞"
# The same alternatives, in the same order, as NUM in utils.js. "1-1/2" is a
# mixed number (1½), tried first so it is not read as a range from 1 to ½;
# "2-3", with no fraction after the hyphen, is still a range.
NUM = r"(?:\d+-\d+/\d+|\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?\s*[{g}]|\d+(?:\.\d+)?|[{g}])".format(g=_G)
_LEADING = re.compile(r"^\s*({n})(?:\s*(?:-|–|—|to)\s*({n}))?".format(n=NUM))


def parse_amount(text: str) -> Optional[float]:
    """"1 1/2" and "1-1/2" → 1.5, "½" → 0.5, "2½" → 2.5, "0.75" → 0.75; None when it is
    not a number. utils.js parseAmount, which returns NaN for None."""
    t = str(text).strip()
    m = re.match(r"^(\d+)(?:\s+|-)(\d+)/(\d+)$", t)
    if m:
        return int(m.group(1)) + int(m.group(2)) / int(m.group(3)) if int(m.group(3)) else None
    m = re.match(r"^(\d+)/(\d+)$", t)
    if m:
        return int(m.group(1)) / int(m.group(2)) if int(m.group(2)) else None
    m = re.match(r"^(\d+(?:\.\d+)?)?\s*([{}])$".format(_G), t)
    if m:
        return float(m.group(1) or 0) + VULGAR[m.group(2)]
    try:
        return float(t)
    except ValueError:
        return None


def format_amount(n: float) -> str:
    """An amount as a cook writes it: 1.5 → "1½", 0.333 → "⅓", 2 → "2",
    2.4 → "2.4". utils.js formatAmount."""
    whole = int(n + 1e-9)
    rest = n - whole
    if rest < 0.02:
        # A crumb of a scaled-down recipe is still something to buy, not "0".
        return str(whole) if whole or n <= 0 else "⅛"
    for glyph, value in VULGAR.items():
        if abs(value - rest) < 0.02:
            return "{}{}".format(whole or "", glyph)
    if abs(rest - 1) < 0.02:
        return str(whole + 1)
    out = round(n * 10) / 10
    if out == 0 and n > 0:
        return "⅛"
    return str(int(out)) if out == int(out) else str(out)


# ── Units ───────────────────────────────────────────────────────────────────

# Every spelling → (canonical unit, family, size in the family's base unit).
# Families combine within themselves only. US volume's base is a teaspoon,
# metric volume's a milliliter, US weight's an ounce, metric weight's a gram.
_UNITS: Dict[str, Tuple[str, str, float]] = {}


def _unit(canonical: str, family: str, size: float, *spellings: str) -> None:
    for s in (canonical,) + spellings:
        _UNITS[s] = (canonical, family, size)


_unit("tsp", "us-volume", 1, "teaspoon", "teaspoons", "tsps", "t")
_unit("tbsp", "us-volume", 3, "tablespoon", "tablespoons", "tbsps", "tbs", "tbl", "T")
_unit("cup", "us-volume", 48, "cups", "c")
_unit("fl oz", "us-volume", 6, "fluid ounce", "fluid ounces", "fl. oz", "fl oz.")
_unit("pint", "us-volume", 96, "pints", "pt")
_unit("quart", "us-volume", 192, "quarts", "qt")
_unit("gallon", "us-volume", 768, "gallons", "gal")
_unit("ml", "metric-volume", 1, "milliliter", "milliliters", "millilitre", "millilitres", "mL")
_unit("l", "metric-volume", 1000, "liter", "liters", "litre", "litres", "L")
_unit("oz", "us-weight", 1, "ounce", "ounces")
_unit("lb", "us-weight", 16, "lbs", "pound", "pounds")
_unit("g", "metric-weight", 1, "gram", "grams", "gr")
_unit("kg", "metric-weight", 1000, "kilogram", "kilograms", "kilo", "kilos")
# Counted things: each is its own family, so 2 cans and 1 can add up and a
# can never adds to an ounce.
for _name, _plural in (("clove", "cloves"), ("can", "cans"), ("jar", "jars"), ("package", "packages"),
                       ("bunch", "bunches"), ("head", "heads"), ("sprig", "sprigs"), ("stick", "sticks"),
                       ("slice", "slices"), ("pinch", "pinches"), ("dash", "dashes"), ("handful", "handfuls"),
                       ("piece", "pieces"), ("bag", "bags"), ("box", "boxes"), ("bottle", "bottles"),
                       ("stalk", "stalks"), ("sheet", "sheets"), ("block", "blocks"), ("container", "containers")):
    _unit(_name, _name, 1, _plural)
_unit("package", "package", 1, "packages", "pkg", "pkgs", "packet", "packets")

_unit("can", "can", 1.0, "tin", "tins")            # as British recipes write it
_PLURAL_UNIT = {"cup": "cups", "clove": "cloves", "can": "cans", "jar": "jars", "package": "packages",
                "bunch": "bunches", "head": "heads", "sprig": "sprigs", "stick": "sticks", "slice": "slices",
                "pinch": "pinches", "dash": "dashes", "handful": "handfuls", "piece": "pieces", "bag": "bags",
                "box": "boxes", "bottle": "bottles", "stalk": "stalks", "sheet": "sheets", "block": "blocks",
                "container": "containers", "pint": "pints", "quart": "quarts", "gallon": "gallons"}
# Spellings matched case-sensitively: "T" is a tablespoon and "t" a teaspoon
# only in that exact case; "L" and "mL" are a liter and a milliliter.
_CASED = {"T", "t", "L", "mL"}
# Longest first, so "fl oz" wins over "oz" and "tablespoons" over "t".
_UNIT_RE = re.compile(r"^({})(?![A-Za-z]|-[A-Za-z])\.?\s*".format(
    "|".join(re.escape(s) for s in sorted(_UNITS, key=len, reverse=True))), re.IGNORECASE)

# A number that is a size, not a count: "1-inch piece", "8-oz can".
# Only hyphenated ("8-oz") or the word inch: "8 oz cream cheese" is 8 ounces.
_SIZE_SUFFIX = re.compile(r"^(?:-\s*(?:inch(?:es)?|in|oz|ounces?)\b\.?|\s*inch(?:es)?\b)", re.IGNORECASE)

_EACH = re.compile(r"^(?:x\s*)?{}\s*-?\s*(?:oz|ounces?|lbs?|pounds?|g|grams?|ml|inch)\b\.?\s*(?=(?:cans?|tins?|jars?|packages?|pkgs?|"
                   r"bags?|box(?:es)?|bottles?|cartons?|containers?)\b)".format(NUM), re.IGNORECASE)

_SIZES = {"small", "medium", "large", "extra-large", "jumbo", "big", "heaping", "heaped", "level", "scant", "generous"}

# Words that say how the thing is prepared, not what it is. Taken off the name
# so "1 cup butter, softened" and "½ cup softened butter" are one butter. Not
# "ground" (ground beef is not beef) and not "dried" (dried oregano is a jar).
_PREP = {"chopped", "minced", "sliced", "grated", "shredded", "softened", "melted", "fresh", "freshly",
         "finely", "roughly", "coarsely", "thinly", "crumbled", "cubed", "diced", "peeled", "trimmed",
         "rinsed", "drained", "halved", "quartered", "julienned", "torn", "packed", "lightly", "beaten",
         "boneless", "skinless", "room-temperature", "cold", "warm", "divided", "optional", "about"}
# Canned and jarred things keep the word: canned diced tomatoes are not tomatoes.
_KEEPS_PREP = {"can", "jar", "package", "bag", "box"}

# Two names for the same purchase.
_ALIASES = {
    "granulated sugar": "sugar", "white sugar": "sugar",
    "all-purpose flour": "flour", "all purpose flour": "flour", "ap flour": "flour",
    "kosher salt": "salt", "sea salt": "salt", "table salt": "salt", "fine salt": "salt",
    "extra-virgin olive oil": "olive oil", "extra virgin olive oil": "olive oil", "evoo": "olive oil",
    "black pepper": "pepper", "ground black pepper": "pepper", "freshly ground black pepper": "pepper",
    "scallion": "green onion", "spring onion": "green onion",
    "garlic clove": "garlic", "cilantro leaf": "cilantro", "egg yolk": "egg", "egg white": "egg",
}

# What follows the thing and is about how much or how to use it, not what it is.
_TAIL = re.compile(r"\s*(?:\bplus\b|\bto taste\b|\bfor (?:serving|garnish|dusting|rolling|frying|drizzling|the\b)"
                   r"|\bas needed\b|\bif desired\b|\boptional\b|\bor more\b|\bdivided\b).*$", re.IGNORECASE)
# A line that is only a label ("Rub:", "For the glaze (double it):") is structure, not a thing to buy.
HEADING = re.compile(r"^[A-Za-z][^:]{0,60}:\s*$")


_INVARIANT = {"molasses", "series", "species", "grits", "oats", "swiss", "brussels", "chives"}


def singular(word: str) -> str:
    """"tomatoes" → "tomato", "berries" → "berry", "leaves" → "leaf", "eggs" →
    "egg". Only what a shopping list meets; "molasses", "hummus" and
    "asparagus" are left alone."""
    w = word.lower()
    if len(w) <= 3 or w in _INVARIANT or w.endswith(("ss", "us", "is", "ous")):
        return w
    if w.endswith("ies"):
        return w[:-3] + "y"
    if w.endswith("oes"):
        return w[:-2]
    if w.endswith("leaves") or w.endswith("halves"):
        return w[:-3] + "f"
    if w.endswith(("ches", "shes", "xes")):
        return w[:-2]
    if w.endswith("s"):
        return w[:-1]
    return w


def item_key(name: str) -> str:
    """The name two lines must share to be added up: lowercase, singular, no
    prep words, aliases folded ("Kosher salt" → "salt")."""
    words = [w for w in re.split(r"\s+", str(name or "").lower().replace(",", " ")) if w]
    words = [w for w in words if w not in _PREP]
    if words:
        words[-1] = singular(words[-1])
    key = " ".join(words).strip(" .-")
    return _ALIASES.get(key, key)


_JUICE_OF = re.compile(r"^(juice|zest|juice and zest|zest and juice)\s+(?:of|from)\s+({})\s+(.*)$".format(NUM),
                       re.IGNORECASE)
# "Rub: 2 tsp cumin, 1 tsp paprika": what the line is for, before what it lists.
_LABEL = re.compile(r"^[A-Za-z][A-Za-z '&-]{0,40}:\s+(?=\S)")
_AND_AMOUNT = re.compile(r"\s+(?:and|\+)\s+(?=(?:{})\s)".format(NUM), re.IGNORECASE)
# A later part that starts with one of these, or is only these, is about the
# thing before it: "skin on", "to serve", "such as basil".
_ABOUT = {"a", "about", "as", "at", "bone", "bone-in", "but", "cut", "each", "for", "from", "if", "in", "into",
          "like", "not", "of", "on", "one", "or", "plus", "preferably", "ideally", "see", "skin", "skin-on", "so",
          "such", "tails", "then", "to", "until", "use", "using", "very", "with", "without", "your"}


# Things that end the way "chopped", "slicing" and "separately" do.
_ENDS_LIKE_PREP = re.compile(r"(?:seed|weed|seasoning|dressing|stuffing|pudding|frosting|icing|filling|herring|jelly)$")


def _commas(text: str) -> List[str]:
    """Split at commas and semicolons, but not inside parentheses or "1,000"."""
    parts, depth = [""], 0
    for i, ch in enumerate(text):
        depth = max(0, depth + (ch == "(") - (ch == ")"))
        if ch in ",;" and not depth and not re.match(r"\d{3}\b", text[i + 1:]):
            parts.append("")
        else:
            parts[-1] += ch
    return parts


def _without_parens(text: str) -> Tuple[str, List[str]]:
    """The text outside parentheses, and what was in each outermost pair. One
    pass, so a line of nothing but parentheses costs no more than another."""
    outside, inside, depth, start = [], [], 0, 0
    for i, ch in enumerate(text):
        if ch == "(":
            if not depth:
                outside.append(text[start:i])
                start = i + 1
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
            if not depth:
                inside.append(text[start:i].strip(" ,"))
                start = i + 1
    outside.append(text[start:])                  # one never closed is part of the line
    return " ".join(" ".join(outside).split()), [p for p in inside if p]


def _is_thing(part: str) -> bool:
    """Whether a comma part names something to buy, not how to prepare it."""
    words = part.lower().split()
    if not words or words[0].strip("(") in _ABOUT:
        return False
    if _LEADING.match(part):
        # "¾ finely chopped and the rest left whole" is about the basil before it.
        after = _LEADING.sub("", part, count=1).lower().split()
        while after and after[0] in _PREP:
            after.pop(0)
        if not after or after[0] in ("and", "or", "then"):
            return False
    tokens = ing_tokens(part)
    if not tokens or _LEADING.match(part) or _ENDS_LIKE_PREP.search(tokens[-1]):
        return bool(tokens)
    return not tokens[-1].endswith(("ed", "ing", "ly"))


def split_line(line: str) -> List[str]:
    """One line as one line for each thing in it: "2 tsp cumin, 2 tsp paprika"
    is two, and so is "Salt and pepper". A later part is its own thing when it
    has its own amount, or when nothing in the line has one ("Tortillas,
    cabbage, and crema"). "3 cloves garlic, minced" is one."""
    text = " ".join(str(line or "").split())
    bare = _LABEL.sub("", re.sub(r"^[-•*·]\s*", "", text))
    if _JUICE_OF.match(bare):
        return [bare]
    pieces = [p for c in _commas(bare) for p in _AND_AMOUNT.split(c)]
    pieces = [re.sub(r"^and\s+", "", p.strip(), flags=re.IGNORECASE) for p in pieces if p.strip()]
    measured = [bool(_LEADING.match(p)) and not _SIZE_SUFFIX.match(p[_LEADING.match(p).end():]) for p in pieces]
    if not any(measured):
        halves = [re.split(r"\s+and\s+", p, flags=re.IGNORECASE) for p in pieces]
        pieces = [x for p, h in zip(pieces, halves) for x in (h if all(_is_thing(x) for x in h) else [p])]
        measured = [False] * len(pieces)
    out: List[str] = []
    listing = True
    for piece, has_amount in zip(pieces, measured):
        # The first thing may still be to come: "4 boneless, skinless chicken breasts".
        named = bool(out) and bool(ing_tokens(out[-1]))
        listing = listing and not has_amount          # "Salt, pepper, 1 tbsp oil": a list until an amount
        if not out or (named and _is_thing(piece) and (has_amount or listing)):
            out.append(piece)
        else:
            out[-1] += ", " + piece
    return out if len(out) > 1 else [bare]


def parse_line(line: str) -> Optional[Dict[str, Any]]:
    """One ingredient line as {qty, unit, family, size, name, key, note, raw}.

    `qty` is None for a line with no amount ("Salt and pepper"). None for
    a blank line or a section header ("Sauce:"), which are not things to buy.

        "1 1/2 cups all-purpose flour, sifted" → 1.5 cup flour, note "sifted"
        "3 cloves garlic, minced"              → 3 clove garlic
        "4 garlic cloves"                      → 4 clove garlic
        "1 can (15 oz) black beans, drained"   → 1 can black bean
        "2-3 chipotle peppers in adobo"        → 3 (the larger end)
    """
    raw = " ".join(str(line or "").replace("\u2044", "/").split())      # "1⁄2", as many recipe sites write it
    raw = re.sub(r"(?<=\d),(?=\d{3}\b)", "", raw)                          # "1,000 g"
    text = re.sub(r"^[-•*·]\s*", "", raw)
    if not text or HEADING.match(text):
        return None

    qty: Optional[float] = None
    notes: List[str] = []
    # "Juice of 1 lemon", "zest of 2 limes": what to buy is the lemon.
    jm = _JUICE_OF.match(text)
    if jm:
        notes.append(jm.group(1).lower())
        text = "{} {}".format(jm.group(2), jm.group(3))
    m = _LEADING.match(text)
    sized_by = _SIZE_SUFFIX.match(text[m.end():]) if m else None
    if m and sized_by:
        # "1 1/2-inch piece ginger", "1-inch knob": the number is the piece's
        # size, not how many to buy. One piece, with the size as a note.
        notes.append("{}-{}".format(format_amount(parse_amount(m.group(1)) or 0),
                                    sized_by.group(0).strip(" -")))
        text = text[m.end() + sized_by.end():].lstrip()
        if _UNIT_RE.match(text):
            qty = 1.0
    elif m:
        low = parse_amount(m.group(1))
        high = parse_amount(m.group(2)) if m.group(2) else None
        if low is not None:
            qty = max(low, high) if high is not None else low
            text = text[m.end():].lstrip()
    elif re.match(r"^an?\s+", text, re.IGNORECASE):
        # "a pinch of salt", "an onion": one.
        rest = re.sub(r"^an?\s+", "", text, flags=re.IGNORECASE)
        if _UNIT_RE.match(rest) or " of " not in rest.lower():
            qty, text = 1.0, rest
    if qty is not None:
        # "1 14-ounce can tomatoes": a count, then the size of each.
        each = _EACH.match(text)
        if each:
            notes.append(each.group(0).strip())
            text = text[each.end():]

    # "1 (14 oz) can tomatoes" and "1 can (15 oz) beans": the size is a note.
    text, asides = _without_parens(text)
    notes.extend(asides)

    size = ""
    first = text.split(" ", 1)[0].lower() if text else ""
    if first in _SIZES:
        size, text = first, text[len(first):].lstrip()

    unit = family = None
    unit_size = 1.0
    if qty is not None:
        um = _UNIT_RE.match(text)
        if um:
            spelled = um.group(1)
            found = _UNITS.get(spelled) if spelled in _CASED else None
            if found is None:
                lowered = {k.lower(): v for k, v in _UNITS.items() if k not in _CASED}
                found = lowered.get(spelled.lower())
            # A bare "t" or "c" is only a unit when written as one: "2 c flour"
            # yes; "2 carrots" never reaches here (the lookahead needs a non-letter).
            if found is not None:
                unit, family, unit_size = found
                text = text[um.end():].lstrip()
                text = re.sub(r"^of\s+", "", text, flags=re.IGNORECASE)
                # "1 tbsp. plus 1 tsp. soy sauce": the second amount is added
                # when it is the same kind of unit, else kept as a note.
                # So is "1 lb 4 oz"; "1 cup/240 ml" says the one amount twice.
                again = re.match(r"^/\s*{}\s*".format(NUM), text)
                twice = _UNIT_RE.match(text[again.end():]) if again else None
                if twice:
                    text = text[again.end() + twice.end():].lstrip()
                pm = re.match(r"^(?:(?:plus|and|\+)\s+)?({})\s*".format(NUM), text, re.IGNORECASE)
                more = _UNIT_RE.match(text[pm.end():]) if pm else None
                more_unit = _UNITS.get(more.group(1)) or {k.lower(): v for k, v in _UNITS.items()
                                                         if k not in _CASED}.get(more.group(1).lower()) if more else None
                if pm and more_unit is not None:
                    extra = parse_amount(pm.group(1))
                    if extra is not None and more_unit[1] == family:
                        qty += extra * more_unit[2] / unit_size
                    else:
                        notes.append(text[:pm.end() + more.end()].strip())
                    text = text[pm.end() + more.end():].lstrip()
        if not size:
            first = text.split(" ", 1)[0].lower() if text else ""
            if first in _SIZES:
                size, text = first, text[len(first):].lstrip()

    # The tail: "plus more for dusting", "to taste", "for serving".
    tail = _TAIL.search(text)
    if tail and tail.start() > 0:
        notes.append(text[tail.start():].strip(" ,"))
        text = text[:tail.start()]

    # The name is the first comma part that is not only prep words, so
    # "4 boneless, skinless chicken thighs, cut up" is chicken thighs.
    parts = [p.strip() for p in text.split(",")]
    name_at = 0
    while name_at < len(parts) - 1 and all(w.lower() in _PREP for w in parts[name_at].split()):
        name_at += 1
    name = parts[name_at] if parts else ""
    notes.extend(p for p in parts[name_at + 1:] if p)
    name = name.strip(" .;*()")

    # "4 garlic cloves": the count unit came after the thing.
    if qty is not None and unit is None:
        tm = re.match(r"^(.*\S)\s+(cloves?)$", name, re.IGNORECASE)
        if tm:
            name, unit, family, unit_size = tm.group(1), "clove", "clove", 1.0

    keep_prep = unit in _KEEPS_PREP
    display = " ".join(w for w in name.split() if keep_prep or w.lower() not in _PREP) or name
    kept = display.split()
    while len(kept) > 1 and kept[-1].lower() in ("and", "or"):      # "carrots trimmed and finely chopped"
        kept.pop()
    display = " ".join(kept)
    if keep_prep and display:
        words = display.lower().split()
        words[-1] = singular(words[-1])
        key = _ALIASES.get(" ".join(words), " ".join(words))
    else:
        key = item_key(display)
    if not key:
        return None
    return {"qty": qty, "unit": unit, "family": family, "size": unit_size, "name": display,
            "key": key, "note": "; ".join(n for n in notes if n), "raw": raw, "sized": size}


def scale(parsed: Dict[str, Any], factor: float) -> Dict[str, Any]:
    if parsed.get("qty") is None or not factor or factor == 1:
        return parsed
    return {**parsed, "qty": parsed["qty"] * factor}


# ── Combining ───────────────────────────────────────────────────────────────

def _unit_text(unit: str, qty: float) -> str:
    """Plural from the amount as shown: 1.02 cups prints as "1", so "1 cup"."""
    shown = parse_amount(format_amount(qty)) or 0
    return _PLURAL_UNIT.get(unit, unit) if shown > 1 + 1e-9 else unit


def _in_best_unit(family: str, base: float) -> Tuple[float, str]:
    """A family's total in the unit a cook would write it in."""
    if family == "us-volume":
        if base >= 12 - 1e-9:                      # a quarter cup or more
            return base / 48, "cup"
        if base >= 3 - 1e-9:
            return base / 3, "tbsp"
        return base, "tsp"
    if family == "metric-volume":
        return (base / 1000, "l") if base >= 1000 else (base, "ml")
    if family == "us-weight":
        return (base / 16, "lb") if base >= 16 else (base, "oz")
    if family == "metric-weight":
        return (base / 1000, "kg") if base >= 1000 else (base, "g")
    return base, family


_BIG_UNITS = {"cup", "lb", "kg", "l"}


def amount_text(qty: float, unit: Optional[str]) -> str:
    if not unit:
        return format_amount(qty)
    return "{} {}".format(format_amount(qty), _unit_text(unit, qty))


def combine(entries: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Parsed lines (each with `meal`) added up by key.

    Each result: {key, name, parts: ["1½ cups", "200 g"], amount, text,
    unmeasured, forMeals, lines}. Within a key, amounts of one family add up
    (a unit kept when every line used it, the best unit otherwise); families
    that cannot meet stay separate parts, in the order they were first seen.
    """
    groups: Dict[str, Dict[str, Any]] = {}
    for e in entries:
        g = groups.setdefault(e["key"], {"key": e["key"], "names": [], "families": {}, "order": [],
                                         "unmeasured": False, "forMeals": [], "lines": [], "counted": 0.0, "measured_name": False})
        if e["name"] not in g["names"]:
            if e.get("qty") is not None and not g["measured_name"]:
                g["names"].insert(0, e["name"])
                g["measured_name"] = True
            else:
                g["names"].append(e["name"])
        meal = e.get("meal") or ""
        if meal and meal not in g["forMeals"]:
            g["forMeals"].append(meal)
        g["lines"].append({"line": e["raw"], "meal": meal})
        if e.get("qty") is None:
            g["unmeasured"] = True
            continue
        fam = e.get("family") or "count"
        f = g["families"].get(fam)
        if f is None:
            f = g["families"][fam] = {"base": 0.0, "units": set()}
            g["order"].append(fam)
        f["base"] += e["qty"] * (e.get("size") or 1.0)
        f["units"].add(e.get("unit"))
        if fam == "count":
            g["counted"] += e["qty"]

    out = []
    for g in groups.values():
        parts = []
        for fam in g["order"]:
            f = g["families"][fam]
            if fam == "count":
                parts.append(format_amount(f["base"]))
                continue
            qty, best = _in_best_unit(fam, f["base"])
            unit = next(iter(f["units"])) if len(f["units"]) == 1 else None
            kept = f["base"] / _UNITS[unit][2] if unit else 0
            if unit and best not in _BIG_UNITS and kept >= 0.25 - 1e-9:
                # One unit throughout: as the recipes wrote it ("4 tsp", not
                # "1⅓ tbsp"), unless it adds up to a cup, a pound, a kilo or a
                # liter, or shrinks below a quarter of one (⅛ cup is 2 tbsp).
                parts.append(amount_text(kept, unit))
            else:
                parts.append(amount_text(qty, best))
        name = _display_name(g["names"], g["counted"], bool(parts) and g["order"] == ["count"])
        amount = " + ".join(parts)
        if not parts:
            text = name
        elif len(parts) == 1:
            text = "{} {}".format(parts[0], name)
        else:
            text = "{} ({})".format(name, amount)
        if parts and g["unmeasured"]:
            text += ", plus more"
        out.append({"key": g["key"], "name": name, "parts": parts, "amount": amount, "text": text,
                    "unmeasured": g["unmeasured"], "forMeals": g["forMeals"], "lines": g["lines"]})
    return out


def _display_name(names: List[str], counted: float, only_counted: bool) -> str:
    """The name as a recipe wrote it, preferring a line that measured it
    ("1 tsp salt" over "Salt to taste"), and plural when there is more than
    one of a counted thing ("3 lemons")."""
    name = names[0]
    if only_counted and counted > 1 + 1e-9:
        for n in names:
            last = n.split()[-1]
            if singular(last) != last.lower():
                return n
        if not re.search(r"\b(in|of|or|and|with)\b", name):
            low = name.lower()
            if low.endswith(("ch", "sh", "x")) or low.endswith(("tomato", "potato")):
                return name + "es"
            if re.search(r"[^aeiou]y$", low):
                return name[:-1] + "ies"
            return name + "s"
    return name


# ── Aisles ──────────────────────────────────────────────────────────────────

AISLES = ("Produce", "Meat & seafood", "Dairy & eggs", "Bakery & bread", "Pasta, rice & grains",
          "Canned & jarred", "Baking", "Spices & seasonings", "Oils, vinegars & sauces", "Snacks & nuts",
          "Frozen", "Drinks", "Household", "Other")

# Whole names first: the phrases where the last word would mislead.
_PHRASES = {
    "coconut milk": "Canned & jarred", "peanut butter": "Snacks & nuts", "almond butter": "Snacks & nuts",
    "soy sauce": "Oils, vinegars & sauces", "fish sauce": "Oils, vinegars & sauces",
    "hot sauce": "Oils, vinegars & sauces", "tomato sauce": "Canned & jarred", "tomato paste": "Canned & jarred",
    "diced tomato": "Canned & jarred", "crushed tomato": "Canned & jarred", "baking soda": "Baking",
    "baking powder": "Baking", "brown sugar": "Baking", "powdered sugar": "Baking", "cream cheese": "Dairy & eggs",
    "sour cream": "Dairy & eggs", "greek yogurt": "Dairy & eggs", "ice cream": "Frozen",
    "frozen pea": "Frozen", "green onion": "Produce", "bell pepper": "Produce", "chili powder": "Spices & seasonings",
    "garlic powder": "Spices & seasonings", "onion powder": "Spices & seasonings", "red pepper flake": "Spices & seasonings",
    "lemon juice": "Produce", "lime juice": "Produce", "chicken broth": "Canned & jarred",
    "vegetable broth": "Canned & jarred", "beef broth": "Canned & jarred", "chicken stock": "Canned & jarred",
    "vanilla extract": "Baking", "chocolate chip": "Baking", "sesame seed": "Spices & seasonings",
    "paper towel": "Household", "dish soap": "Household", "trash bag": "Household", "aluminum foil": "Household",
    "parchment paper": "Household", "plastic wrap": "Household", "toilet paper": "Household",
    "sesame oil": "Oils, vinegars & sauces", "olive oil": "Oils, vinegars & sauces", "rice vinegar": "Oils, vinegars & sauces",
    "maple syrup": "Oils, vinegars & sauces", "in adobo": "Canned & jarred",
    "pepper": "Spices & seasonings", "black bean": "Canned & jarred", "white bean": "Canned & jarred",
    "kidney bean": "Canned & jarred", "pinto bean": "Canned & jarred", "green bean": "Produce",
}

_WORDS = {
    "Produce": "apple avocado banana basil berry blueberry broccoli cabbage carrot cauliflower celery "
               "cilantro corn cucumber dill eggplant garlic ginger grape herb jalapeño jalapeno kale leek lemon "
               "lettuce lime mango mint mushroom onion orange parsley pear potato radish rosemary sage scallion "
               "shallot spinach sprout squash strawberry thyme tomato zucchini arugula chive peach plum "
               "asparagus beet fennel chard bok choy pea shiitake chile chili serrano poblano yam watermelon "
               "romaine greens floret peppers apricot broccolini vegetable veggie",
    "Meat & seafood": "beef breast chicken chorizo cod fillet fish ham lamb pork prosciutto salmon sausage "
                      "shrimp steak thigh tilapia tuna turkey bacon brisket rib drumstick halibut scallop "
                      "crab lobster mussel clam meatball pancetta tenderloin wing",
    "Dairy & eggs": "butter buttermilk cheddar cheese cream egg feta milk mozzarella parmesan ricotta "
                    "yogurt goat halloumi gruyere pecorino provolone ghee half-and-half kefir mascarpone",
    "Bakery & bread": "bagel baguette bread bun ciabatta croissant flatbread naan pita roll tortilla "
                      "brioche sourdough wrap dough",
    "Pasta, rice & grains": "barley couscous farro linguine macaroni noodle oat orzo pasta penne quinoa "
                            "rice spaghetti fettuccine rigatoni ramen soba udon bulgur polenta oats",
    "Canned & jarred": "bean broth chickpea lentil olive stock salsa caper artichoke pickle tomatillo",
    "Baking": "flour sugar yeast cornstarch cocoa chocolate molasses honey vanilla extract powder rosewater breadcrumb panko",
    "Spices & seasonings": "cardamom cayenne cinnamon clove coriander cumin nutmeg oregano paprika pepper "
                           "salt spice turmeric seasoning allspice bay za'atar sumac fenugreek masala",
    "Oils, vinegars & sauces": "ketchup mayonnaise mayo mustard oil sauce sriracha tahini vinegar "
                               "worcestershire miso dressing syrup gochujang harissa pesto",
    "Snacks & nuts": "almond cashew chip cracker peanut pecan pistachio walnut nut seed raisin pretzel",
    "Frozen": "frozen phyllo edamame",
    "Drinks": "beer coffee juice soda tea water wine sparkling",
    "Household": "foil napkin towel soap detergent sponge battery bag",
}
_BY_WORD: Dict[str, str] = {}
for _aisle, _words in _WORDS.items():
    for _w in _words.split():
        _BY_WORD.setdefault(singular(_w), _aisle)


def aisle_for(key: str) -> str:
    """Which aisle a thing is in: a whole-name phrase first, then the last
    word ("chicken broth" is broth, not chicken), then any word, else Other.
    Deterministic: the same name is always the same aisle."""
    k = str(key or "").lower().strip()
    if not k:
        return "Other"
    if k in _PHRASES:
        return _PHRASES[k]
    for phrase, aisle in sorted(_PHRASES.items(), key=lambda p: -len(p[0])):
        if re.search(r"\b{}\b".format(re.escape(phrase)), k):
            return aisle
    words = [singular(w) for w in re.split(r"[^a-z'à-ÿ-]+", k) if w]
    if words and words[0] == "frozen":
        return "Frozen"
    for w in reversed(words):
        if w in _BY_WORD:
            return _BY_WORD[w]
    return "Other"
