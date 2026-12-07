#!/usr/bin/env python3
"""Refuse a commit that carries a value from the maintainer's private deny list.

The repository is public (Dec 7, 2026), so every commit, commit message and file
can be read by anyone. Real names, money figures, addresses, booking codes and
account or page IDs reached the old private repository's history through ordinary
work: a test copied a real rent, a log quoted a real account. This check is the
guard against that, run by the git hooks:

    privacy-check.py --staged          the lines a commit adds, and its file names (pre-commit)
    privacy-check.py --message FILE    a commit message (commit-msg)
    privacy-check.py --tree            every tracked file, for an audit by hand

The deny list is never in the repository. It is read from $SUPERAPP_DENYLIST, or
~/.config/superapp/denylist.txt. One entry a line; blank lines and lines starting
with `#` are skipped. An entry is matched case-insensitively, as a whole word when
it starts and ends with a letter or digit; `re:` starts a regular expression
instead. Without a list (a contributor's machine) the check says so and passes.

A hit names the file, the line and the entry's line number in the list, never the
value, so the output is safe to paste.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

DEFAULT_LIST = Path.home() / ".config" / "superapp" / "denylist.txt"


def list_path() -> Path:
    return Path(os.environ.get("SUPERAPP_DENYLIST") or DEFAULT_LIST)


def load(path: Path) -> List[Tuple[int, re.Pattern]]:
    """(line number in the list, compiled pattern) for every entry."""
    rules = []
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        entry = raw.strip()
        if not entry or entry.startswith("#"):
            continue
        if entry.startswith("re:"):
            pattern = entry[3:]
        else:
            pattern = re.escape(entry)
            if entry[0].isalnum():
                pattern = r"(?<![A-Za-z0-9])" + pattern
            if entry[-1].isalnum():
                pattern = pattern + r"(?![A-Za-z0-9])"
        rules.append((n, re.compile(pattern, re.IGNORECASE)))
    return rules


def scan(rules, lines: Iterable[Tuple[str, int, str]]) -> List[str]:
    """`where:line: deny-list entry N` for each line that matches an entry."""
    hits = []
    for where, line_no, text in lines:
        for n, rule in rules:
            if rule.search(text):
                hits.append("{}:{}: deny-list entry {}".format(where, line_no, n))
    return hits


def _git(*args: str) -> str:
    out = subprocess.run(["git", *args], capture_output=True, check=True).stdout
    return out.decode("utf-8", errors="replace")


def staged_lines() -> Iterable[Tuple[str, int, str]]:
    """Every line the staged change adds, and every staged file's path.

    Binary files are skipped, as in tree mode: git prints one
    "Binary files ... differ" line for them instead of their bytes."""
    for name in _git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split("\0"):
        if name:
            yield ("(file name)", 0, name)
    where, line_no = "", 0
    diff = _git("diff", "--cached", "--unified=0", "--no-color", "--no-ext-diff", "--diff-filter=ACMR")
    for line in diff.splitlines():
        if line.startswith("+++ "):
            where = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            line_no = int(m.group(1)) if m else 0
        elif line.startswith("+"):
            yield (where, line_no, line[1:])
            line_no += 1


def message_lines(path: str) -> Iterable[Tuple[str, int, str]]:
    for n, line in enumerate(Path(path).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.startswith("#"):
            yield ("(commit message)", n, line)


def tree_lines() -> Iterable[Tuple[str, int, str]]:
    for name in _git("ls-files", "-z").split("\0"):
        if not name:
            continue
        yield ("(file name)", 0, name)
        try:
            data = Path(name).read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue  # binary
        for n, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
            yield (name, n, line)


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    path = list_path()
    if not path.is_file():
        print("privacy-check: no deny list at {} (set SUPERAPP_DENYLIST); skipped".format(path), file=sys.stderr)
        return 0
    rules = load(path)
    if args[:1] == ["--staged"]:
        lines = staged_lines()
    elif args[:1] == ["--message"] and len(args) == 2:
        lines = message_lines(args[1])
    elif args[:1] == ["--tree"]:
        lines = tree_lines()
    else:
        print(__doc__, file=sys.stderr)
        return 2
    hits = scan(rules, lines)
    if hits:
        print("privacy-check: blocked. These carry a value from your private deny list ({}):".format(path),
              file=sys.stderr)
        for hit in hits[:50]:
            print("    " + hit, file=sys.stderr)
        if len(hits) > 50:
            print("    ... and {} more".format(len(hits) - 50), file=sys.stderr)
        print("privacy-check: replace them with made-up values. The repository is public.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
