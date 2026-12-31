"""Does every `module.attr` reference name something that exists?

Python resolves attributes at call time, so a wrong name on an imported module
is invisible until that exact line runs. If the only caller is production, the
first thing to notice is production.

That is not hypothetical. `apps/city/city.py` called
`corebudget.allow(name, feature="city")`. `allow` is a method on the Budget
class; the module's entry point is `within_budget`. Every skint search since
that source shipped raised AttributeError, the fetcher's except turned it into
"0 events", and the health endpoint reported a source that had never returned
anything. Three days, and the fix was one word.

Coverage would have shown `_skint_extract` as an unexecuted function, and did.
This is the cheaper check: it needs no test to run the line, only for the name
to be resolvable.
"""

from __future__ import annotations

import ast
import importlib
import os
import pathlib
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]

# Where the sections' own modules live, so `import city` and `import app.main`
# resolve the way they do inside the container.
ROOTS = [REPO, REPO / "apps" / "city", REPO / "apps" / "dining", REPO / "apps" / "kitchen"]

# Trees whose attribute references are checked. Tests are excluded: they reach
# into modules deliberately and monkeypatch names that do not exist yet.
TREES = [REPO / "core", REPO / "server", *sorted((REPO / "apps" / "city").glob("*.py")),
         REPO / "apps" / "dining" / "app", REPO / "apps" / "kitchen" / "kitchen"]

SKIP_DIRS = {".venv", "node_modules", "__pycache__", "tests", "pytests", "scripts"}


def _python_files():
    for tree in TREES:
        if tree.is_file():
            yield tree
            continue
        for dirpath, dirnames, filenames in os.walk(tree):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in filenames:
                if name.endswith(".py"):
                    yield pathlib.Path(dirpath) / name


def _module_aliases(tree: ast.AST) -> dict:
    """Local name -> dotted module path, for both import spellings."""
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.asname:
                    # `import a.b as c` binds `c` to a.b itself.
                    aliases[a.asname] = a.name
                else:
                    # `import a.b` binds `a` — the *top-level* package, not the
                    # submodule. Recording it as `a.b` made the check ask
                    # whether `a.b` has an attribute named `b`, which it does
                    # not, so every dotted import read as a broken reference.
                    top = a.name.split(".")[0]
                    aliases[top] = top
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for a in node.names:
                aliases[a.asname or a.name] = "%s.%s" % (node.module, a.name)
    return aliases


@pytest.fixture(scope="module", autouse=True)
def _importable():
    for root in ROOTS:
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))


def _unresolved(tree: ast.AST, path: str) -> list:
    """Every `module.attr` in `tree` that its module does not actually define.

    Split out from the repo-wide test so the check itself can be run over source
    written for the purpose — otherwise the only thing under test is "the repo
    happens to be clean today", and a guard that silently stops guarding is
    worse than none.
    """
    problems = []
    aliases = _module_aliases(tree)
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)):
            continue
        dotted = aliases.get(node.value.id)
        if not dotted:
            continue
        try:
            module = importlib.import_module(dotted)
        except Exception:
            # The name is a class, a constant or something unimportable — not a
            # module, so there is nothing here to check.
            continue
        if hasattr(module, node.attr):
            continue
        # `import a.b` binds `a`, and importing `a` on its own does not give it
        # a `b` attribute — the submodule import is what sets it. So before
        # calling this a missing name, try importing the submodule the source
        # would have imported. `import urllib.parse` then
        # `urllib.parse.parse_qs(...)` is correct code, and the first version of
        # this guard called it broken, which is the fastest way to get a guard
        # switched off.
        try:
            importlib.import_module("%s.%s" % (dotted, node.attr))
            continue
        except Exception:
            pass
        problems.append("%s:%d  %s.%s — %s has no %r" % (
            path, node.lineno, node.value.id, node.attr, dotted, node.attr))
    return problems


def test_every_module_attribute_reference_resolves():
    problems = []
    for path in _python_files():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        problems.extend(_unresolved(tree, str(path.relative_to(REPO))))

    assert problems == [], (
        "these name something their module does not define, and will raise "
        "AttributeError the first time the line runs:\n  " + "\n  ".join(problems))


class TestTheCheckItself:
    """Run the scan over source written for the purpose, so both answers are
    exercised rather than only "the repo happens to be clean right now"."""

    def test_it_names_an_attribute_the_module_does_not_have(self):
        tree = ast.parse("import json\njson.load_from_nowhere(x)\n")
        problems = _unresolved(tree, "synthetic.py")
        assert len(problems) == 1
        assert "load_from_nowhere" in problems[0]

    def test_it_accepts_one_the_module_does_have(self):
        tree = ast.parse("import json\njson.loads(x)\n")
        assert _unresolved(tree, "synthetic.py") == []

    def test_a_submodule_import_is_not_a_missing_name(self):
        """`import a.b` binds `a`, and importing `a` alone does not give it a
        `b` attribute — the submodule import is what sets it. Correct code that
        the first version of this guard called broken, which is the fastest way
        to get a guard switched off.

        `xml.sax` rather than `urllib.parse`: pytest imports the latter long
        before this runs, so `urllib` already carries the attribute and the test
        would pass with or without the fix.
        """
        tree = ast.parse("import xml.sax\nxml.sax.parseString(x)\n")
        assert _unresolved(tree, "synthetic.py") == []

    def test_a_bound_name_that_is_not_a_module_is_left_alone(self):
        """`from x import Thing` then `Thing.method()` — a class, not a module.
        There is nothing here this check can say anything about."""
        tree = ast.parse("from decimal import Decimal\nDecimal.from_float(1.0)\n")
        assert _unresolved(tree, "synthetic.py") == []


def test_the_check_reaches_the_files_it_claims_to():
    # A check that silently scans nothing passes forever. This is the guard on
    # the guard: the trees above must actually resolve to Python.
    files = list(_python_files())
    assert len(files) > 40, "only found %d files to check" % len(files)
    names = {f.name for f in files}
    for expected in ("city.py", "budget.py", "llm.py", "main.py"):
        assert expected in names, "%s was not scanned" % expected


def test_no_function_accepts_an_argument_it_never_reads():
    """A parameter the body never reads is a promise the function does not keep.

    Same family as the AttributeError above, and quieter: that one raised, this
    one returns a wrong answer. `search_events_free` accepted `categories`,
    `free_only`, `paid_only`, `indoor_only`, `outdoor_only`, `zip_codes` and
    `time_of_day` — each defaulted, each read out of the request body by the
    route and passed in — and read none of them. Filtering had moved to the
    browser and the signature kept the shape of the old design, so `free_only=True`
    returned every paid event with nothing raised anywhere.

    Underscore a parameter to say the signature is imposed from outside — a
    listener or a framework callback that must accept an argument it has no use
    for. That is a different statement from forgetting to apply a filter, and
    writing it down is the point.
    """
    problems = []
    for path in _python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            a = node.args
            params = [p.arg for p in a.posonlyargs + a.args + a.kwonlyargs]
            # A name counts as read if it is loaded anywhere in the body, or is
            # the owner of an attribute access — `request.json()` reads `request`.
            read = {n.id for n in ast.walk(node)
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
            read |= {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
            for p in params:
                if p in ("self", "cls") or p.startswith("_"):
                    continue
                if p not in read:
                    problems.append("%s:%d  %s(%s) never reads %r" % (
                        path.relative_to(REPO), node.lineno, node.name,
                        ", ".join(params), p))

    assert problems == [], (
        "accepted and ignored — apply it, drop it, or underscore it to say the "
        "signature is imposed from outside:\n  " + "\n  ".join(problems))
