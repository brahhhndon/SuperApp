"""Antigravity's rule files (AGENTS.md and .agents/rules/) stay in step with Claude Code's.

The rules themselves live once, in CLAUDE.md, apps/kitchen/CLAUDE.md and .claude/rules/. Antigravity's files
only include them by path. Antigravity drops a broken rule silently, with no error: an include that points at a
moved file, a rules file without a valid trigger, or a glob it splits wrongly (its `globs` is one
comma-separated string, so a brace pattern like `*.{ts,tsx}` is cut apart at the commas). The agent then works
without the rules and nobody hears about it. These tests are how anyone hears.
"""

from __future__ import annotations

import os
import pathlib
import re

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
AGENT_RULES = ROOT / ".agents" / "rules"
CLAUDE_RULES = ROOT / ".claude" / "rules"
INCLUDE = re.compile(r"@\[[^\]]*\]\(([^)]+)\)")
TRIGGERS = {"always_on", "model_decision", "glob", "manual"}
# Antigravity's limit for one rule file after its includes are inlined.
MAX_BYTES = 24_000


def _split(path: pathlib.Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text
    head, body = text[4:].split("\n---\n", 1)
    return yaml.safe_load(head) or {}, body


def _expanded(path: pathlib.Path) -> str:
    """The rule as Antigravity sends it: each include replaced by the target's body, frontmatter stripped."""
    _, body = _split(path)

    def inline(match: re.Match) -> str:
        target = (path.parent / match.group(1)).resolve()
        assert target.is_file(), "{} includes {}, which does not exist".format(path.relative_to(ROOT), match.group(1))
        return _split(target)[1]

    return INCLUDE.sub(inline, body)


def _rule_files() -> list[pathlib.Path]:
    return sorted(AGENT_RULES.glob("*.md"))


def test_agents_md_inlines_claude_md():
    agents = ROOT / "AGENTS.md"
    assert INCLUDE.search(agents.read_text(encoding="utf-8")).group(1) == "CLAUDE.md"
    expanded = _expanded(agents)
    assert "## Standing constraints" in expanded
    assert len(expanded.encode()) < MAX_BYTES


def test_every_rule_file_has_a_valid_trigger_and_resolving_includes():
    assert _rule_files()
    for path in _rule_files():
        meta, _ = _split(path)
        assert meta.get("trigger") in TRIGGERS, "{} has no valid trigger".format(path.name)
        if meta["trigger"] == "glob":
            globs = meta.get("globs") or meta.get("glob")
            assert isinstance(globs, str) and globs.strip(), "{} needs a globs string".format(path.name)
            assert "{" not in globs, "{}: Antigravity splits globs on commas; list each pattern".format(path.name)
        if meta["trigger"] == "model_decision":
            assert meta.get("description")
        assert len(_expanded(path).encode()) < MAX_BYTES


def _brace_expand(pattern: str) -> set[str]:
    match = re.search(r"\{([^}]*)\}", pattern)
    if not match:
        return {pattern}
    return {pattern[:match.start()] + choice + pattern[match.end():] for choice in match.group(1).split(",")}


def test_each_claude_rule_has_an_antigravity_twin_on_the_same_paths():
    for claude_rule in sorted(CLAUDE_RULES.glob("*.md")):
        twin = AGENT_RULES / claude_rule.name
        assert twin.is_file(), "{} has no .agents/rules twin".format(claude_rule.name)
        assert "../../.claude/rules/{}".format(claude_rule.name) in twin.read_text(encoding="utf-8")
        claude_paths = set().union(*(_brace_expand(p) for p in _split(claude_rule)[0]["paths"]))
        agent_globs = {g.strip() for g in _split(twin)[0]["globs"].split(",")}
        assert agent_globs == claude_paths, claude_rule.name


def test_every_nested_claude_md_reaches_antigravity():
    """Antigravity loads no rule file below the folder it opens, so a CLAUDE.md in a subfolder needs a rule."""
    included = {(path.parent / m).resolve() for path in _rule_files()
                for m in INCLUDE.findall(path.read_text(encoding="utf-8"))}
    nested = []
    for folder, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in {"node_modules", ".git", "dist"} and not d.startswith(".venv")]
        if "CLAUDE.md" in files and pathlib.Path(folder) != ROOT:
            nested.append(pathlib.Path(folder) / "CLAUDE.md")
    assert nested
    for path in nested:
        assert path.resolve() in included, "{} is not included by any .agents/rules file".format(path.relative_to(ROOT))
