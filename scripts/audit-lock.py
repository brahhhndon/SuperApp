"""Ask OSV about every package the image ships (requirements.lock), and fail on a known advisory.

Nothing else watched the lock (review Nov 20): Dependabot reads the range files, and about 80 of the lock's
pins are only in the lock, pulled in by something else. This sends name and version, nothing more, to
api.osv.dev, and prints each advisory with its id and the fixed version when OSV knows one.

    python3 scripts/audit-lock.py            the exit codes below
    python3 scripts/audit-lock.py --soft     never fail; print what was found

Exit codes (pre-push blocks on everything but 0 and 3):
    0  OSV answered and every advisory on a pinned version is accepted in scripts/audit-allow.txt
    1  an advisory, even one whose detail OSV then failed to send (the bare id is printed); an expired
       or malformed allowlist entry; a lock that is missing or has no pins
    3  OSV could not be asked at all (no network, an error before it answered), which is not clean

The allowlist (scripts/audit-allow.txt) holds one reviewed advisory per line: its id, why it is accepted,
and a review date (YYYY-MM-DD) that ends the line. From the day after that date the entry fails the run
until someone looks again. Exit 2 is not used: Python exits 2 itself when it can't open the script.
Standard library only, so it runs on any Python, including the hooks' before a virtualenv exists.
"""

from __future__ import annotations

import datetime
import json
import pathlib
import re
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
LOCK = ROOT / "requirements.lock"
ALLOW = ROOT / "scripts" / "audit-allow.txt"
BATCH = "https://api.osv.dev/v1/querybatch"
VULN = "https://api.osv.dev/v1/vulns/{}"
TIMEOUT = 20

CLEAN, FOUND, UNREACHABLE = 0, 1, 3
_NETWORK = (urllib.error.URLError, TimeoutError, OSError, ValueError)

# `name==1.2.3 \` at the start of a line; the hash lines that follow are skipped.
PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s\\;]+)")
# `GHSA-xxxx-xxxx-xxxx  why it is accepted  2026-12-31`
ALLOW_LINE = re.compile(r"^(\S+)\s+(\S.*?)\s+(\d{4}-\d{2}-\d{2})$")


class Unreachable(Exception):
    """OSV gave no answer at all, so nothing is known about the lock."""


def pins(text: str) -> list[tuple[str, str]]:
    found = []
    for line in text.splitlines():
        match = PIN.match(line)
        if match:
            found.append((match.group(1).lower(), match.group(2)))
    return found


def allowlist(text: str, today: datetime.date) -> tuple[dict[str, str], list[str]]:
    """({advisory id: reason} still in date, [problems]). An expired or unreadable line is a problem."""
    allowed, problems = {}, []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = ALLOW_LINE.match(line)
        try:
            until = datetime.date.fromisoformat(match.group(3)) if match else None
        except ValueError:
            until = None
        if until is None:
            problems.append("audit-allow.txt line {}: needs `<id>  <reason>  <YYYY-MM-DD>`: {}".format(number, line))
        elif until < today:
            problems.append("audit-allow.txt line {}: {} was accepted until {}; review it again "
                            "(fix it, or give it a new date and reason)".format(number, match.group(1), until))
        else:
            allowed[match.group(1)] = match.group(2)
    return allowed, problems


def _post(url: str, body: dict) -> dict:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.load(response)


def _get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
        return json.load(response)


def fixed_in(vuln: dict, name: str) -> str:
    """The first fixed version OSV lists for this package, or ''."""
    for affected in vuln.get("affected", []):
        if (affected.get("package") or {}).get("name", "").lower() != name:
            continue
        for rng in affected.get("ranges", []):
            for event in rng.get("events", []):
                if "fixed" in event:
                    return event["fixed"]
    return ""


def audit(packages: list[tuple[str, str]]) -> list[tuple[str, str, str, str, str]]:
    """(name, version, advisory id, summary, fixed) for each advisory on a pinned version.

    Raises Unreachable only when the batch query itself fails. Once OSV has named an advisory, a failed
    detail fetch still reports it, by id, so it can't be mistaken for "no network" (second review)."""
    queries = [{"package": {"name": n, "ecosystem": "PyPI"}, "version": v} for n, v in packages]
    try:
        results = _post(BATCH, {"queries": queries}).get("results", [])
    except _NETWORK as exc:
        raise Unreachable(str(exc)) from exc
    hits = []
    for (name, version), result in zip(packages, results):
        for vuln in result.get("vulns") or []:
            try:
                detail = _get(VULN.format(vuln["id"]))
            except _NETWORK as exc:
                hits.append((name, version, vuln["id"], "(OSV did not send the detail: {})".format(exc), ""))
                continue
            hits.append((name, version, vuln["id"], (detail.get("summary") or "").strip(), fixed_in(detail, name)))
    return hits


def main(argv: list[str], today: datetime.date | None = None) -> int:
    soft = "--soft" in argv
    today = today or datetime.date.today()

    def verdict(code: int) -> int:
        return CLEAN if soft else code

    if not LOCK.is_file():
        print("audit-lock: {} is missing; nothing was checked".format(LOCK.name), file=sys.stderr)
        return verdict(FOUND)
    packages = pins(LOCK.read_text(encoding="utf-8"))
    if not packages:
        print("audit-lock: no pins found in {}; nothing was checked".format(LOCK.name), file=sys.stderr)
        return verdict(FOUND)
    allowed, problems = allowlist(ALLOW.read_text(encoding="utf-8") if ALLOW.is_file() else "", today)
    if problems:
        for problem in problems:
            print("audit-lock: " + problem, file=sys.stderr)
        return verdict(FOUND)
    try:
        hits = audit(packages)
    except Unreachable as exc:
        print("audit-lock: could not ask OSV ({}); the lock was not checked".format(exc), file=sys.stderr)
        return verdict(UNREACHABLE)
    accepted = [hit for hit in hits if hit[2] in allowed]
    hits = [hit for hit in hits if hit[2] not in allowed]
    for name, version, vid, _summary, _fixed in accepted:
        print("audit-lock: accepted {}=={}  {}  ({})".format(name, version, vid, allowed[vid]))
    if not hits:
        print("audit-lock: {} pinned packages, no known advisories (OSV){}".format(
            len(packages), ", {} accepted in audit-allow.txt".format(len(accepted)) if accepted else ""))
        return CLEAN
    print("audit-lock: {} advisories in requirements.lock:".format(len(hits)))
    for name, version, vid, summary, fixed in hits:
        print("  {}=={}  {}  {}{}".format(name, version, vid, summary[:90],
                                          "  (fixed in {})".format(fixed) if fixed else ""))
    print("audit-lock: upgrade the pin, or, after review, accept the id in scripts/audit-allow.txt")
    return verdict(FOUND)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
