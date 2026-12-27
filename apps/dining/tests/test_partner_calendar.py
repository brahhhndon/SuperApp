"""HER own Google Calendar for her drop alarms (the owner, 2026-11-14: "Let her
sync to her own calendar, not mine").

Google is an httpx.MockTransport throughout (partner_calendar._client); his
calendar's three calls (google_calendar.insert/patch/delete_event) are
replaced with ones that fail the test, so any write of hers reaching his
calendar, or his reaching hers, is a failure here. The gate's allow-list for
the routes is in server/tests/test_partner_calendar_routes.py.
"""

import base64
import json
import os
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.config import settings
from app.jobs import calendar_sync_job
from app.models import DropAlarm, PartnerCalendarAccount, PartnerDropAlarm, PartnerReleasePush, PlannedNight, Restaurant
from app.routers import alarms as alarms_router
from app.routers import partner_calendar as calendar_router
from app.services import drop_alarms, google_calendar, notion_sync, partner_calendar
from app.services.google_calendar import ALARM_TAG_VALUE, APP_TAG_KEY
from core import access

# The moment test_per_person uses: Torrisi (rolling, 30 days out, 10:00) drops
# Aug 25 for a night 35 days on.
NOW = datetime(2026, 8, 20, 12, 0)
NIGHT = NOW.date() + timedelta(days=35)
DROP = datetime(2026, 8, 25, 10, 0)
KEY = base64.urlsafe_b64encode(b"p" * 32).decode()
OWNER_EMAIL = "owner@example.invalid"
HER_EMAIL = "her@example.invalid"
REAL_AFTER_CHANGE = partner_calendar.after_change


class Her:
    def __enter__(self):
        self.token = access.set_viewer(access.PARTNER)
        self.email = access.set_viewer_email(HER_EMAIL)

    def __exit__(self, *exc):
        access.reset_viewer_email(self.email)
        access.reset_viewer(self.token)


her = Her


class FakeGoogle:
    """Google's token endpoint and her primary calendar, in memory."""

    def __init__(self, summary=HER_EMAIL, scope=partner_calendar.SCOPE, refresh="her-refresh"):
        self.summary, self.scope, self.refresh = summary, scope, refresh
        self.events = {}
        self.requests = []
        self.revoked = []
        self.refuse_refresh = False
        self.probe_status = 200
        self.next_id = 0

    def __call__(self, request):
        self.requests.append(request)
        url = str(request.url)
        if url.startswith(partner_calendar.TOKEN_URL):
            form = parse_qs(request.content.decode())
            if form.get("grant_type") == ["refresh_token"] and self.refuse_refresh:
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "Token expired"})
            body = {"access_token": "her-access", "expires_in": 3600, "scope": self.scope}
            if form.get("grant_type") == ["authorization_code"] and self.refresh:
                body["refresh_token"] = self.refresh
            return httpx.Response(200, json=body)
        if url.startswith(partner_calendar.REVOKE_URL):
            self.revoked.append(parse_qs(request.content.decode())["token"][0])
            return httpx.Response(200)
        assert url.startswith(partner_calendar.API + "/events"), url
        assert request.headers["Authorization"] == "Bearer her-access"
        path = urlparse(url).path.split("/events", 1)[1].strip("/")
        if request.method == "GET":
            if self.probe_status != 200:
                return httpx.Response(self.probe_status, json={"error": {"message": "Forbidden"}})
            return httpx.Response(200, json={"summary": self.summary, "items": []})
        if request.method == "POST":
            self.next_id += 1
            event_id = "her-{}".format(self.next_id)
            self.events[event_id] = json.loads(request.content)
            return httpx.Response(200, json={"id": event_id})
        if request.method == "PATCH":
            if path not in self.events:
                return httpx.Response(404, json={"error": {"message": "Not Found"}})
            self.events[path].update(json.loads(request.content))
            return httpx.Response(200, json={"id": path})
        if request.method == "DELETE":
            if self.events.pop(path, None) is None:
                return httpx.Response(410, json={"error": {"message": "Gone"}})
            return httpx.Response(204)
        raise AssertionError(request.method)

    def writes(self):
        return [r for r in self.requests if r.method in ("POST", "PATCH", "DELETE")
                and str(r.url).startswith(partner_calendar.API)]


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(partner_calendar, "_client", lambda: httpx.Client(transport=httpx.MockTransport(fake)))
    return fake


@pytest.fixture
def his_calendar(monkeypatch):
    """His calendar's calls, recorded: her code must never reach them."""
    calls = []
    monkeypatch.setattr(google_calendar, "token_available", lambda: True)
    for name in ("insert_event", "patch_event", "delete_event"):
        monkeypatch.setattr(google_calendar, name,
                            lambda *a, _n=name, **k: calls.append((_n, a)) or "his-event")
    return calls


@pytest.fixture
def clean(db, monkeypatch):
    monkeypatch.setattr(drop_alarms, "now_local", lambda: NOW)
    monkeypatch.setattr(alarms_router, "now_local", lambda: NOW)
    monkeypatch.setattr(notion_sync, "after_change", lambda *a, **k: None)
    monkeypatch.setattr(partner_calendar, "after_change", lambda: None)
    monkeypatch.setattr(settings, "google_client_id", "cid")
    monkeypatch.setattr(settings, "google_client_secret", "secret")
    monkeypatch.setattr(settings, "oauth_redirect_uri", "https://app.example/auth/google/callback")
    monkeypatch.setattr(settings, "alarms_enabled", True)
    monkeypatch.setenv("MAIL_TOKEN_KEY", KEY)
    monkeypatch.setenv("CF_ACCESS_ALLOWED_EMAILS", OWNER_EMAIL)
    monkeypatch.delenv("PARTNER_CALENDAR_REDIRECT_URI", raising=False)
    monkeypatch.delenv("MAIL_GOOGLE_TESTING", raising=False)
    partner_calendar.forget_access()
    yield
    partner_calendar.forget_access()
    for model in (PartnerDropAlarm, PartnerCalendarAccount, PartnerReleasePush, DropAlarm):
        for row in db.scalars(select(model)).all():
            db.delete(row)
    for row in db.scalars(select(PlannedNight).where(PlannedNight.date == NIGHT)).all():
        db.delete(row)
    for row in db.scalars(select(Restaurant)).all():
        row.starred = False
        row.partner_starred = False
    db.commit()


def place(db, name="Torrisi"):
    return db.scalar(select(Restaurant).where(Restaurant.name == name))


def connect(db, google):
    """Her consent, end to end through the service."""
    url, state, verifier = partner_calendar.authorization_url(login_hint=HER_EMAIL)
    return partner_calendar.finish(db, "code", verifier)


# ── The token ────────────────────────────────────────────────────────────────


class TestHerToken:
    def test_sealed_and_never_in_the_clear(self, db, clean, google):
        connect(db, google)
        row = db.get(PartnerCalendarAccount, "partner")
        assert row.email == HER_EMAIL and row.state == "connected"
        assert "her-refresh" not in row.sealed and "her-access" not in row.sealed
        assert partner_calendar.unseal(row.sealed) == "her-refresh"

    def test_a_blob_sealed_for_his_gmail_does_not_open_here(self, db, clean):
        from core import mail

        gmail_blob = base64.b64encode(mail.seal("his-gmail-token")).decode()
        with pytest.raises(partner_calendar.PartnerCalendarError):
            partner_calendar.unseal(gmail_blob)

    def test_his_token_json_is_never_written(self, db, clean, google):
        before = os.path.exists(settings.token_path)
        connect(db, google)
        drop_alarms.sync_partner_alarms(db, NOW)
        partner_calendar.disconnect(db)
        assert os.path.exists(settings.token_path) == before

    def test_without_a_key_nothing_can_be_connected(self, db, clean, monkeypatch):
        monkeypatch.delenv("MAIL_TOKEN_KEY")
        monkeypatch.delenv("MONEY_TOKEN_KEY", raising=False)
        assert "MAIL_TOKEN_KEY" in partner_calendar.missing_settings()
        with pytest.raises(partner_calendar.PartnerCalendarError) as err:
            partner_calendar.authorization_url()
        assert "MAIL_TOKEN_KEY" in str(err.value)
        assert partner_calendar.status(db)["can_connect"] is False


class TestHerConsent:
    def test_calendar_events_only_with_pkce_and_her_own_callback(self, clean):
        url, state, verifier = partner_calendar.authorization_url(login_hint=HER_EMAIL)
        query = parse_qs(urlparse(url).query)
        assert url.startswith(partner_calendar.AUTH_URL)
        assert query["scope"] == ["https://www.googleapis.com/auth/calendar.events"]
        assert query["include_granted_scopes"] == ["false"]
        assert query["access_type"] == ["offline"] and query["prompt"] == ["consent"]
        assert query["code_challenge_method"] == ["S256"] and verifier not in url
        assert query["state"] == [state] and query["login_hint"] == [HER_EMAIL]
        assert query["redirect_uri"] == ["https://app.example/auth/my-calendar/callback"]

    def test_her_own_redirect_uri_wins(self, clean, monkeypatch):
        monkeypatch.setenv("PARTNER_CALENDAR_REDIRECT_URI", "https://other.example/auth/my-calendar/callback")
        assert partner_calendar.redirect_uri() == "https://other.example/auth/my-calendar/callback"

    def test_the_owners_account_is_refused_and_never_revoked(self, db, clean, google):
        google.summary = OWNER_EMAIL.upper()
        with pytest.raises(partner_calendar.PartnerCalendarError) as err:
            connect(db, google)
        assert "owner" in str(err.value)
        # It may be his, and Google would end his Calendar and Gmail with it (review 2026-12-24).
        assert google.revoked == [] and partner_calendar.account(db) is None

    @pytest.mark.parametrize("summary", ["", "My calendar"])
    def test_an_account_that_cannot_be_told_is_refused_and_never_revoked(self, db, clean, google, summary):
        """2026-11-15: an unreadable probe or a renamed primary calendar left
        the address empty, and the consent was accepted, his account included."""
        google.summary = summary
        with pytest.raises(partner_calendar.PartnerCalendarError) as err:
            connect(db, google)
        assert "which account" in str(err.value)
        assert google.revoked == [] and partner_calendar.account(db) is None

    def test_a_probe_google_refuses_is_refused(self, db, clean, google):
        google.probe_status = 403
        with pytest.raises(partner_calendar.PartnerCalendarError):
            connect(db, google)
        assert google.revoked == [] and partner_calendar.account(db) is None

    def test_his_calendar_named_by_address_is_his_too(self, db, clean, google, monkeypatch):
        """His Google account need not be his Access address: the calendar his
        sync reads, named by address, is his as well."""
        monkeypatch.setattr(settings, "google_calendar_id", "his.google@example.invalid")
        google.summary = "His.Google@example.invalid"
        with pytest.raises(partner_calendar.PartnerCalendarError) as err:
            connect(db, google)
        assert "owner" in str(err.value) and partner_calendar.account(db) is None

    def test_no_known_owner_address_refuses_any_consent(self, db, clean, google, monkeypatch):
        from app.services import settings_store

        monkeypatch.delenv("CF_ACCESS_ALLOWED_EMAILS")
        monkeypatch.setattr(settings, "google_calendar_id", "primary")
        monkeypatch.setattr(settings_store, "get_calendars", lambda db: [{"id": "primary", "label": "Primary"}])
        monkeypatch.setattr(settings_store, "get_write_calendar_id", lambda db: "primary")
        with pytest.raises(partner_calendar.PartnerCalendarError) as err:
            connect(db, google)
        assert "CF_ACCESS_ALLOWED_EMAILS" in str(err.value) and partner_calendar.account(db) is None

    def test_a_consent_without_the_calendar_box_is_refused(self, db, clean, google):
        google.scope = "openid"
        with pytest.raises(partner_calendar.PartnerCalendarError):
            connect(db, google)
        assert partner_calendar.account(db) is None

    def test_no_refresh_token_is_refused(self, db, clean, google):
        google.refresh = ""
        with pytest.raises(partner_calendar.PartnerCalendarError) as err:
            connect(db, google)
        assert "refresh token" in str(err.value)

    def test_an_ended_connection_is_marked_and_says_reconnect(self, db, clean, google):
        connect(db, google)
        partner_calendar.forget_access()
        google.refuse_refresh = True
        with pytest.raises(partner_calendar.TokenExpired):
            partner_calendar.access_token(db)
        assert partner_calendar.status(db)["state"] == "expired"
        result = drop_alarms.sync_partner_alarms(db, NOW)
        assert result.ok is False and result.skipped_unauthorized


# ── Her sync ─────────────────────────────────────────────────────────────────


class TestHerSync:
    def test_her_star_goes_on_her_calendar_private_and_nothing_on_his(self, db, clean, google, his_calendar):
        place(db).partner_starred = True
        db.commit()
        connect(db, google)
        result = drop_alarms.sync_partner_alarms(db, NOW)
        assert result.ok and result.created >= 1
        bodies = list(google.events.values())
        torrisi = [b for b in bodies if "Torrisi" in b["summary"]]
        assert torrisi and all(b["visibility"] == "private" for b in bodies)
        assert all(b["extendedProperties"]["private"][APP_TAG_KEY] == ALARM_TAG_VALUE for b in bodies)
        assert his_calendar == [] and db.scalars(select(DropAlarm)).all() == []
        rows = db.scalars(select(PartnerDropAlarm)).all()
        assert {r.calendar_event_id for r in rows} == set(google.events)

    def test_his_star_never_reaches_her_calendar(self, db, clean, google, his_calendar):
        place(db).starred = True                  # his
        db.commit()
        connect(db, google)
        drop_alarms.sync_partner_alarms(db, NOW)
        assert not [b for b in google.events.values() if "Torrisi" in b["summary"]]

    def test_his_sync_writes_nothing_of_hers(self, db, clean, google, his_calendar):
        place(db).partner_starred = True
        db.commit()
        connect(db, google)
        drop_alarms.sync_alarms(db, NOW)
        assert not [c for c in his_calendar if "Torrisi" in json.dumps(c[1][-1], default=str)]
        assert google.writes() == [] and db.scalars(select(PartnerDropAlarm)).all() == []

    def test_rerun_changes_nothing(self, db, clean, google, his_calendar):
        place(db).partner_starred = True
        db.commit()
        connect(db, google)
        drop_alarms.sync_partner_alarms(db, NOW)
        before = len(google.writes())
        again = drop_alarms.sync_partner_alarms(db, NOW)
        assert again.ok and (again.created, again.updated, again.removed) == (0, 0, 0)
        assert len(google.writes()) == before

    def test_a_changed_night_patches_and_unstarring_deletes(self, db, clean, google, his_calendar):
        place(db).partner_starred = True
        db.commit()
        connect(db, google)
        drop_alarms.sync_partner_alarms(db, NOW)
        row = db.scalars(select(PartnerDropAlarm).where(PartnerDropAlarm.restaurant_id == place(db).id)).first()
        assert row is not None
        row.target_dates = "[]"                     # what changed since: the reconcile patches it
        db.commit()
        assert drop_alarms.sync_partner_alarms(db, NOW).updated >= 1
        assert [r for r in google.writes() if r.method == "PATCH"]
        place(db).partner_starred = False
        db.commit()
        result = drop_alarms.sync_partner_alarms(db, NOW)
        assert result.removed >= 1 and google.events == {}
        assert db.scalars(select(PartnerDropAlarm)).all() == []

    def test_a_surprise_planned_there_takes_only_its_night_off_her_calendar(self, db, clean, google, his_calendar):
        """Rewritten 2026-11-15: this asserted every Torrisi event left her
        calendar, which was the surprise told. Only the surprise's night goes."""
        from app.services.booking_window import fmt_short

        place(db).partner_starred = True
        db.commit()
        connect(db, google)
        first = drop_alarms.sync_partner_alarms(db, NOW)
        assert first.ok, first.message
        before = sorted(b["summary"] for b in google.events.values() if "Torrisi" in b["summary"])
        night = min(d for a in drop_alarms.her_desired(db, NOW).values() for d in a.target_dates)
        assert len(before) > 1 and any(fmt_short(night) in s for s in before)
        row = PlannedNight(date=night, restaurant_id=place(db).id, surprise=True)
        db.add(row)
        db.commit()
        try:
            drop_alarms.sync_partner_alarms(db, NOW)
            after = sorted(b["summary"] for b in google.events.values() if "Torrisi" in b["summary"])
            assert after == [s for s in before if fmt_short(night) not in s]
            assert not [b for b in google.events.values() if fmt_short(night) in b["description"]]
        finally:
            db.delete(row)
            db.commit()

    def test_not_connected_writes_nothing(self, db, clean, google, his_calendar):
        place(db).partner_starred = True
        db.commit()
        result = drop_alarms.sync_partner_alarms(db, NOW)
        assert result.ok is False and google.requests == [] and his_calendar == []

    def test_a_failure_of_hers_rolls_back_her_ledger(self, db, clean, google, his_calendar, monkeypatch):
        place(db).partner_starred = True
        db.commit()
        connect(db, google)

        def refuse(*a, **k):
            raise partner_calendar.PartnerCalendarError("Your calendar refused a new alarm: HTTP 403")

        monkeypatch.setattr(partner_calendar, "insert_event", refuse)
        result = drop_alarms.sync_partner_alarms(db, NOW)
        assert result.ok is False and "refused" in result.message
        assert db.scalars(select(PartnerDropAlarm)).all() == []


class TestDisconnect:
    def test_takes_her_alarms_off_revokes_and_forgets(self, db, clean, google, his_calendar):
        place(db).partner_starred = True
        db.commit()
        connect(db, google)
        drop_alarms.sync_partner_alarms(db, NOW)
        assert google.events
        out = partner_calendar.disconnect(db)
        assert out["disconnected"] and out["removed"] >= 1
        assert google.events == {} and google.revoked == ["her-refresh"]
        assert partner_calendar.account(db) is None and db.scalars(select(PartnerDropAlarm)).all() == []
        assert partner_calendar.status(db)["state"] == "not_connected"

    def test_connecting_another_account_writes_her_alarms_there(self, db, clean, google, his_calendar, monkeypatch):
        """The ledger still named the first account's events, so her panel said all was scheduled and the new
        calendar was empty (review 2026-12-24)."""
        place(db).partner_starred = True
        db.commit()
        connect(db, google)
        drop_alarms.sync_partner_alarms(db, NOW)
        count = len(google.events)
        assert count and drop_alarms.sync_partner_alarms(db, NOW).updated == 0
        other = FakeGoogle(summary="her.other@example.invalid", refresh="other-refresh")
        other.next_id = 500
        monkeypatch.setattr(partner_calendar, "_client", lambda: httpx.Client(transport=httpx.MockTransport(other)))
        connect(db, other)
        assert drop_alarms.sync_partner_alarms(db, NOW).ok and len(other.events) == count
        before = len(other.writes())
        assert "up to date" in drop_alarms.sync_partner_alarms(db, NOW).message and len(other.writes()) == before

    def test_nothing_to_disconnect(self, db, clean, google):
        assert partner_calendar.disconnect(db) == {"disconnected": False, "removed": 0}


# ── The routes, as the gate calls them ───────────────────────────────────────


class TestHerPanelAndSync:
    def test_not_connected_her_panel_offers_connect_and_her_sync_writes_nothing(self, db, clean, google, his_calendar):
        place(db).partner_starred = True
        db.commit()
        with her():
            panel = alarms_router.list_alarms(db)
            out = alarms_router.sync_alarms(db)
        assert panel.can_sync is False and panel.own_calendar["state"] == "not_connected"
        assert panel.own_calendar["can_connect"] is True and panel.own_calendar["connect_url"] == "/auth/my-calendar/start"
        assert out.ok is False and out.connect_calendar is True
        assert google.requests == [] and his_calendar == []

    def test_connected_her_sync_writes_hers_and_her_panel_lists_them(self, db, clean, google, his_calendar):
        place(db).partner_starred = True
        db.commit()
        connect(db, google)
        with her():
            out = alarms_router.sync_alarms(db)
            panel = alarms_router.list_alarms(db)
        assert out.ok and out.created >= 1 and out.connect_calendar is False
        assert his_calendar == []
        assert panel.can_sync is True and panel.can_remove is False and panel.authorized is True
        assert panel.own_calendar["state"] == "connected" and panel.own_calendar["email"] == HER_EMAIL
        assert "Torrisi" in {a.restaurant_name for a in panel.alarms}
        assert all(a.calendar_event_id in google.events for a in panel.alarms)

    def test_her_panel_never_lists_a_written_alarm_now_a_surprises(self, db, clean, google, his_calendar):
        place(db).partner_starred = True
        db.commit()
        connect(db, google)
        drop_alarms.sync_partner_alarms(db, NOW)
        db.add(PlannedNight(date=NIGHT, restaurant_id=place(db).id, surprise=True))
        db.commit()
        with her():
            panel = alarms_router.list_alarms(db)
        # Rewritten 2026-11-15: this asserted no Torrisi alarm was listed at all,
        # which was the surprise told. Only the alarm for its night is gone.
        assert "Torrisi" in {a.restaurant_name for a in panel.alarms}
        assert "Torrisi" in {a.restaurant_name for a in panel.pending}
        assert NIGHT not in {d for a in panel.alarms + panel.pending for d in a.target_dates}

    def test_expired_her_sync_says_reconnect(self, db, clean, google):
        connect(db, google)
        partner_calendar._mark(db, "expired", "invalid_grant")
        with her():
            out = alarms_router.sync_alarms(db)
            panel = alarms_router.list_alarms(db)
        assert out.ok is False and out.connect_calendar is True and "Reconnect" in out.message
        assert panel.own_calendar["state"] == "expired" and panel.can_sync is False

    def test_his_panel_has_no_calendar_of_hers(self, db, clean, google, his_calendar):
        connect(db, google)
        panel = alarms_router.list_alarms(db)
        assert panel.own_calendar is None and panel.can_remove is True

    def test_testing_mode_says_when_google_ends_it(self, db, clean, google, monkeypatch):
        monkeypatch.setenv("MAIL_GOOGLE_TESTING", "true")
        connect(db, google)
        assert partner_calendar.status(db)["expires_on"]

    def test_the_owner_is_refused_her_calendar_routes(self, clean):
        with pytest.raises(HTTPException) as err:
            calendar_router.partner_only()
        assert err.value.status_code == 403
        with her():
            calendar_router.partner_only()


class TestTheScheduledSync:
    def test_hers_runs_after_his_and_his_failure_does_not_stop_it(self, db, clean, google, monkeypatch):
        from app.schemas import SyncResult

        place(db).partner_starred = True
        db.commit()
        connect(db, google)
        monkeypatch.setattr(google_calendar, "sync_calendar",
                            lambda db: SyncResult(ok=False, message="his token expired"))
        with pytest.raises(calendar_sync_job.CalendarSyncFailed):
            calendar_sync_job.run_sync()
        db.expire_all()
        assert db.scalars(select(PartnerDropAlarm)).all() and google.events

    def test_a_failure_of_hers_never_fails_his_run(self, db, clean, google, his_calendar, monkeypatch):
        from app.schemas import SyncResult

        connect(db, google)
        monkeypatch.setattr(google_calendar, "sync_calendar", lambda db: SyncResult(ok=True, message="ok"))
        monkeypatch.setattr(drop_alarms, "sync_partner_alarms",
                            lambda db: (_ for _ in ()).throw(RuntimeError("boom")))
        said = calendar_sync_job.run_sync()
        assert "her calendar: failed" in said

    def test_with_no_calendar_of_hers_his_run_is_as_before(self, db, clean, his_calendar, monkeypatch):
        from app.schemas import SyncResult

        monkeypatch.setattr(google_calendar, "sync_calendar", lambda db: SyncResult(ok=True, message="ok"))
        assert "her calendar" not in calendar_sync_job.run_sync()


class TestAfterAnEdit:
    """A night planned or her star changed re-syncs her calendar a few seconds later."""

    class FakeTimer:
        made = []

        def __init__(self, seconds, fn):
            self.seconds, self.fn, self.daemon = seconds, fn, False
            TestAfterAnEdit.FakeTimer.made.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

    @pytest.fixture
    def timers(self, monkeypatch):
        TestAfterAnEdit.FakeTimer.made = []
        monkeypatch.setattr(partner_calendar.threading, "Timer", TestAfterAnEdit.FakeTimer)
        monkeypatch.setitem(partner_calendar._pending, "timer", None)
        return TestAfterAnEdit.FakeTimer.made

    def test_nothing_is_scheduled_when_she_has_no_calendar(self, db, clean, timers):
        REAL_AFTER_CHANGE()
        assert timers == []

    def test_connected_one_sync_is_scheduled_and_runs_hers(self, db, clean, google, his_calendar, timers):
        place(db).partner_starred = True
        db.commit()
        connect(db, google)
        REAL_AFTER_CHANGE()
        REAL_AFTER_CHANGE()
        assert len(timers) == 2 and getattr(timers[0], "cancelled", False)
        assert timers[-1].seconds == partner_calendar.AFTER_EDIT_SECONDS
        timers[-1].fn()
        assert [b for b in google.events.values() if "Torrisi" in b["summary"]] and his_calendar == []


# ── Two reconciles at once ───────────────────────────────────────────────────


class TestOverlappingSyncs:
    """2026-11-15: the sync after an edit, the scheduled job, the connect
    callback and her Sync button can overlap. Two runs each inserted the same
    events; the second commit hit the ledger's unique key and rolled back, and
    its events stayed on her calendar with no row to ever remove them."""

    def fake_calendar(self, monkeypatch, pause=0.02):
        import itertools
        import threading
        import time

        events, lock, ids = {}, threading.Lock(), itertools.count(1)

        def insert(db, body):
            time.sleep(pause)                   # long enough for the runs to overlap
            with lock:
                event_id = "ev{}".format(next(ids))
                events[event_id] = body
            return event_id

        def delete(db, event_id):
            with lock:
                events.pop(event_id, None)

        monkeypatch.setattr(partner_calendar, "connected", lambda db: True)
        monkeypatch.setattr(partner_calendar, "insert_event", insert)
        monkeypatch.setattr(partner_calendar, "patch_event", lambda *a: None)
        monkeypatch.setattr(partner_calendar, "delete_event", delete)
        return events

    def test_two_runs_at_once_leave_one_event_per_ledger_row(self, db, clean, monkeypatch):
        import threading

        from app.database import SessionLocal

        place(db).partner_starred = True
        db.commit()
        events = self.fake_calendar(monkeypatch)
        start = threading.Barrier(2)
        results = []

        def run():
            session = SessionLocal()
            try:
                start.wait()
                results.append(drop_alarms.sync_partner_alarms(session, NOW))
            finally:
                session.close()

        threads = [threading.Thread(target=run) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert all(r.ok for r in results) and len(results) == 2, [r.message for r in results]
        db.expire_all()
        rows = db.scalars(select(PartnerDropAlarm)).all()
        assert rows and {r.calendar_event_id for r in rows} == set(events), "no event without a row"
        assert sorted(r.created for r in results) == [0, len(rows)]

    def test_a_failed_commit_removes_the_events_it_made(self, db, clean, monkeypatch):
        place(db).partner_starred = True
        db.commit()
        events = self.fake_calendar(monkeypatch, pause=0)

        def refuse():
            raise RuntimeError("database is locked")

        db.commit = refuse
        try:
            result = drop_alarms.sync_partner_alarms(db, NOW)
        finally:
            del db.commit
            db.rollback()
        assert result.ok is False and events == {}
