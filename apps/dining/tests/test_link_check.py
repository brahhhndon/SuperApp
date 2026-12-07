"""The nightly check that booking links still answer.

`booking_url` is the one field in this app with a hard deadline attached: a
drop opens at 10:00:00, the link is what you click, and finding out at 10:00:01
that it 404s is finding out at the only moment nothing can be done. Nothing
looked before this.

Most of what is tested here is restraint. These are booking platforms behind
bot protection, and a 403 to a server in a datacenter says almost nothing about
whether the page works in a browser — so a check that treats every non-200 as
breakage produces a false alarm every night, and a nightly false alarm is a
check you switch off.
"""

from __future__ import annotations

import httpx
import pytest

from app.models import Restaurant
from app.services import link_check


# The shared `db` fixture seeds 24 restaurants into a session-scoped database,
# several of them starred and carrying booking URLs. So nothing here asserts an
# absolute count — the first version did, passed alone, and failed inside the
# file. Clearing the table instead was worse: it is the *same* database every
# other test module uses, and it broke seven of them.
#
# Rows created here are named distinctively and asserted on directly.
def a_restaurant(db, **over):
    row = Restaurant(**{
        # A restaurant's own booking page: the nightly pass never asks a
        # booking platform (TestNoPlatformOnASchedule below).
        "name": "Torrisi", "booking_url": "https://torrisi.example/reserve",
        "starred": True, **over,
    })
    db.add(row)
    db.commit()
    return row


class TestWhatCountsAsDead:
    @pytest.mark.parametrize("code", [404, 410])
    def test_the_page_being_gone_is_dead(self, code):
        status, dead = link_check._classify(code, None)
        assert dead is True
        assert "dead" in status

    @pytest.mark.parametrize("code", [401, 403, 429])
    def test_being_turned_away_is_not(self, code):
        """Resy and Tock 403 a bare client from a datacenter as a matter of
        course. Calling that a dead link means an alarm every night."""
        status, dead = link_check._classify(code, None)
        assert dead is False
        assert "blocked" in status

    @pytest.mark.parametrize("code", [500, 502, 503])
    def test_a_bad_night_at_the_platform_is_not(self, code):
        status, dead = link_check._classify(code, None)
        assert dead is False
        assert "server error" in status

    def test_a_timeout_is_not(self):
        status, dead = link_check._classify(None, "ConnectTimeout: took too long")
        assert dead is False
        assert "unreachable" in status

    @pytest.mark.parametrize("code", [200, 301, 302])
    def test_a_page_that_answers_is_fine(self, code):
        status, dead = link_check._classify(code, None)
        assert dead is False
        assert status.startswith("ok")


class TestTheRequestItself:
    def test_it_uses_get_not_head(self, monkeypatch):
        """Several booking platforms answer HEAD with 405 while serving the page
        perfectly well, which would read as an error every single night."""
        calls = []

        class FakeClient:
            def __init__(self, **kw):
                calls.append(kw)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get(self, url, headers=None):
                calls.append(("get", url))
                return httpx.Response(200, request=httpx.Request("GET", url))

        monkeypatch.setattr(httpx, "Client", FakeClient)
        link_check.check_one("https://example.test/book")
        assert ("get", "https://example.test/book") in calls

    @staticmethod
    def _site(monkeypatch, pages, asked, seen=None):
        """An httpx.Client stand-in serving {url: (status, location)}."""
        class FakeClient:
            def __init__(self, **kw):
                if seen is not None:
                    seen.update(kw)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get(self, url, headers=None):
                asked.append(url)
                status, location = pages[url]
                headers = {"location": location} if location else {}
                return httpx.Response(status, headers=headers, request=httpx.Request("GET", url))

        monkeypatch.setattr(httpx, "Client", FakeClient)

    def test_it_follows_redirects(self, monkeypatch):
        """A restaurant moving its own site is exactly a 301, and refusing to
        follow it would report the move as a break. Each hop is followed by
        hand, so each can be looked at."""
        asked, seen = [], {}
        self._site(monkeypatch, {
            "https://example.test/book": (301, "/reserve"),
            "https://example.test/reserve": (200, None),
        }, asked, seen)
        status, dead = link_check.check_one("https://example.test/book")
        assert (status, dead) == ("ok: HTTP 200", False)
        assert asked == ["https://example.test/book", "https://example.test/reserve"]
        assert seen["follow_redirects"] is False
        assert seen["timeout"] <= 30

    def test_a_redirect_onto_a_booking_platform_is_not_followed(self, monkeypatch):
        """carbone.com/reservations 302s to Resy: the nightly job must not ask
        Resy (CLAUDE.md). The row says where it goes instead."""
        asked = []
        self._site(monkeypatch, {
            "https://carbone.example/reservations": (302, "https://resy.com/cities/ny/venues/carbone"),
            "https://torrisi.example/": (301, "https://www.opentable.com/r/torrisi"),
        }, asked)
        status, dead = link_check.check_one("https://carbone.example/reservations")
        assert dead is False
        assert status.startswith("redirects to Resy (https://resy.com/cities/ny/venues/carbone)")
        # This row's link is the restaurant's own site, which has no Check now to press: the
        # status says what will work instead (second review of 2026-11-20, L1).
        assert "Check now" not in status and "Set the booking link to that Resy page" in status
        status, _ = link_check.check_one("https://torrisi.example/")
        assert status.startswith("redirects to OpenTable")
        assert asked == ["https://carbone.example/reservations", "https://torrisi.example/"]

    def test_a_raising_client_is_recorded_not_propagated(self, monkeypatch):
        def boom(**kw):
            raise RuntimeError("dns is on fire")

        monkeypatch.setattr(httpx, "Client", boom)
        status, dead = link_check.check_one("https://example.test/book")
        assert dead is False
        assert "dns is on fire" in status


class TestWhatItChecks:
    def test_only_starred_restaurants(self, db, monkeypatch):
        """The shortlist is what has drops worth being awake for, and it keeps
        the job to a handful of requests rather than one per restaurant."""
        starred = a_restaurant(db, name="ZZ Starred", starred=True,
                               booking_url="https://example.test/starred")
        plain = a_restaurant(db, name="ZZ Not starred", starred=False,
                             booking_url="https://example.test/plain")
        monkeypatch.setattr(link_check, "check_one", lambda url: ("ok: HTTP 200", False))
        link_check.check_links(db)
        db.refresh(starred)
        db.refresh(plain)
        assert starred.link_checked_at is not None
        assert plain.link_checked_at is None

    def test_a_restaurant_with_no_link_is_skipped(self, db, monkeypatch):
        none = a_restaurant(db, name="ZZ No link", booking_url=None)
        blank = a_restaurant(db, name="ZZ Blank link", booking_url="   ")
        monkeypatch.setattr(link_check, "check_one", lambda url: ("ok: HTTP 200", False))
        link_check.check_links(db)
        db.refresh(none)
        db.refresh(blank)
        assert none.link_checked_at is None
        assert blank.link_checked_at is None

    def test_the_result_is_written_to_the_row(self, db, monkeypatch):
        row = a_restaurant(db)
        monkeypatch.setattr(link_check, "check_one", lambda url: ("dead: HTTP 404", True))
        link_check.check_links(db)
        db.refresh(row)
        assert row.link_status == "dead: HTTP 404"
        assert row.link_checked_at is not None

    def test_it_never_touches_link_verified(self, db, monkeypatch):
        """That column is a person saying "this is the real reservation page,
        not a search page", and it decides whether the card offers "Reserve on
        Resy" or "Search Resy". A site having a bad night must not relabel it.
        """
        row = a_restaurant(db, link_verified=True)
        monkeypatch.setattr(link_check, "check_one", lambda url: ("dead: HTTP 404", True))
        link_check.check_links(db)
        db.refresh(row)
        assert row.link_verified is True


class TestWhatItSays:
    def _capture(self, monkeypatch):
        from core import notify

        notify.reset()
        sent = []
        monkeypatch.setattr(notify, "send",
                            lambda title, body, **k: sent.append((title, body)) or True)
        return sent

    def test_a_link_going_dead_is_reported(self, db, monkeypatch):
        a_restaurant(db, name="ZZ Torrisi")
        sent = self._capture(monkeypatch)
        monkeypatch.setattr(link_check, "check_one", lambda url: ("dead: HTTP 404", True))
        link_check.run_link_check(db)
        assert len(sent) == 1
        assert "ZZ Torrisi" in sent[0][0]

    def test_a_link_that_was_already_dead_is_not_reported_again(self, db, monkeypatch):
        """The state is on the row, not in memory, so this survives a restart —
        otherwise every deploy re-announces every dead link."""
        a_restaurant(db, name="ZZ Torrisi", link_status="dead: HTTP 404")
        sent = self._capture(monkeypatch)
        monkeypatch.setattr(link_check, "check_one", lambda url: ("dead: HTTP 404", True))
        link_check.run_link_check(db)
        assert sent == []

    def test_recovery_is_reported(self, db, monkeypatch):
        a_restaurant(db, name="ZZ Torrisi", link_status="dead: HTTP 404")
        sent = self._capture(monkeypatch)
        monkeypatch.setattr(link_check, "check_one", lambda url: ("ok: HTTP 200", False))
        link_check.run_link_check(db)
        assert len(sent) == 1
        assert "back" in sent[0][0]

    def test_a_quiet_night_says_nothing(self, db, monkeypatch):
        a_restaurant(db, name="ZZ Torrisi", link_status="ok: HTTP 200")
        sent = self._capture(monkeypatch)
        monkeypatch.setattr(link_check, "check_one", lambda url: ("ok: HTTP 200", False))
        link_check.run_link_check(db)
        assert sent == []

    def test_a_blocked_link_is_not_announced_as_dead(self, db, monkeypatch):
        """The whole reason for the narrow DEAD_CODES list. Resy 403s a
        datacenter IP most nights."""
        a_restaurant(db, name="ZZ Torrisi", link_status="ok: HTTP 200")
        sent = self._capture(monkeypatch)
        monkeypatch.setattr(link_check, "check_one", lambda url: ("blocked: HTTP 403", False))
        link_check.run_link_check(db)
        assert sent == []

    def test_the_summary_line_says_what_happened(self, db, monkeypatch):
        """The line the scheduler records. Counts are relative to whatever else
        is in the shared database, so only the newly-dead half is pinned."""
        a_restaurant(db, name="ZZ Torrisi")
        self._capture(monkeypatch)
        monkeypatch.setattr(link_check, "check_one", lambda url: ("dead: HTTP 404", True))
        line = link_check.run_link_check(db)
        assert "newly dead" in line and "recovered" in line
        assert line.startswith("checked ")


class TestAResyTwoHundredIsNotALivePage:
    """resy.com answers 200 with the same 5 KB shell for a real venue and a
    made-up slug (torrisi and zzzz-no-such-place-qq, 2026-11-14, identical
    bodies). So a 200 from Resy proves nothing, and must not be written as ok."""

    @pytest.mark.parametrize("url", [
        "https://resy.com/cities/new-york-ny/venues/zzzz-no-such-place-qq",
        "https://www.resy.com/cities/ny/torrisi",
    ])
    def test_a_resy_200_is_not_confirmed(self, url):
        status, dead = link_check._classify(200, None, url)
        assert dead is False
        assert status.startswith("not confirmed") and "Check now" in status

    def test_a_resy_404_is_still_dead(self):
        assert link_check._classify(404, None, "https://resy.com/cities/ny/x")[1] is True

    def test_other_platforms_200_is_still_ok(self):
        assert link_check._classify(200, None, "https://www.opentable.com/r/x")[0].startswith("ok")

    def test_a_live_checks_verdict_is_left_alone(self, db, monkeypatch):
        row = a_restaurant(db, name="ZZ Resy live", link_status="dead (live check): Resy doesn't know this page")
        monkeypatch.setattr(link_check, "check_one", lambda url: link_check._classify(200, None, url))
        link_check.check_links(db)
        db.refresh(row)
        assert row.link_status.startswith("dead (live check)")


class TestNoPlatformOnASchedule:
    """The nightly pass made one request per starred Resy or OpenTable page
    (review of 2026-11-15, M2): a scheduled request to a booking platform,
    which the owner's rule forbids. Those are left to Check now, a press."""

    @pytest.mark.parametrize("url", [
        "https://resy.com/cities/ny/zz-shell",
        "https://www.opentable.com/r/zz-place",
        "https://www.exploretock.com/zz-place",
        "https://www.sevenrooms.com/reservations/zzplace",
    ])
    def test_a_platform_page_is_never_requested(self, db, monkeypatch, url):
        from core import notify

        row = a_restaurant(db, name="ZZ Platform", booking_url=url)
        asked = []
        monkeypatch.setattr(notify, "send", lambda *a, **k: True)
        monkeypatch.setattr(link_check, "check_one", lambda u: asked.append(u) or ("ok: HTTP 200", False))
        line = link_check.run_link_check(db)
        db.refresh(row)
        assert url not in asked
        assert row.link_checked_at is None
        assert row.link_status.startswith("not checked on a schedule") and "Check now" in row.link_status
        assert "left to Check now" in line

    def test_what_a_press_wrote_is_kept(self, db, monkeypatch):
        row = a_restaurant(db, name="ZZ Platform kept", booking_url="https://resy.com/cities/ny/zz-kept",
                           link_status="ok (live check): Resy knows this page")
        monkeypatch.setattr(link_check, "check_one", lambda u: ("dead: HTTP 404", True))
        link_check.check_links(db)
        db.refresh(row)
        assert row.link_status == "ok (live check): Resy knows this page"


class TestPlannedNightsAreChecked:
    def test_an_unstarred_restaurant_with_a_planned_night_is_checked(self, db, monkeypatch):
        """The drop path arms a planned night's restaurant starred or not, so
        its link is one worth knowing about before the drop."""
        from datetime import timedelta

        from app.models import PlannedNight
        from app.services.booking_window import now_local

        row = a_restaurant(db, name="ZZ Planned", starred=False, booking_url="https://example.test/planned")
        booked = a_restaurant(db, name="ZZ Booked", starred=False, booking_url="https://example.test/booked")
        nights = [PlannedNight(date=now_local().date() + timedelta(days=40), restaurant_id=row.id),
                  PlannedNight(date=now_local().date() + timedelta(days=41), restaurant_id=booked.id,
                               status="confirmed")]
        db.add_all(nights)
        db.commit()
        try:
            monkeypatch.setattr(link_check, "check_one", lambda url: ("ok: HTTP 200", False))
            link_check.check_links(db)
            db.refresh(row)
            db.refresh(booked)
            assert row.link_checked_at is not None
            assert booked.link_checked_at is None
        finally:
            for night in nights:
                db.delete(night)
            db.commit()
