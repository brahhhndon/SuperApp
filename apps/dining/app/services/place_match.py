"""Whether two discoveries are one restaurant, whether a name is a name, and
whether a place is meant to last.

The pipeline used to know a place only by the exact wording of its name. Google
News serves the same headline for months, a run reads it every day, and when the
headline never names the restaurant ("New Greenpoint Restaurant Is Pouring
Pickle Martinis") the model answers with something different each time: a
description, or a name it made up. Each wording became a row of its own.

Everything here is plain rules over text already in hand: no model call, no
network, no database. The rules lean one way on purpose. A duplicate that slips
through costs one more tap; two real places joined costs a restaurant nobody
sees. So names alone join two rows only when they are the same words, and
anything looser needs evidence from outside the name: the same article, or the
same neighborhood in the same few weeks.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date as date_type
from difflib import SequenceMatcher
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Tuple

from core import geo_nyc as geo

# Words that say what kind of place it is.
_KINDS = frozenset("""
    bakery bar bistro bodega brasserie brewery burger burgers cafe basement cantina chain club cocktail cocktails
    coffee coffeehouse concept creamery deli destination diner dining edition museum art eatery food hall grill
    hotspot house izakaya joint kitchen kiosk lounge market outpost parlor patisserie pizzeria place pub
    restaurant restaurants room salumeria shop speakeasy spot stand steakhouse steakhouses tavern
    taqueria tearoom trattoria venue wine
""".split())

# What it serves, and where the cooking comes from.
_CUISINES = frozenset("""
    american asian bagel bagels barbecue bbq bread brioche british caribbean chicken chinese croissants
    cuban diasporan ecuadorian filipino french georgian greek halal hawaiian indian irish italian ish
    japanese korean kosher martini martinis mediterranean mexican omakase oyster pan pizza raw ramen
    rotisserie sandwich sandwiches seafood secret southern spanish steak sushi taco tacos thai vegan
    vegetarian vietnamese yemeni chips dim fish peruvian sichuan sum tamil
""".split())

# Words a writer uses about a place whose name they haven't given.
_TELLING = frozenset("""
    focused foot high iconic import luxurious powerhouses preview right now rooftop story tech top
    a acclaimed adjacent ambitious an another anticipated beloved best biggest buzzy chef chefs classic coastal cult debut debuts exciting
    expansion family famous fancy favorite favourite first forthcoming glorious growing highly inspired
    its legendary location locations longtime magnet massive most multiple neighborhood new newest next
    notable old opening openings our owned popular reopened restaurants revamped second sleek team teams their
    third this trendy two three trilogy unnamed upcoming upscale weekly year
""".split())

_SMALL = frozenset("""
    and at by co door el en for from in inside la le next of on s season style the to with
    winter spring summer fall autumn january february march april may june july august september october
    november december
""".split())

_BASE_LOCAL = frozenset("""
    astoria avenue borough bronx brooklyn chelsea chinatown city district downtown dumbo east fidi flatiron gramercy
    harlem heights hill island koreatown location lower manhattan midtown neighborhood noho nolita nomad
    ny nyc park queens ridgewood
    side slope soho square staten street times town tribeca uptown upper village waterfront west
""".split())


def _fold(text: str) -> str:
    """Lowercase, one alphabet: "Bar des Blés" and "Bar des Bles" are one name."""
    plain = unicodedata.normalize("NFKD", text or "")
    plain = "".join(c for c in plain if not unicodedata.combining(c)).lower()
    return plain.replace("’", "'").replace("‘", "'").replace("&", " and ")


def words(text: str) -> List[str]:
    """The words of a name or a headline, with possessives reduced to the owner."""
    folded = re.sub(r"'s\b|(?<=s)'(?!\w)", " ", _fold(text)).replace("'", "")
    return re.findall(r"[a-z0-9]+", folded)


_LOCAL = _BASE_LOCAL | frozenset(
    word
    for name in list(geo.BOROUGHS) + list(geo.NEIGHBORHOOD_TO_BOROUGH)
    for word in re.findall(r"[a-z]+", name)
)
_ORDINARY = _KINDS | _CUISINES | _TELLING | _SMALL | _LOCAL


def _is_ordinary(word: str) -> bool:
    return word in _ORDINARY or bool(re.fullmatch(r"\d+(st|nd|rd|th)?", word))


def _telling_words(name: str) -> FrozenSet[str]:
    # "New York" is a place, not a claim that anything is new.
    return frozenset(words(re.sub(r"(?i)\bnew york\b", " ", name))) & _TELLING


def core_words(name: str) -> FrozenSet[str]:
    """The words that could only belong to this place."""
    return frozenset(w for w in words(name) if not _is_ordinary(w) and w != "york")


def is_a_description(name: str, headline_only: bool = False) -> bool:
    """A phrase about a restaurant, standing where its name should be.

    Real places are named out of ordinary words too (The Grill, Gin Bar), so
    a name with nothing distinctive in it is only refused when something else
    gives it away: a word no restaurant puts on its sign, or a source that was
    a headline and nothing more, where there was no text to find a name in."""
    if core_words(name):
        return False
    return headline_only or bool(_telling_words(name)) or words(name)[-1:] in (["restaurant"], ["eatery"], ["spot"])


def is_grounded(name: str, text: str) -> bool:
    """Whether the source uses the words of this name at all.

    Asked for a name a headline doesn't give, a model supplies one: a famous
    restaurant, or one that never existed. The words of a name that was read
    are always in what was read."""
    core = core_words(name) or frozenset(words(name))
    read = [w.rstrip("s") for w in words(text)]
    # "Pikapika", from an article that writes "Pika Pika", and the other way round.
    present = {*read, *(a + b for a, b in zip(read, read[1:]))}
    whole = "".join(words(name)).rstrip("s")
    return {w.rstrip("s") for w in core} <= present or (len(whole) > 5 and whole in present)


# ── Meant to last ────────────────────────────────────────────────────────────

_COUNT = r"(?:one|two|three|four|five|six|seven|a|a single|just one|\d{1,2})"
_SHORT_RUN = re.compile(
    r"\bfor (?:just |only )?" + _COUNT + r" (?:days?|nights?|evenings?|weekends?|weeks?|months?) only\b"
    r"|\bfor (?:just |only )?" + _COUNT + r" (?:days?|nights?|evenings?|weekends?)(?=[.,;]|$)"
    r"|\b(?:one|two|three) (?:day|night|weekend|week)s? only\b"
    r"|\bthis (?:week|weekend|month) only\b"
    r"|\b(?:dinner|tasting|ticketed) (?:event|series)\b"
    r"|\bfor " + _COUNT + r" (?:\w+ )?dinners\b"
    r"|\btakeover series\b"
    r"|\b(?:\w+-)?(?:evening|night|week|weekend|month)(?:-long)? pop-?up\b"
)
_POP_UP = re.compile(r"\b(?:a|an|its|the|new|this)\b(?: [\w'-]+){0,4} (?:pop-?up|residency)\b")
_NOW_LASTING = re.compile(
    r"\b(?:permanent|semi-permanent|brick-and-mortar|(?:own|first|physical|new) storefront|physical location|"
    r"(?:began|begun|started|launched) as|former(?:ly)?|following|after|graduat\w+|first (?:physical )?(?:location|shop|restaurant)|"
    r"is opening a|before opening|opening fully)\b"
)


def _sentence(text: Optional[str]) -> str:
    return re.sub("[\u2010-\u2015]", "-", _fold(text or ""))


def mentions_a_pop_up(text: Optional[str]) -> bool:
    return bool(re.search(r"\b(?:pop-?up|residency)\b", _sentence(text)))


def says_it_is_temporary(text: Optional[str]) -> bool:
    """Whether a sentence about a place says outright that it won't stay.

    Only the sentence written about this one place is safe to read this way: an
    article's body mentions other people's pop-ups. A lasting restaurant that
    began as a pop-up counts as lasting."""
    folded = _sentence(text)
    if _SHORT_RUN.search(folded):
        return True
    return bool(_POP_UP.search(folded)) and not _NOW_LASTING.search(folded)


# ── The same place ───────────────────────────────────────────────────────────

# Two write-ups of one opening rarely disagree about the date by more.
MAX_DAYS_APART = 30
# "Lao Shan Quian" for "Lao Shan Qian": how alike two spellings must be.
_SPELLING_MATCH = 0.9
_DATED = ("stated", "relative", "month")


@dataclass(frozen=True)
class Place:
    """What the rules look at, worked out once per name."""

    row: Any
    key: str                       # the name's words, no "the", no bracketed aside
    spelling: str                  # its letters alone: "Pika Pika" is "Pikapika"
    all_words: FrozenSet[str]
    core: FrozenSet[str]
    owner: Optional[str]           # "x" when the name is "X's something"
    possessive: bool               # the whole name is "X's"
    neighborhood: Optional[str]
    borough: Optional[str]
    link: Optional[str]
    branch: bool                   # the name itself says where: "X (Brooklyn)"
    opening_date: Optional[date_type]


def _split_aside(name: str) -> Tuple[str, str]:
    """("Golden Ladle", "Brooklyn") from "Golden Ladle (Brooklyn)"."""
    aside = " ".join(re.findall(r"\(([^)]*)\)", name))
    bare = re.sub(r"\([^)]*\)", " ", name).strip()
    return (bare, aside) if words(bare) else (name, "")


def name_key(name: str) -> str:
    """One spelling for "The Harbor Point Inn" and "Harbor Point Inn"."""
    found = [w for w in words(name) if w != "and"] or words(name)
    if len(found) > 1 and found[0] == "the":
        found = found[1:]
    return " ".join(found)


def _area(neighborhood: Optional[str], borough: Optional[str], aside: str) -> Tuple[Optional[str], Optional[str]]:
    where = geo.resolve_neighborhood(neighborhood or "") or geo.resolve_neighborhood(aside)
    if where is None and neighborhood and not geo.resolve_borough(neighborhood):
        where = " ".join(words(neighborhood)) or None
    in_borough = geo.resolve_borough(aside) or geo.resolve_borough(borough or "")
    if in_borough is None and where:
        in_borough = geo.NEIGHBORHOOD_TO_BOROUGH.get(where)
    return where, in_borough


def place(
    name: str, neighborhood: Optional[str] = None, borough: Optional[str] = None,
    link: Optional[str] = None, opening_date: Optional[date_type] = None,
    precision: Optional[str] = None, row: Any = None,
) -> Place:
    bare, aside = _split_aside(name)
    where, in_borough = _area(neighborhood, borough, aside)
    owner = re.match(r"\s*(?:the )?(.+?)(?:'s|s')\s+\S", _fold(bare))
    letters = re.sub(r"^the\s+|\band\b|[^a-z0-9]", "", _fold(bare).strip())
    return Place(
        row=row, key=name_key(bare), spelling=letters, all_words=frozenset(name_key(bare).split()),
        core=core_words(bare), owner=name_key(owner.group(1)) if owner else None,
        possessive=bool(re.search(r"(?:'s|s')\s*$", _fold(bare))),
        neighborhood=where, borough=in_borough, link=link,
        branch=bool(geo.resolve_neighborhood(aside) or geo.resolve_borough(aside)),
        opening_date=opening_date if precision in _DATED else None,
    )


def place_of(row: Any) -> Place:
    return place(
        row.name, row.neighborhood, row.borough, row.source_url,
        row.opening_date, row.opening_date_precision, row=row,
    )


def _elsewhere(a: Place, b: Place) -> bool:
    """Both say where they are, and it isn't the same place. This is what keeps
    two branches of one chain apart."""
    if a.borough and b.borough and a.borough != b.borough:
        return True
    return bool(a.neighborhood and b.neighborhood and a.neighborhood != b.neighborhood)


def _only_adds_ordinary_words(a: Place, b: Place) -> bool:
    """One name is the other plus words like "restaurant" or "Brooklyn"."""
    short, long = sorted((a, b), key=lambda p: len(p.all_words))
    return bool(short.core) and short.all_words <= long.all_words and long.core == short.core


def same_place(a: Place, b: Place, headline: Optional[str] = None) -> bool:
    """Whether two finds are one restaurant.

    `headline` is given when the article both came from is a headline and
    nothing more."""
    if not a.key or not b.key or _elsewhere(a, b):
        return False
    one_article = bool(a.link) and a.link == b.link
    if not one_article and any(p.branch and not (q.neighborhood or q.borough) for p, q in ((a, b), (b, a))):
        # One of them is a particular branch, and nothing says which the other is.
        return False
    if a.key == b.key or (a.spelling and a.spelling == b.spelling):
        return True

    if one_article:
        shared = a.core & b.core
        if headline is not None and shared:
            # One headline using the word once can only have meant one place,
            # however the model worded it that day.
            used = words(headline)
            if any(used.count(word) == 1 for word in shared):
                return True
        if _only_adds_ordinary_words(a, b):
            return True
        return (
            min(len(a.key), len(b.key)) >= 6
            and SequenceMatcher(None, a.key, b.key).ratio() >= _SPELLING_MATCH
        )

    if a.neighborhood is None or a.neighborhood != b.neighborhood:
        return False
    if a.opening_date is None or b.opening_date is None:
        return False
    if abs((a.opening_date - b.opening_date).days) > MAX_DAYS_APART:
        return False
    # "Marquez's wine bar" is something Marquez opened, not Marquez. "Hal's
    # Diner" and "Hal's" are one sign.
    if any(p.owner == q.key and not q.possessive for p, q in ((a, b), (b, a))):
        return False
    return _only_adds_ordinary_words(a, b)


@dataclass
class PlaceIndex:
    """The places already held, found by any word that could match."""

    _by_word: Dict[str, List[Place]] = field(default_factory=dict)

    @classmethod
    def of(cls, rows: Iterable[Any]) -> "PlaceIndex":
        index = cls()
        for row in rows:
            index.add(row)
        return index

    def add(self, row: Any) -> None:
        held = place_of(row)
        for word in held.core | {held.key, held.spelling}:
            self._by_word.setdefault(word, []).append(held)

    def find(self, wanted: Place, headline: Optional[str] = None) -> List[Any]:
        """Every row that is this place. One the owner dismissed comes first,
        so his no holds for every wording; then the most mentioned."""
        found: Dict[int, Any] = {}
        for word in wanted.core | {wanted.key, wanted.spelling}:
            for held in self._by_word.get(word, ()):
                if same_place(wanted, held, headline):
                    found[id(held.row)] = held.row
        return sorted(
            found.values(), key=lambda row: (row.status != "dismissed", -(row.times_seen or 0))
        )
