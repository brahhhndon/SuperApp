"""The one piece of judgment worth pinning in scripts/cleanup_discoveries.py:
the deterministic pass reuses the pipeline's own rule functions rather than
reimplementing them, and dry-run must never write anything.
"""

import importlib.util
import os
import sys
from datetime import timedelta

from sqlalchemy import select

_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "cleanup_discoveries.py"
)
_spec = importlib.util.spec_from_file_location("cleanup_discoveries", _PATH)
cleanup_discoveries = importlib.util.module_from_spec(_spec)
sys.modules["cleanup_discoveries"] = cleanup_discoveries
_spec.loader.exec_module(cleanup_discoveries)

from app.models import Discovery  # noqa: E402
from app.services.booking_window import now_local  # noqa: E402


def _row(db, **overrides):
    defaults = dict(
        name="Test Spot", normalized_name="test spot " + str(id(overrides)),
        priority_tier="greenpoint", status="new",
    )
    defaults.update(overrides)
    row = Discovery(**defaults)
    db.add(row)
    db.commit()
    return row


def test_dry_run_reports_but_never_writes(db, capsys):
    row = _row(db, name="unnamed", normalized_name="unnamed-dry")

    cleanup_discoveries._deterministic_pass([row], apply_changes=False)

    assert "DISMISS" in capsys.readouterr().out
    assert row.status == "new"  # unchanged — dry run


def test_apply_dismisses_a_placeholder_name(db):
    row = _row(db, name="unnamed Midtown steakhouses", normalized_name="unnamed-apply")

    cleanup_discoveries._deterministic_pass([row], apply_changes=True)

    assert row.status == "dismissed"


def test_apply_snoozes_a_known_far_future_opening(db):
    far_future = now_local().date() + timedelta(days=500)
    row = _row(db, name="Carina", normalized_name="carina-cleanup", opening_date=far_future)

    cleanup_discoveries._deterministic_pass([row], apply_changes=True)

    assert row.is_active is False
    assert row.status == "new"  # snoozed, not dismissed — still reviewable later


def test_a_real_name_with_a_near_term_date_is_left_alone(db):
    soon = now_local().date() + timedelta(days=5)
    row = _row(db, name="Oberon", normalized_name="oberon-cleanup", opening_date=soon)

    cleanup_discoveries._deterministic_pass([row], apply_changes=True)

    assert row.status == "new"
    assert row.is_active is True


def test_recheck_prompt_includes_stored_fields_and_the_verdict_contract():
    row = Discovery(
        name="Carina", normalized_name="carina-prompt", priority_tier="greenpoint", status="new",
        neighborhood="Greenpoint", borough="Brooklyn", cuisine="Italian",
        summary="Signs lease along the Greenpoint waterfront.", source_name="Lendlease",
    )
    prompt = cleanup_discoveries._build_recheck_prompt([row])

    assert "Carina" in prompt
    assert "Signs lease along the Greenpoint waterfront." in prompt
    assert "Lendlease" in prompt
    assert '"remove"' in prompt
    assert '"premature"' in prompt


def test_active_rows_excludes_dismissed_and_currently_snoozed(db):
    active = _row(db, name="Active", normalized_name="active-rows")
    dismissed = _row(db, name="Dismissed", normalized_name="dismissed-rows", status="dismissed")
    snoozed = _row(
        db, name="Snoozed", normalized_name="snoozed-rows",
        snoozed_until=now_local() + timedelta(days=30),
    )

    result = cleanup_discoveries._active_rows(db)

    names = {row.name for row in result}
    assert "Active" in names
    assert "Dismissed" not in names
    assert "Snoozed" not in names
