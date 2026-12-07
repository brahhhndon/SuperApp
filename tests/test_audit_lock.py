"""scripts/audit-lock.py: OSV over requirements.lock (review Nov 20). No network here: the parsing and the
verdicts are tested on fixtures, and the request is stubbed."""

from __future__ import annotations

import datetime
import importlib.util
import pathlib
import shutil
import subprocess
import urllib.error

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("audit_lock", ROOT / "scripts" / "audit-lock.py")
audit_lock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit_lock)


def test_reads_every_pin_and_skips_hashes_and_comments():
    text = ("# header\nfastapi==0.165.0 \\\n    --hash=sha256:aa \\\n    # via -r requirements.txt\n"
            "Pydantic_Core==2.41.5 ; python_version >= '3.10' \\\n    --hash=sha256:bb\n")
    assert audit_lock.pins(text) == [("fastapi", "0.165.0"), ("pydantic_core", "2.41.5")]


def test_the_real_lock_has_its_packages():
    assert len(audit_lock.pins((ROOT / "requirements.lock").read_text())) >= 80


def test_fixed_in_reads_this_packages_range_only():
    vuln = {"affected": [
        {"package": {"name": "other"}, "ranges": [{"events": [{"introduced": "0"}, {"fixed": "9"}]}]},
        {"package": {"name": "pypdf"}, "ranges": [{"events": [{"introduced": "0"}, {"fixed": "7.1.1"}]}]}]}
    assert audit_lock.fixed_in(vuln, "pypdf") == "7.1.1"
    assert audit_lock.fixed_in(vuln, "absent") == ""


def test_an_advisory_fails_and_soft_does_not(monkeypatch, capsys):
    monkeypatch.setattr(audit_lock, "audit", lambda pkgs: [("pypdf", "6.0", "GHSA-x", "a bug", "7.1.1")])
    assert audit_lock.main([]) == 1
    assert "pypdf==6.0  GHSA-x" in capsys.readouterr().out
    assert audit_lock.main(["--soft"]) == 0


def test_clean_passes(monkeypatch):
    monkeypatch.setattr(audit_lock, "audit", lambda pkgs: [])
    assert audit_lock.main([]) == 0


TODAY = datetime.date(2026, 11, 21)


@pytest.fixture
def no_allowlist(monkeypatch, tmp_path):
    monkeypatch.setattr(audit_lock, "ALLOW", tmp_path / "audit-allow.txt")
    return tmp_path / "audit-allow.txt"


def _osv(monkeypatch, batch, detail):
    """Stand-ins for the two requests: each is a value to answer with, or an exception to raise."""
    def answer(value):
        if isinstance(value, Exception):
            raise value
        return value
    monkeypatch.setattr(audit_lock, "_post", lambda url, body: answer(batch))
    monkeypatch.setattr(audit_lock, "_get", lambda url: answer(detail))


def test_no_answer_from_osv_is_its_own_code_not_clean(monkeypatch, no_allowlist):
    _osv(monkeypatch, urllib.error.URLError("no route"), {})
    assert audit_lock.main([], today=TODAY) == 3
    assert audit_lock.main(["--soft"], today=TODAY) == 0


def test_an_advisory_whose_detail_fetch_fails_still_blocks(monkeypatch, no_allowlist, capsys):
    # The batch named an advisory, then the detail GET answered 503: this returned 2, and pre-push went on.
    monkeypatch.setattr(audit_lock, "pins", lambda text: [("pypdf", "6.0")])
    _osv(monkeypatch, {"results": [{"vulns": [{"id": "GHSA-real"}]}]},
         urllib.error.HTTPError("u", 503, "busy", {}, None))
    assert audit_lock.main([], today=TODAY) == 1
    out = capsys.readouterr().out
    assert "pypdf==6.0  GHSA-real" in out and "did not send the detail" in out


def test_a_lock_with_no_pins_fails_and_says_so(monkeypatch, no_allowlist, tmp_path, capsys):
    lock = tmp_path / "requirements.lock"
    lock.write_text("# nothing pinned\n")
    monkeypatch.setattr(audit_lock, "LOCK", lock)
    assert audit_lock.main([], today=TODAY) == 1
    assert "no pins found" in capsys.readouterr().err


def test_a_missing_lock_fails_and_says_so(monkeypatch, no_allowlist, tmp_path, capsys):
    monkeypatch.setattr(audit_lock, "LOCK", tmp_path / "requirements.lock")
    assert audit_lock.main([], today=TODAY) == 1
    assert "requirements.lock is missing" in capsys.readouterr().err


def test_an_accepted_advisory_is_skipped_and_named(monkeypatch, no_allowlist, capsys):
    no_allowlist.write_text("# reviewed\nGHSA-x  no fix released; the affected call is never made  2026-12-31\n")
    monkeypatch.setattr(audit_lock, "audit", lambda pkgs: [("pypdf", "6.0", "GHSA-x", "a bug", "")])
    assert audit_lock.main([], today=TODAY) == 0
    assert "accepted pypdf==6.0  GHSA-x" in capsys.readouterr().out


def test_an_accepted_id_does_not_hide_another(monkeypatch, no_allowlist):
    no_allowlist.write_text("GHSA-x  reviewed  2026-12-31\n")
    monkeypatch.setattr(audit_lock, "audit", lambda pkgs: [("pypdf", "6.0", "GHSA-x", "", ""),
                                                           ("pypdf", "6.0", "GHSA-y", "", "")])
    assert audit_lock.main([], today=TODAY) == 1


def test_an_entry_holds_through_its_review_date_and_fails_the_day_after(monkeypatch, no_allowlist, capsys):
    no_allowlist.write_text("GHSA-x  reviewed  2026-11-21\n")
    monkeypatch.setattr(audit_lock, "audit", lambda pkgs: [])
    assert audit_lock.main([], today=TODAY) == 0
    # Expired fails even when the advisory is gone and even offline: the list must be looked at again.
    assert audit_lock.main([], today=TODAY + datetime.timedelta(days=1)) == 1
    assert "accepted until 2026-11-21" in capsys.readouterr().err


@pytest.mark.parametrize("line", ["GHSA-x  2026-12-31", "GHSA-x no date at all", "GHSA-x  reason  2026-13-45"])
def test_an_entry_without_a_reason_and_a_date_fails(monkeypatch, no_allowlist, line):
    no_allowlist.write_text(line + "\n")
    monkeypatch.setattr(audit_lock, "audit", lambda pkgs: [])
    assert audit_lock.main([], today=TODAY) == 1


def test_the_checked_in_allowlist_reads_clean_today():
    allowed, problems = audit_lock.allowlist(audit_lock.ALLOW.read_text(), datetime.date.today())
    assert problems == []


@pytest.mark.skipif(shutil.which("python3") is None, reason="no python3 on PATH")
def test_the_script_loads_on_the_hooks_python():
    # pre-push runs `python3 -I scripts/audit-lock.py` with whatever python3 is first on PATH (3.9 on the
    # Macs), not the venv: the script must stay importable there.
    code = "import runpy; m = runpy.run_path({!r}); print(len(m['pins'](open({!r}).read())))".format(
        str(ROOT / "scripts" / "audit-lock.py"), str(ROOT / "requirements.lock"))
    run = subprocess.run([shutil.which("python3"), "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0 and int(run.stdout.strip()) >= 80, run.stderr
