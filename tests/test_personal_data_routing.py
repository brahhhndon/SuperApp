"""Personal data never reaches a free-tier model (docs/specs/ai.md: "The
router refuses to send Career, voice or /now content to a free-tier model").

There is no runtime router to ask; the rule is that the modules that handle
personal data call `core.llm.call_personal` (Claude only, no fallback) and
nothing else that sends a prompt. This reads their source and fails on any
reference to a free-tier call, so a future edit that reaches for the ladder
"just for this one" is refused at the test, not found in a log.

Personal, per ai.md and CLAUDE.md: Career (records, writing, tailoring),
captures (voice is dictated into the same field), and the short version of a
note (notes carry confirmation numbers, names, addresses).
"""

from __future__ import annotations

import ast
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

PERSONAL = sorted(
    [p for p in (ROOT / "apps" / "career").glob("*.py")]
    + [ROOT / "server" / "capture.py", ROOT / "apps" / "trip" / "gist.py"]
    # Money: purchases are personal, and sorting is the one module that asks a model.
    + [p for p in (ROOT / "apps" / "money").glob("*.py")]
    # Mail: the owner's confirmation emails (core/mail.py) and what is read from them.
    + [ROOT / "core" / "mail.py", ROOT / "core" / "mail_extract.py", ROOT / "server" / "mail_nights.py",
       ROOT / "server" / "mail_api.py"]
)

# Every way core.llm sends a prompt to something other than Claude.
FREE = {
    "call_free_provider", "call_model", "call_gemini", "call_gemini_vision", "call_groq", "call_cerebras",
    "call_mistral", "call_cloudflare", "call_openrouter", "call_nvidia", "call_opencode", "call_ollama", "embed",
    "next_unused_provider",
}


def _names(path: pathlib.Path):
    """Every name and attribute the module's code uses (not its comments)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            yield node.attr, node.lineno
        elif isinstance(node, ast.Name):
            yield node.id, node.lineno
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                yield alias.name, node.lineno


@pytest.mark.parametrize("path", PERSONAL, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_free_tier_call_in_a_personal_module(path):
    found = [(name, line) for name, line in _names(path) if name in FREE]
    assert found == [], "{} reaches a free tier: {}".format(path.relative_to(ROOT), found)


def test_the_modules_that_ask_a_model_ask_claude():
    # call_personal, or its content-block forms (call_personal_blocks, call_personal_cited).
    asking = [p for p in PERSONAL if any(name.startswith("call_personal") for name, _ in _names(p))]
    names = {str(p.relative_to(ROOT)) for p in asking}
    assert {"apps/career/writer.py", "apps/career/tailor.py", "server/capture.py", "apps/trip/gist.py",
            "apps/money/sorting.py", "core/mail.py"} <= names


def test_the_guard_sees_a_free_call():
    """The instrument itself: a module that calls the ladder is caught."""
    src = "from core import llm\n\ndef f(c):\n    return llm.call_free_provider('p', 10, c)\n"
    tree_names = {n.attr for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Attribute)}
    assert tree_names & FREE == {"call_free_provider"}
