"""Date Night's search in words reads cuisines with the server's own words.

web/src/sections/dining/find.js keeps a copy of taste.FAMILIES (the image
ships only the built frontend), so typing "sushi" finds what the server filed
as Japanese. A word added on one side only would be understood in one place
and not the other.
"""

from __future__ import annotations

import pathlib
import re

from app.services import taste

FIND_JS = pathlib.Path(__file__).resolve().parents[3] / "web" / "src" / "sections" / "dining" / "find.js"


def test_the_cuisine_words_match_the_servers():
    text = FIND_JS.read_text(encoding="utf-8")
    block = re.search(r"FAMILY_WORDS = \{(.*?)\n\};", text, re.S).group(1)
    js = {name: re.findall(r"'([^']+)'", words) for name, words in re.findall(r"'([^']+)': \[([^\]]*)\]", block)}
    server = {name: [w for w in words if w != name.lower()] for name, words in taste.FAMILIES}
    assert js == server
