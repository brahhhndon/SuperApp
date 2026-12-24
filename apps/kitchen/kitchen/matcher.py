"""The pantry ingredient matcher, in Python.

The same as `lib/matcher.js`, which was itself ported verbatim from the
original recipe-box artifact. It has a documented false-positive history
(MIGRATION-PLAN.md §3), which is why `tests/matcher.test.js` exists and why its
cases were ported to `pytests/test_matcher.py` *before* this file was written.

Faithful means identical outputs, not idiomatic Python. Where a JavaScript
construct has no direct equivalent the difference is called out inline, because
"I made it nicer" is exactly how the old bugs come back. `pytests/test_parity.py`
runs both implementations over a shared corpus and asserts they agree, so the
claim is checked rather than asserted.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Pattern, Sequence, Tuple

# Units, quantities and preparation words that say nothing about what the
# ingredient *is*. Ported character-for-character; the trailing alternatives
# (shapes and cuts) are the accumulated result of real false positives.
ING_NOISE = re.compile(
    r"\b(cups?|tbsp|tablespoons?|tsp|teaspoons?|oz|ounces?|lb|lbs|pounds?|grams?|pints?"
    r"|quarts?|gallons?|milliliters?|liters?|cans?|large|small|medium|finely|roughly"
    r"|thinly|chopped|diced|sliced|minced|grated|shredded|fresh|softened|melted|drained"
    r"|rinsed|divided|halved|peeled|cubed|cubes?|boneless|skinless|ground|plus|more"
    r"|optional|taste|into|inch|thickness|diameter|length|width|depth|height|about"
    r"|pieces?|and|or|for|the|with|well|room|temperature|packed|warm|cold|dry|neutral"
    r"|all|purpose|thawed|according|package|directions|deveined|patted|very|serving"
    r"|garnish|needed|desired|topping|toppings|dusting|drizzling|rolling|thin|thick"
    r"|each|even|size|bite|squeezed|seeded|stemmed|trimmed|crumbled|beaten|cooked|torn"
    r"|pounded|toasted|warmed|reserved|extra|good|quality|plain|low|sodium|unsalted"
    r"|whole|wheat|husked|cut|half|rings?|rounds?|moons?|strips?|chunks?|matchsticks?"
    r"|ribbons?|spears?|quartered|quarters?|coins?|discs?|disks?|sticks?|cutlets?"
    r"|medallions?|batons?|planks?|wheels?|juliennes?|chiffonade|fillets?|filets?"
    r"|portions?|tenders?|nuggets?|patt(?:y|ies)|split|separated|bunch|ears?|head"
    r"|handfuls?)\b"
)

# Words that change what an ingredient IS. "Chipotle peppers" is not satisfied
# by peppers; "tomato paste" is not satisfied by tomatoes. Deliberately narrow —
# dried/ground/crushed describe the normal pantry form of a staple.
QUALIFIER = re.compile(
    r"\b(chipotle|jalapeno|serrano|habanero|poblano|adobo|smoked|pickled|candied"
    r"|crystallized|sun|paste|powder)\b"
)

# Preserved vs fresh. A recipe calling for canned tomatoes is not satisfied by
# fresh ones from the farm share, and vice versa. "dried" is deliberately absent:
# dried oregano is simply the pantry form of oregano.
FORM = re.compile(r"\b(can|canned|jarred|frozen)\b")

# A part or preparation of the source ingredient rather than a different product.
# "Lemon juice" is satisfied by having lemons; "chicken broth" is not satisfied
# by having chicken, so broth/stock are deliberately NOT here.
DERIVED = re.compile(
    r"\b(juice|zest|wedges?|slices?|halves|leaves|sprigs?|florets?|stalks?|stems?"
    r"|cloves?|kernels?|rind|tops?)\b"
)

# Things nobody needs to shop for.
ALWAYS = re.compile(r"^(water|cold water|warm water|boiling water|ice|ice cubes)$")

_QUANTITY = re.compile(r"[\d/¼½¾.\-]+")
_NON_ALPHA = re.compile(r"[^a-z\s]")
_PARENTHETICAL = re.compile(r"\([^)]*\)")
_SPLIT_PARTS = re.compile(r",|\band\b|\bplus\b", re.IGNORECASE)
_OR = re.compile(r"\bor\b", re.IGNORECASE)
_PREP_SUFFIX = re.compile(r"(ed|ing)$")

# Two names for one thing, before the words are compared. Black pepper is not a
# pepper: "pepper" alone is the spice, "peppers" and "a red pepper" the
# vegetable. The cooking oils stand in for each other ("neutral" is noise, so
# all of them read as plain oil).
_SAME: List[Tuple[Pattern[str], str]] = [(re.compile(a), b) for a, b in (
    (r"\b(?:black|white) pepper(?:corns?)?\b", "peppercorn"),
    (r"\b(?:(?:red|green|yellow|orange) )?(?:bell |sweet )peppers?\b", "peppers"),
    (r"\b(?:red|green|yellow|orange) peppers?\b(?! flakes?)", "peppers"),
    (r"\bpepper\b(?! flakes?)", "peppercorn"),
    (r"\b(?:vegetable|canola|grapeseed|sunflower|safflower|avocado) oil\b", "oil"),
    (r"\b(?:freshly|coarsely|coarse|cracked|granulated|kosher|virgin|unbleached|organic|ripe)\b", " "),
)]
# Heads that say little alone: fish sauce is not soy sauce, so the word before
# must match too.
GENERIC = frozenset(("bean", "broth", "butter", "cheese", "cream", "flour", "milk", "noodle", "oil", "paste", "pepper",
                     "peppercorn", "powder", "sauce", "seed", "stock", "sugar", "syrup", "vinegar", "wine"))
# ...except that a recipe asking for just "oil" takes whichever is there.
ANY_KIND = frozenset(("bean", "broth", "noodle", "oil", "peppercorn", "stock", "vinegar", "wine"))
# An item ending in one of these is that, not what it is made from: rice vinegar
# is not rice, olive oil is not olives.
PRODUCT = GENERIC | frozenset(("bread", "chip", "cracker", "extract", "flake", "jam", "ketchup", "salt", "starch",
                               "tortilla", "water"))
DISTINCT = frozenset((("green", "onion"), ("spring", "onion"), ("sweet", "potato"), ("cauliflower", "rice")))


def is_prep_fragment(tokens: Sequence[str]) -> bool:
    """A fragment like "husked" or "grated and squeezed dry" is a preparation
    note attached to the ingredient before it, not a separate ingredient.

    Note `all([])` is True in both languages, so an empty token list reads as a
    prep fragment in both. `part_matches` never reaches here with one, because it
    returns early on empty — the behavior is preserved rather than tidied.
    """
    return all(_PREP_SUFFIX.search(t) for t in tokens)


def ing_tokens(line: str) -> List[str]:
    text = line.lower()
    text = _PARENTHETICAL.sub(" ", text)
    text = _QUANTITY.sub(" ", text)
    text = ING_NOISE.sub(" ", text)
    text = _NON_ALPHA.sub(" ", text)
    return [w for w in text.split() if len(w) >= 3]


def stem(word: str) -> str:
    """One form for one and many: "berries" and "berry", "radishes" and
    "radish", "cookies" and "cookie"."""
    if len(word) <= 3 or re.search(r"(ss|us|is)$", word):
        return word
    word = re.sub(r"(ies|ie)$", "y", word)
    return re.sub(r"(o|ch|sh|x|ss)es$|s$", r"\1", word)


def match_words(text: str) -> List[str]:
    """What is left to compare, singular, with `_SAME` applied."""
    low = _PARENTHETICAL.sub(" ", text.lower())
    for pattern, same in _SAME:
        low = pattern.sub(same, low)
    return [stem(w) for w in ing_tokens(DERIVED.sub(" ", low))]


def same_thing(line: Sequence[str], item: Sequence[str]) -> bool:
    """Whole words only, never a part of one: buttermilk is not butter and
    eggplant is not eggs (review, Dec 24)."""
    head = line[-1]
    if head not in item or (item[-1] != head and item[-1] in PRODUCT):
        return False
    before = line[-2] if len(line) > 1 else ""
    at = item.index(head)
    item_before = item[at - 1] if at else ""
    if head in GENERIC:
        return before in item if before else (not item_before or head in ANY_KIND)
    return ((before, head) in DISTINCT) == ((item_before, head) in DISTINCT)


def split_parts(line: str) -> List[str]:
    """One ingredient line can list several things ("Tortillas, cabbage, and
    crema"). Split so each is judged on its own."""
    return [p.strip() for p in _SPLIT_PARTS.split(line) if len(p.strip()) > 1]


def head_noun(tokens: Sequence[str]) -> Optional[str]:
    """What the ingredient actually IS — the last substantive word. "chicken
    broth" is broth, not chicken. Without this, stock and broth match raw
    proteins."""
    return tokens[-1] if tokens else None


def choices(part: str) -> List[List[str]]:
    """The things a part offers, each as `match_words`: "butter or oil" is
    either, and "chicken or vegetable broth" is two broths."""
    found = [w for w in (match_words(p) for p in _OR.split(part)) if w]
    last = found[-1][-1] if found else ""
    return [w if w[-1] in GENERIC or last not in GENERIC else w + [last] for w in found]


def part_matches(part: str, items: Sequence[str]) -> Optional[bool]:
    """True/False, or None when the part carries no substance and should be
    ignored entirely. The three-valued return is load-bearing: `cover_line`
    distinguishes "not covered" from "nothing here to cover"."""
    low = part.lower()
    tokens = ing_tokens(DERIVED.sub(" ", low))
    if not tokens:
        return None
    if is_prep_fragment(tokens):
        return None

    wanted = choices(part)
    if not wanted:
        return None
    qualifier = QUALIFIER.search(low)
    is_preserved = bool(FORM.search(low))

    for item in items:
        it = item.lower()
        if qualifier and qualifier.group(0) not in it:
            continue
        # canned/frozen must line up in both directions
        if is_preserved != bool(FORM.search(it)):
            continue
        have = match_words(item) or [stem(w) for w in it.split()]
        if have and any(same_thing(words, have) for words in wanted):
            return True
    return False


def cover_line(
    line: str, on_hand: Sequence[str], staples: Sequence[str]
) -> Optional[Dict[str, bool]]:
    """A line counts as covered only if every substantive part is covered — but
    the parts may be satisfied from different lists (tzatziki needs pantry
    yogurt AND a farm cucumber). None when the line has nothing to shop for."""
    covered = True
    uses_on_hand = False
    saw_any = False

    for part in split_parts(line):
        bare = " ".join(ing_tokens(part))
        if ALWAYS.match(bare):
            continue  # water, ice — never a purchase
        on_h = part_matches(part, on_hand)
        if on_h is None:
            continue  # no substance, skip
        saw_any = True
        st = part_matches(part, staples)
        if on_h:
            uses_on_hand = True
        if not on_h and not st:
            covered = False

    if not saw_any:
        return None
    return {"covered": covered, "usesOnHand": uses_on_hand}


def have_matches(line: str, items: Sequence[str]) -> bool:
    """Back-compat single-list check, used by the generated-idea cards."""
    parts = [m for m in (part_matches(p, items) for p in split_parts(line)) if m is not None]
    if not parts:
        return False
    return all(parts)
