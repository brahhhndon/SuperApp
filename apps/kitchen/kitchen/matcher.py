"""The pantry ingredient matcher, in Python.

A faithful port of `lib/matcher.js`, which was itself ported verbatim from the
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
from typing import Dict, List, Optional, Sequence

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
_PREP_SUFFIX = re.compile(r"(ed|ing)$")
_STEM = re.compile(r"(ies|es|s)$")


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
    """JavaScript's `String.replace` with a non-global regex replaces the first
    match only. The pattern is anchored to the end, so there is at most one."""
    return _STEM.sub("", word, count=1)


def split_parts(line: str) -> List[str]:
    """One ingredient line can list several things ("Tortillas, cabbage, and
    crema"). Split so each is judged on its own."""
    return [p.strip() for p in _SPLIT_PARTS.split(line) if len(p.strip()) > 1]


def head_noun(tokens: Sequence[str]) -> Optional[str]:
    """What the ingredient actually IS — the last substantive word. "chicken
    broth" is broth, not chicken. Without this, stock and broth match raw
    proteins."""
    return tokens[-1] if tokens else None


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

    head = stem(head_noun(tokens))
    qualifier = QUALIFIER.search(low)
    is_preserved = bool(FORM.search(low))

    for item in items:
        it = item.lower()
        if qualifier and qualifier.group(0) not in it:
            continue
        # canned/frozen must line up in both directions
        if is_preserved != bool(FORM.search(it)):
            continue
        for word in it.split():
            base = stem(word)
            if base == head or head in base or base in head:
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
