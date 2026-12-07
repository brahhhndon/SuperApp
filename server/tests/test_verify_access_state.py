"""verify-deploy.sh says whether the gate is enforcing and how many partner addresses are set, and
fails when partner addresses are set while shadow mode is on (second review, R2-8). Counts only: no
address is ever printed."""

from __future__ import annotations

import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "verify-deploy.sh"


def _run(partners: str, shadow: str, mapped: str = "mapped"):
    """Source just the `access_state` function and the helpers it needs, and call it."""
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("access_state()")
    end = text.index("\n}\n", start) + 3
    helpers = ('FAIL=0\nsay()  { printf "  %-6s %-34s %s\\n" "$1" "$2" "${3:-}"; }\n'
               'bad()  { FAIL=1; say "FAIL" "$@"; }\nwarn() { say "warn" "$@"; }\n')
    program = helpers + text[start:end] + '\naccess_state "{}" "{}" "{}"\necho "FAIL=$FAIL"\n'.format(partners, shadow, mapped)
    out = subprocess.run(["bash", "-c", program], capture_output=True, text=True, timeout=20)
    return out.stdout, out.returncode


def test_an_earlier_failure_does_not_hide_the_partner_count():
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("access_state()")
    end = text.index("\n}\n", start) + 3
    helpers = ('FAIL=1\nsay()  { printf "  %-6s %-34s %s\\n" "$1" "$2" "${3:-}"; }\n'
               'bad()  { FAIL=1; say "FAIL" "$@"; }\nwarn() { say "warn" "$@"; }\n')
    out = subprocess.run(["bash", "-c", helpers + text[start:end] + '\naccess_state "1" "false"\n'],
                         capture_output=True, text=True, timeout=20).stdout
    assert "1 partner address" in out


def test_the_function_is_in_the_script():
    assert "access_state()" in SCRIPT.read_text(encoding="utf-8")


def test_enforcing_with_a_partner_is_ok_and_counts_only():
    out, _ = _run("1", "false")
    assert "ENFORCING" in out and "1 partner address" in out and "FAIL=0" in out
    assert "@" not in out


def test_enforcing_with_no_partner_says_only_you_can_sign_in():
    out, _ = _run("0", "false")
    assert "ENFORCING" in out and "FAIL=0" in out and "only you" in out


def test_shadow_with_no_partner_is_fine_but_says_nothing_is_refused():
    out, _ = _run("0", "true")
    assert "SHADOW" in out and "FAIL=0" in out


@pytest.mark.parametrize("shadow", ["true", "1", "yes", "on", "TRUE"])
def test_a_partner_address_with_shadow_mode_on_fails(shadow):
    out, _ = _run("2", shadow)
    assert "FAIL=1" in out and "ACCESS_SHADOW_MODE=false" in out


@pytest.mark.parametrize("shadow", ["false", "0", "no", "off", ""])
def test_anything_else_is_enforcing(shadow):
    # An unset ACCESS_SHADOW_MODE is shadow (the app's default is "true"); the probe passes "true" for that.
    out, _ = _run("1", shadow)
    assert "ENFORCING" in out and "FAIL=0" in out


def test_a_partner_address_with_no_notion_id_for_her_fails():
    out, _ = _run("1", "false", "unmapped")
    assert "FAIL=1" in out and "ATTRIBUTION_NOTION_USERS" in out


def test_no_partner_needs_no_notion_id():
    out, _ = _run("0", "false", "unmapped")
    assert "FAIL=0" in out
