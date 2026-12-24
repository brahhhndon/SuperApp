"""Where a scan would actually buy something.

`prime_speed` needs MIN_SAMPLES observations before a tier can move, and every
scan is typed in by a person. `build_proposals` groups the scans table, so it
can only ever speak about restaurants that *already* have scans — which means a
starred restaurant with none is absent from the report entirely.

Those are the rows where a check is worth most. The first observation takes a
tier from "no idea" to "one datapoint", and nothing in the app was asking for
it: the panel showed the two restaurants sitting on one scan and said nothing
about the twenty sitting on zero.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.models import Restaurant, Scan
from app.services import prime_speed
from app.services.booking_window import today_local


def a_restaurant(db, name, starred=False):
    row = Restaurant(name=name, starred=starred)
    db.add(row)
    db.commit()
    return row


def scans(db, restaurant, n, result="open"):
    """One check on each of `n` evenings: an evening is one sample."""
    for ahead in range(n):
        db.add(Scan(date=today_local() + timedelta(days=ahead), restaurant_id=restaurant.id, result=result))
    db.commit()


def gap_for(db, name):
    return next((g for g in prime_speed.scan_gaps(db, limit=200)
                 if g.restaurant_name == name), None)


class TestWhatCounts:
    def test_a_restaurant_nobody_has_checked_appears(self, db):
        a_restaurant(db, "ZZ Never checked", starred=True)
        gap = gap_for(db, "ZZ Never checked")
        assert gap is not None
        assert gap.scans == 0
        assert gap.needed == prime_speed.MIN_SAMPLES
        assert "Never checked" in gap.reason

    def test_one_short_says_how_many_are_left(self, db):
        row = a_restaurant(db, "ZZ Nearly there", starred=True)
        scans(db, row, prime_speed.MIN_SAMPLES - 1)
        gap = gap_for(db, "ZZ Nearly there")
        assert gap.needed == 1
        assert "1 more" in gap.reason

    def test_a_restaurant_with_enough_scans_drops_off(self, db):
        row = a_restaurant(db, "ZZ Settled", starred=True)
        scans(db, row, prime_speed.MIN_SAMPLES)
        assert gap_for(db, "ZZ Settled") is None

    def test_an_unknown_result_is_not_evidence(self, db):
        """`RESULT_SCORES` is the vocabulary that means anything. Counting an
        'unknown' would say a tier is ready to move on three non-observations.
        """
        row = a_restaurant(db, "ZZ Unknowns", starred=True)
        scans(db, row, prime_speed.MIN_SAMPLES, result="unknown")
        gap = gap_for(db, "ZZ Unknowns")
        assert gap is not None
        assert gap.scans == 0


class TestTheOrder:
    def test_never_checked_comes_before_nearly_there(self, db):
        empty = a_restaurant(db, "ZZ A Empty", starred=True)
        nearly = a_restaurant(db, "ZZ B Nearly", starred=True)
        scans(db, nearly, prime_speed.MIN_SAMPLES - 1)
        names = [g.restaurant_name for g in prime_speed.scan_gaps(db, limit=200)]
        assert names.index("ZZ A Empty") < names.index("ZZ B Nearly")

    def test_starred_comes_before_unstarred(self, db):
        a_restaurant(db, "ZZ Y Unstarred", starred=False)
        a_restaurant(db, "ZZ Z Starred", starred=True)
        names = [g.restaurant_name for g in prime_speed.scan_gaps(db, limit=200)]
        assert names.index("ZZ Z Starred") < names.index("ZZ Y Unstarred")

    def test_the_list_is_capped(self, db):
        """It is a nudge toward the next check, not a second restaurant list."""
        assert len(prime_speed.scan_gaps(db, limit=3)) <= 3


class TestItReachesTheReport:
    def test_recompute_carries_the_gaps(self, db):
        """Not asserted by name. The shared `db` fixture seeds 24 restaurants
        into a session-scoped database and the report caps its list, so a row
        named to sort last is legitimately pushed off the end — which is the
        cap working, not a bug. The membership check belongs on `scan_gaps`
        with a limit high enough to hold everything."""
        a_restaurant(db, "ZZ Unchecked", starred=True)
        report = prime_speed.recompute(db)
        assert report.gaps, "nothing at all reached the report"
        assert len(report.gaps) <= 12
        assert gap_for(db, "ZZ Unchecked") is not None

    def test_a_row_with_no_scans_is_in_gaps_and_not_in_proposals(self, db):
        """The whole point: `build_proposals` groups the scans table, so it
        cannot mention a restaurant that has none."""
        a_restaurant(db, "ZZ Invisible", starred=True)
        report = prime_speed.recompute(db)
        assert not any(p.restaurant_name == "ZZ Invisible" for p in report.proposals)
        assert gap_for(db, "ZZ Invisible") is not None

    def test_previewing_still_writes_nothing(self, db):
        row = a_restaurant(db, "ZZ Untouched", starred=True)
        before = row.prime_speed_tier
        prime_speed.recompute(db)
        db.refresh(row)
        assert row.prime_speed_tier == before
