"""Gmail in the merged app: the owner's routes (server/mail_api.py), closed to
the partner, and Date Night's consumer (server/mail_nights.py) end to end."""

from __future__ import annotations

import base64
import json
import time
from datetime import date

import httpx
import pytest

from server.tests.test_partner_access import (  # noqa: F401  (the fixtures)
    app, env, gate, owner, partner, refused,
)

KEY = base64.urlsafe_b64encode(b"k" * 32).decode()


@pytest.fixture
def mail_env(monkeypatch, tmp_path):
    from core import mail

    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("OAUTH_REDIRECT_URI", "https://app.example/auth/google/callback")
    monkeypatch.setenv("MAIL_TOKEN_KEY", KEY)
    monkeypatch.setenv("MAIL_ENABLED", "true")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    mail.forget_access()
    return mail


MAIL_ROUTES = [
    ("GET", "/api/mail/status"), ("POST", "/api/mail/run"), ("GET", "/api/mail/items"),
    ("POST", "/api/mail/items/m1/apply"), ("POST", "/api/mail/items/m1/ignore"),
    ("POST", "/api/mail/disconnect"), ("GET", "/auth/gmail/start"), ("GET", "/auth/gmail/callback"),
]


class TestTheOwnersOnly:
    @pytest.mark.parametrize("method,path", MAIL_ROUTES)
    def test_every_mail_route_is_refused_to_the_partner(self, partner, mail_env, method, path):
        assert refused(partner.request(method, path, json={} if method == "POST" else None))

    def test_none_is_on_her_list(self):
        from core import access

        assert not [p for m, p in MAIL_ROUTES if access.partner_allows(m, p)]

    def test_the_route_itself_refuses_her_too(self, mail_env):
        from core import access
        from fastapi import HTTPException
        from server import mail_api

        token = access.set_viewer(access.PARTNER)
        try:
            with pytest.raises(HTTPException) as caught:
                mail_api.owner_only()
            assert caught.value.status_code == 403
        finally:
            access.reset_viewer(token)

    def test_the_owner_sees_the_status(self, owner, mail_env):
        r = owner.get("/api/mail/status")
        assert r.status_code == 200
        assert r.json()["state"] == "not_connected" and r.json()["label"] == "SuperApp"


class TestConsentRoundTrip:
    def test_start_redirects_to_google_and_the_callback_stores_the_token(self, owner, mail_env, monkeypatch):
        mail = mail_env

        def google(request):
            if str(request.url).startswith(mail.TOKEN_URL):
                return httpx.Response(200, json={"access_token": "at", "expires_in": 3600,
                                                 "refresh_token": "rt", "scope": mail.SCOPE})
            return httpx.Response(200, json={"emailAddress": "owner@example.com"})

        monkeypatch.setattr(mail, "_client", lambda: httpx.Client(transport=httpx.MockTransport(google)))
        start = owner.get("/auth/gmail/start", follow_redirects=False)
        assert start.status_code in (302, 307)
        location = start.headers["location"]
        assert location.startswith(mail.AUTH_URL) and "gmail.readonly" in location
        state = httpx.URL(location).params["state"]
        back = owner.get("/auth/gmail/callback", params={"state": state, "code": "c"})
        assert back.status_code == 200 and "Gmail connected" in back.text
        assert owner.get("/api/mail/status").json()["state"] == "connected"

    def test_a_callback_nobody_started_is_refused(self, owner, mail_env):
        r = owner.get("/auth/gmail/callback", params={"state": "made-up", "code": "c"})
        assert r.status_code == 400 and mail_env.account() is None

    def test_start_without_settings_says_what_is_missing(self, owner, mail_env, monkeypatch):
        monkeypatch.delenv("GOOGLE_CLIENT_ID")
        r = owner.get("/auth/gmail/start", follow_redirects=False)
        assert r.status_code == 400 and "GOOGLE_CLIENT_ID" in r.text

    def test_run_is_refused_while_switched_off(self, owner, mail_env, monkeypatch):
        monkeypatch.setenv("MAIL_ENABLED", "false")
        assert owner.post("/api/mail/run").status_code == 409


# ── Date Night: a confirmation marks the night booked ────────────────────────

DAY = date(2031, 3, 14)


@pytest.fixture
def night(app):
    from app.database import SessionLocal
    from app.models import PlannedNight, Restaurant

    session = SessionLocal()
    restaurant = Restaurant(name="Lilia")
    session.add(restaurant)
    session.flush()
    row = PlannedNight(date=DAY, restaurant_id=restaurant.id, status="planned", surprise=True)
    session.add(row)
    session.commit()
    ids = (row.id, restaurant.id)
    session.close()
    yield ids[0]
    session = SessionLocal()
    session.query(PlannedNight).filter(PlannedNight.id == ids[0]).delete()
    session.query(Restaurant).filter(Restaurant.id == ids[1]).delete()
    session.commit()
    session.close()


def _night(night_id):
    from app.database import SessionLocal
    from app.models import PlannedNight

    session = SessionLocal()
    try:
        return session.get(PlannedNight, night_id)
    finally:
        session.close()


def booking(**fields):
    from core import mail

    base = {"restaurant": "Lilia", "date": DAY.isoformat(), "time": "19:30", "status": "confirmed"}
    base.update(fields)
    return mail.Item("m1", "reservation", base, "jsonld")


class TestDateNight:
    def test_a_confirmation_marks_its_night_booked_at_its_time(self, night):
        from server import mail_nights

        outcome = mail_nights.handle(booking())
        assert outcome.status == "applied"
        row = _night(night)
        assert row.status == "confirmed" and row.reservation_time == "19:30"

    def test_a_confirmation_marks_its_target_booked_on_the_board(self, night):
        """The spec's [phase 4] box: a seeded Resy confirmation email marks the target Booked."""
        from app.database import SessionLocal
        from app.services import board
        from server import mail_nights

        def lilia():
            session = SessionLocal()
            try:
                return [t for t in board.board(session)["targets"] if t["restaurant_name"] == "Lilia"]
            finally:
                session.close()

        assert all(t["status"] != "booked" for t in lilia())
        assert mail_nights.handle(booking()).status == "applied"
        shown = lilia()
        assert shown and shown[0]["status"] == "booked" and shown[0]["nights"][0]["date"] == DAY.isoformat()

    def test_again_is_already_booked(self, night):
        from server import mail_nights

        mail_nights.handle(booking())
        assert mail_nights.handle(booking()).status == "skipped"

    def test_another_place_or_another_day_is_no_match(self, night):
        from server import mail_nights

        assert mail_nights.handle(booking(restaurant="Lilia Nails")).status == "no_match"
        assert mail_nights.handle(booking(date="2031-03-15")).status == "no_match"
        assert _night(night).status == "planned"

    def test_one_that_waited_does_not_undo_a_later_email(self, night, mail_env):
        """The 7:30 waited for its night; the change to 8:15 had been read
        since, or the cancellation (Dec 23)."""
        import dataclasses

        from server import mail_nights

        def read(message_id, at, state, **fields):
            mail_env._write({"message_id": message_id, "received_at": at, "sender": "", "subject": "", "source": "jsonld",
                             "kind": "reservation", "status": state, "result": "", "raw": None, "raw_until": "",
                             "fields_json": json.dumps([{"kind": "reservation", "fields": booking(**fields).fields}])})

        first = dataclasses.replace(booking(), received_at="2031-03-01T10:00:00Z")
        read("m3", "2031-03-03T10:00:00Z", "draft", time="21:00")                       # not yet his word
        read("m4", "2031-03-03T10:00:00Z", "applied", date="2031-03-15", time="21:00")  # another night
        assert mail_nights.handle(first).status == "applied"
        read("m2", "2031-03-02T10:00:00Z", "nothing", status="cancelled")
        changed = dataclasses.replace(first, fields=booking(time="18:00").fields)
        assert mail_nights.handle(changed).status == "skipped" and _night(night).reservation_time == "19:30"
        # Pressing Confirm on it is his say.
        assert mail_nights.handle(dataclasses.replace(changed, confirmed=True)).status == "applied"

    def test_a_cancellation_changes_nothing(self, night):
        from server import mail_nights

        assert mail_nights.handle(booking(status="cancelled")).status == "skipped"
        assert _night(night).status == "planned"

    def test_a_night_called_off_is_not_booked_by_an_email(self, night):
        from app.database import SessionLocal
        from app.models import PlannedNight
        from server import mail_nights

        with SessionLocal() as session:
            session.get(PlannedNight, night).status = "cancelled"
            session.commit()
        assert mail_nights.handle(booking()).status == "no_match"
        assert _night(night).status == "cancelled"

    def test_a_surprise_is_still_busy_to_the_partner_after_it_is_booked(self, night, gate, partner):
        from server import mail_nights

        mail_nights.handle(booking())
        r = partner.get("/api/dining/planned-nights/{}".format(night))
        assert r.status_code == 200
        body = r.json()
        assert body["display_name"] == "Busy" and body["reservation_time"] is None
        assert "Lilia" not in json.dumps(body)

    def test_end_to_end_from_a_labeled_email(self, night, mail_env, monkeypatch):
        """Gmail (mocked) to the night, through the registered consumer."""
        mail = mail_env
        from server import mail_nights

        mail_nights.register()
        html = '<script type="application/ld+json">{}</script>'.format(json.dumps({
            "@context": "http://schema.org", "@type": "FoodEstablishmentReservation",
            "startTime": "2031-03-14T20:15:00-04:00", "partySize": "2",
            "reservationFor": {"@type": "FoodEstablishment", "name": "Lilia"}}))
        message = {"id": "e2e", "labelIds": ["L1"], "internalDate": str(int(time.time() * 1000)),
                   "payload": {"mimeType": "text/html", "body": {"data": base64.urlsafe_b64encode(html.encode()).decode()},
                               # Gmail's verdict on a genuine Resy mail, below Google's MX's Received
                               # line (core/mail_extract.py _gmail_verdict): markup applies only with it.
                               "headers": [{"name": "Received",
                                            "value": "from mail.resy.com by mx.google.com with ESMTPS id e2e"},
                                           {"name": "Authentication-Results",
                                            "value": "mx.google.com; dkim=pass header.i=@resy.com; "
                                                     "dmarc=pass (p=REJECT) header.from=resy.com"},
                                           {"name": "From", "value": "Resy <notify@resy.com>"},
                                           {"name": "Subject", "value": "Your reservation at Lilia"}]}}

        def google(request):
            url = str(request.url)
            if url.startswith(mail.TOKEN_URL):
                return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
            path = request.url.path
            if path.endswith("/labels"):
                return httpx.Response(200, json={"labels": [{"id": "L1", "name": "SuperApp"}]})
            if path.endswith("/messages"):
                assert request.url.params["labelIds"] == "L1" and "q" not in request.url.params
                return httpx.Response(200, json={"messages": [{"id": "e2e"}]})
            return httpx.Response(200, json=message)

        monkeypatch.setattr(mail, "_client", lambda: httpx.Client(transport=httpx.MockTransport(google)))
        mail._save_account("rt", "owner@example.com", mail.SCOPE)
        note = mail.run_once()
        assert "1 applied" in note
        row = _night(night)
        assert row.status == "confirmed" and row.reservation_time == "20:15"
        assert mail.items()[0]["status"] == "applied"
