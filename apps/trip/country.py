"""What a country says of a trip to it: the language people speak, whether to read temperatures in
Celsius, the number to ring in an emergency and the plug in the wall (the owner, 2026-11-12: "add
language and anything else helpful").

A small table of the countries a trip is likely to go to, keyed by ISO 3166 alpha-2. A country not in it
answers nothing: every value is a default for a trip that has not set its own, never a fact the app
claims about a place it does not know. Where police, ambulance and fire have a number each, all three are
said: the police's alone was shown as the number for everything (review, Dec 24). Sources: ITU and
Wikipedia's "List of emergency telephone numbers" (read 2026-12-27); IEC's "World Plugs"
(iec.ch/world-plugs) for plug types, voltage and frequency.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

# language (the English name, as outside.py/config.HOURS_WORDS use), emergency number (or police/ambulance/fire), plug types, volts, hertz
_ROWS = """
MX Spanish 911 A,B 127 60
US English 911 A,B 120 60
CA English 911 A,B 120 60
GB English 999 G 230 50
IE English 112 G 230 50
FR French 112 C,E 230 50
DE German 112 C,F 230 50
ES Spanish 112 C,F 230 50
IT Italian 112 C,F,L 230 50
PT Portuguese 112 C,F 230 50
NL Dutch 112 C,F 230 50
BE Dutch 112 C,E 230 50
AT German 112 C,F 230 50
CH German 112 C,J 230 50
GR Greek 112 C,F 230 50
NO Norwegian 112/113/110 C,F 230 50
SE Swedish 112 C,F 230 50
DK Danish 112 C,E,F,K 230 50
FI Finnish 112 C,F 230 50
IS Icelandic 112 C,F 230 50
PL Polish 112 C,E 230 50
CZ Czech 112 C,E 230 50
HU Hungarian 112 C,F 230 50
HR Croatian 112 C,F 230 50
BG Bulgarian 112 C,F 230 50
TR Turkish 112 C,F 230 50
JP Japanese 110/119/119 A,B 100 50/60
KR Korean 112/119/119 C,F 220 60
CN Chinese 110/120/119 A,C,I 220 50
TW Chinese 110/119/119 A,B 110 60
HK Chinese 999 G 220 50
SG English 999/995/995 G 230 50
TH Thai 191/1669/199 A,B,C,F,O 220 50
VN Vietnamese 113/115/114 A,C,D 220 50
ID Indonesian 112 C,F 230 50
PH Filipino 911 A,B,C 220 60
MY Malay 999 G 240 50
IN Hindi 112 C,D,M 230 50
AE Arabic 999/998/997 C,D,G 230 50
IL Hebrew 100/101/102 C,H 230 50
EG Arabic 122/123/180 C,F 220 50
MA Arabic 19/15/15 C,E 220 50
ZA English 112 C,M,N 230 50
KE English 999 G 240 50
AU English 000 I 230 50
NZ English 111 I 230 50
BR Portuguese 190/192/193 C,N 127/220 60
AR Spanish 911 C,I 220 50
CL Spanish 133/131/132 C,L 220 50
CO Spanish 123 A,B 110 60
PE Spanish 105/106/116 A,C 220 60
CR Spanish 911 A,B 120 60
""".strip().splitlines()

# Countries that read temperature in Fahrenheit and distance in miles.
_IMPERIAL = {"US", "LR", "MM", "BS", "BZ", "KY", "PW"}

TABLE: Dict[str, Dict[str, Any]] = {}
for _line in _ROWS:
    _code, _lang, _emergency, _plugs, _volts, _hertz = _line.split()
    TABLE[_code] = {"language": _lang, "emergency": _emergency, "plugs": _plugs.split(","),
                    "volts": _volts, "hertz": _hertz}


def _entry(country: Optional[str]) -> Dict[str, Any]:
    return TABLE.get((country or "").strip().upper(), {})


def language_of(country: Optional[str]) -> Optional[str]:
    return _entry(country).get("language")


def units_of(country: Optional[str]) -> str:
    """`imperial` for the few countries that use miles and Fahrenheit, else `metric`."""
    return "imperial" if (country or "").strip().upper() in _IMPERIAL else "metric"


def emergency_of(country: Optional[str]) -> Optional[str]:
    """"112", or "Police 110, ambulance 120, fire 119" where each has its own."""
    numbers = (_entry(country).get("emergency") or "").split("/")
    if len(numbers) == 1:
        return numbers[0] or None
    police, ambulance, fire = numbers
    if ambulance == fire:
        return "Police {}, ambulance and fire {}".format(police, fire)
    return "Police {}, ambulance {}, fire {}".format(police, ambulance, fire)


def plug_of(country: Optional[str]) -> Optional[Dict[str, Any]]:
    """`{types: ['C', 'F'], volts: '230', hertz: '50'}` or None for a country not in the table."""
    found = _entry(country)
    if not found:
        return None
    return {"types": list(found["plugs"]), "volts": found["volts"], "hertz": found["hertz"]}


def speaks(language: Optional[str], name: str) -> bool:
    """Whether a trip's language is `name` (case-insensitive; a BCP-47 tag such as `es-MX` counts for Spanish)."""
    if not language:
        return False
    low = language.strip().lower()
    wanted = name.lower()
    codes = {"spanish": "es", "french": "fr", "german": "de", "italian": "it", "portuguese": "pt"}
    return low == wanted or low.split("-")[0] == codes.get(wanted, "\0")
