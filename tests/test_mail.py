"""Gmail on one label (core/mail.py): consent, the sealed token, what is read
and what is kept, the consumers, and the schedule. Google is a MockTransport;
nothing here reaches the network."""

from __future__ import annotations

import base64
import json
import os
import sqlite3
import time
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from core import mail

KEY = base64.urlsafe_b64encode(b"k" * 32).decode()
REFRESH = "1//refresh-token-value"


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


RESY_HTML = ('<html><script type="application/ld+json">' + json.dumps({
    "@context": "http://schema.org", "@type": "FoodEstablishmentReservation", "partySize": 2,
    "startTime": "2026-11-21T19:30:00-05:00", "reservationNumber": "R1",
    "reservationFor": {"@type": "FoodEstablishment", "name": "Lilia"}}) + "</script><p>See you</p></html>")


class FakeGoogle:
    """Google's token endpoint and the Gmail API, as far as core/mail.py uses them."""

    def __init__(self):
        self.requests = []
        self.labels = [{"id": "Label_7", "name": "SuperApp"}, {"id": "INBOX", "name": "INBOX"}]
        self.messages = {}
        self.refresh_error = None
        self.granted = mail.SCOPE
        self.send_refresh = True

    def add(self, message_id, html="", text="", sender="Resy <notify@resy.com>", subject="Booked",
            labels=("Label_7",), auth="genuine", delivered=True):
        """`auth`: "genuine" writes Gmail's DKIM and DMARC pass for the sender's own domain (what a
        real Resy mail carries); None writes no Authentication-Results; a string or list is written as is.
        `delivered`: Google's MX wrote its Received line above them, as on every SMTP delivery; False
        is a message that never arrived by SMTP (imported, appended), whose headers are its maker's."""
        parts = []
        if html:
            parts.append({"mimeType": "text/html", "body": {"data": b64(html)}})
        if text:
            parts.append({"mimeType": "text/plain", "body": {"data": b64(text)}})
        if auth == "genuine":
            domain = sender.rsplit("@", 1)[-1].strip(">").lower()
            auth = ["mx.google.com; dkim=pass header.i=@{0} header.s=s1 header.b=abc; spf=pass (google.com: "
                    "domain of bounce@{0} designates 1.2.3.4 as permitted sender) smtp.mailfrom=bounce@{0}; "
                    "dmarc=pass (p=REJECT sp=REJECT dis=NONE) header.from={0}".format(domain)]
        elif isinstance(auth, str):
            auth = [auth]
        domain = sender.rsplit("@", 1)[-1].strip(">").lower()
        headers = [{"name": "Received", "value": "from mail.{0} (mail.{0}. [1.2.3.4]) by mx.google.com with "
                                                  "ESMTPS id abc123 for <owner@example.com>".format(domain)}
                   ] if delivered else []
        headers += [{"name": "Authentication-Results", "value": value} for value in auth or []]
        headers += [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}]
        self.messages[message_id] = {
            "id": message_id, "labelIds": list(labels), "internalDate": str(int(time.time() * 1000)),
            "payload": {"mimeType": "multipart/alternative", "parts": parts, "headers": headers},
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url.startswith(mail.TOKEN_URL):
            form = parse_qs(request.content.decode())
            if form["grant_type"] == ["authorization_code"]:
                body = {"access_token": "at-1", "expires_in": 3599, "scope": self.granted, "token_type": "Bearer"}
                if self.send_refresh:
                    body["refresh_token"] = REFRESH
                return httpx.Response(200, json=body)
            if self.refresh_error:
                return httpx.Response(400, json={"error": self.refresh_error,
                                                 "error_description": "Token has been expired or revoked."})
            assert form["refresh_token"] == [REFRESH]
            return httpx.Response(200, json={"access_token": "at-2", "expires_in": 3599})
        if url.startswith(mail.REVOKE_URL):
            return httpx.Response(200, json={})
        assert request.headers["Authorization"].startswith("Bearer at-")
        path = request.url.path.replace("/gmail/v1/users/me", "")
        if path == "/profile":
            return httpx.Response(200, json={"emailAddress": "owner@example.com"})
        if path == "/labels":
            return httpx.Response(200, json={"labels": self.labels})
        if path == "/messages":
            label = request.url.params.get("labelIds")
            ids = [{"id": m["id"]} for m in self.messages.values() if label in m["labelIds"]]
            size, at = int(request.url.params["maxResults"]), int(request.url.params.get("pageToken") or 0)
            body = {"messages": ids[at:at + size], "resultSizeEstimate": len(ids)}
            if at + size < len(ids):
                body["nextPageToken"] = str(at + size)
            return httpx.Response(200, json=body)
        if path.startswith("/messages/"):
            return httpx.Response(200, json=self.messages[path.split("/")[-1]])
        return httpx.Response(404, json={"error": {"message": "unknown"}})

    def api_calls(self):
        return [r for r in self.requests if "gmail.googleapis.com" in str(r.url)]


@pytest.fixture
def google(monkeypatch, tmp_path):
    for name in ("MAIL_TOKEN_KEY", "MONEY_TOKEN_KEY", "MAIL_REDIRECT_URI", "MAIL_LABEL", "MAIL_RAW_DAYS",
                 "MAIL_GOOGLE_TESTING", "MAIL_MODEL_FALLBACK", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("OAUTH_REDIRECT_URI", "https://app.example/auth/google/callback")
    monkeypatch.setenv("MAIL_TOKEN_KEY", KEY)
    monkeypatch.setenv("MAIL_ENABLED", "true")
    monkeypatch.setenv("TZ", "America/New_York")
    fake = FakeGoogle()
    monkeypatch.setattr(mail, "_client", lambda: httpx.Client(transport=httpx.MockTransport(fake)))
    saved = dict(mail._handlers)
    mail._handlers.clear()
    mail.forget_access()
    mail.last_run.clear()
    yield fake
    mail._handlers.clear()
    mail._handlers.update(saved)
    mail.forget_access()


def _age_bodies():
    conn = sqlite3.connect(os.environ["MIRROR_DB_PATH"])
    conn.execute("UPDATE mail_messages SET raw_until = '2000-01-01T00:00:00Z'")
    conn.commit()
    conn.close()


def connect(fake):
    url, state, verifier = mail.authorization_url()
    return mail.finish("the-code", verifier)


def rows(tmp_path_db=None):
    conn = sqlite3.connect(os.environ["MIRROR_DB_PATH"])
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM mail_messages ORDER BY message_id")]
    finally:
        conn.close()


class TestConsent:
    def test_the_consent_asks_for_gmail_read_alone_with_pkce(self, google):
        url, state, verifier = mail.authorization_url()
        query = parse_qs(urlparse(url).query)
        assert query["scope"] == [mail.SCOPE]
        assert query["include_granted_scopes"] == ["false"]
        assert query["access_type"] == ["offline"] and query["prompt"] == ["consent"]
        assert query["code_challenge_method"] == ["S256"] and verifier not in url
        assert query["redirect_uri"] == ["https://app.example/auth/gmail/callback"]
        assert query["state"] == [state]

    def test_its_own_redirect_uri_wins(self, google, monkeypatch):
        monkeypatch.setenv("MAIL_REDIRECT_URI", "https://other.example/auth/gmail/callback")
        assert mail.redirect_uri() == "https://other.example/auth/gmail/callback"

    def test_without_a_client_or_key_it_says_what_is_missing(self, google, monkeypatch):
        monkeypatch.delenv("GOOGLE_CLIENT_SECRET")
        monkeypatch.delenv("MAIL_TOKEN_KEY")
        with pytest.raises(mail.MailError, match="GOOGLE_CLIENT_SECRET, MAIL_TOKEN_KEY"):
            mail.authorization_url()
        assert mail.status()["state"] == "not_configured"

    def test_money_s_key_will_do(self, google, monkeypatch):
        monkeypatch.delenv("MAIL_TOKEN_KEY")
        monkeypatch.setenv("MONEY_TOKEN_KEY", KEY)
        assert mail.key_configured()

    def test_the_refresh_token_is_stored_sealed(self, google):
        assert connect(google) == {"email": "owner@example.com"}
        with open(os.environ["MIRROR_DB_PATH"], "rb") as fh:
            assert REFRESH.encode() not in fh.read()
        assert mail.unseal(mail.account()["sealed"]) == REFRESH
        exchange = parse_qs(google.requests[0].content.decode())
        assert exchange["code_verifier"] and exchange["redirect_uri"] == ["https://app.example/auth/gmail/callback"]

    def test_a_consent_without_the_gmail_box_ticked_is_refused(self, google):
        google.granted = "openid"
        with pytest.raises(mail.MailError, match="not granted"):
            connect(google)
        assert mail.account() is None

    def test_no_refresh_token_is_refused(self, google):
        google.send_refresh = False
        with pytest.raises(mail.MailError, match="no refresh token"):
            connect(google)

    def test_a_changed_key_says_reconnect(self, google, monkeypatch):
        connect(google)
        monkeypatch.setenv("MAIL_TOKEN_KEY", base64.urlsafe_b64encode(b"z" * 32).decode())
        with pytest.raises(mail.MailError, match="reconnect"):
            mail.unseal(mail.account()["sealed"])

    def test_disconnect_revokes_and_forgets(self, google):
        connect(google)
        assert mail.disconnect() == {"disconnected": True, "revoked": True}
        assert mail.account() is None
        assert any(str(r.url).startswith(mail.REVOKE_URL) for r in google.requests)
        assert mail.status()["state"] == "not_connected"
        assert mail.disconnect() == {"disconnected": False, "revoked": False}

    def test_disconnect_never_ends_the_calendars_connection(self, google, monkeypatch):
        """Google revokes per account and project: revoking Gmail's token took the
        Calendar's with it (review 2026-12-24)."""
        monkeypatch.setattr(mail, "shares_grant", lambda: True)
        connect(google)
        assert mail.disconnect() == {"disconnected": True, "revoked": False}
        assert mail.account() is None and mail.status()["state"] == "not_connected"
        assert not any(str(r.url).startswith(mail.REVOKE_URL) for r in google.requests)

    def test_disconnect_clears_every_kept_body(self, google):
        connect(google)
        google.add("m1", html=RESY_HTML)
        mail.run_once()
        assert rows()[0]["raw"]
        mail.disconnect()
        row = rows()[0]
        assert row["raw"] is None and row["raw_until"] == ""
        assert json.loads(row["fields_json"])[0]["fields"]["restaurant"] == "Lilia"


class TestStatus:
    def test_connected_says_which_label(self, google):
        connect(google)
        status = mail.status()
        assert status["state"] == "connected" and status["email"] == "owner@example.com"
        assert "SuperApp" in status["message"] and status["expires_by"] == ""

    def test_in_testing_it_says_when_google_will_end_it(self, google, monkeypatch):
        monkeypatch.setenv("MAIL_GOOGLE_TESTING", "true")
        connect(google)
        status = mail.status()
        connected = mail._parse_stamp(status["connected_at"])
        assert status["expires_by"] == mail.stamp(connected + timedelta(days=7))
        assert "7 days" in status["message"] and "reconnect by" in status["message"]

    def test_an_expired_token_is_named_plainly(self, google):
        connect(google)
        mail.forget_access()
        google.refresh_error = "invalid_grant"
        with pytest.raises(mail.TokenExpired):
            mail.run_once()
        status = mail.status()
        assert status["state"] == "expired"
        assert "Testing" in status["message"] and "7 days" in status["message"]
        assert status["last_run"]["ok"] is False

    def test_off_says_so(self, google, monkeypatch):
        monkeypatch.setenv("MAIL_ENABLED", "false")
        connect(google)
        assert "MAIL_ENABLED=true" in mail.status()["message"]


class TestOldestFirst:
    def test_a_pass_hands_over_the_oldest_first(self, google, monkeypatch):
        """Gmail lists the newest first, so a booking's change was applied and
        then its first confirmation over it (Dec 23)."""
        connect(google)
        monkeypatch.setattr(mail, "labeled_ids", lambda client, label, known: ["change", "first"])
        read = []
        monkeypatch.setattr(mail, "read_message", lambda client, message_id, label: read.append(message_id))
        mail.run_once()
        assert read == ["first", "change"]


class TestOneLabelOnly:
    def test_only_the_label_is_listed_and_no_query_is_ever_sent(self, google):
        connect(google)
        google.add("m1", html=RESY_HTML)
        google.add("m2", html=RESY_HTML, labels=("INBOX",))
        mail.run_once()
        listed = [r for r in google.api_calls() if r.url.path.endswith("/messages")]
        assert listed and all(r.url.params.get("labelIds") == "Label_7" for r in listed)
        assert all("q" not in r.url.params for r in google.api_calls())
        fetched = {r.url.path.split("/")[-1] for r in google.api_calls() if "/messages/" in r.url.path}
        assert fetched == {"m1"}
        assert [r["message_id"] for r in rows()] == ["m1"]

    def test_a_message_that_lost_the_label_is_not_read(self, google, monkeypatch):
        connect(google)
        google.add("m1", html=RESY_HTML, labels=("INBOX",))
        # Listed under the label (a race), but the message itself no longer carries it.
        monkeypatch.setattr(mail, "labeled_ids", lambda client, label, known: ["m1"])
        mail.run_once()
        assert rows() == []

    def test_the_label_is_found_by_name_and_a_missing_one_is_said(self, google, monkeypatch):
        connect(google)
        monkeypatch.setenv("MAIL_LABEL", "Bookings")
        google.labels.append({"id": "Label_9", "name": "bookings"})
        mail.run_once()
        assert any(r.url.params.get("labelIds") == "Label_9" for r in google.api_calls())
        monkeypatch.setenv("MAIL_LABEL", "Nope")
        with pytest.raises(mail.MailError, match="no Gmail label named “Nope”"):
            mail.run_once()

    def test_a_message_already_read_is_not_fetched_again(self, google):
        connect(google)
        google.add("m1", html=RESY_HTML)
        mail.run_once()
        before = len(google.api_calls())
        mail.run_once()
        new = google.api_calls()[before:]
        assert not [r for r in new if "/messages/" in r.url.path]

    def test_an_old_message_behind_a_full_page_of_read_ones_is_found(self, google, monkeypatch):
        """Listing stopped at the first page with nothing new, so an old email
        labeled by hand was never read (review 2026-12-24)."""
        monkeypatch.setattr(mail, "PAGE_SIZE", 2)
        connect(google)
        for i in range(4):
            google.add("m%d" % i, html=RESY_HTML)
        mail.run_once()
        google.add("old", html=RESY_HTML)
        mail.run_once()
        assert "old" in {r["message_id"] for r in rows()}

    def test_a_long_backlog_is_read_over_several_runs(self, google, monkeypatch):
        monkeypatch.setattr(mail, "MAX_NEW", 2)
        connect(google)
        for i in range(5):
            google.add("m%d" % i, html=RESY_HTML)
        for want in (2, 4, 5):
            mail.run_once()
            assert len(rows()) == want
            # Gmail lists the newest (here m0) first: the oldest are read first, across runs too.
            assert {r["message_id"] for r in rows()} == {"m%d" % i for i in range(5 - want, 5)}

    def test_not_connected_is_a_quiet_no(self, google):
        assert mail.run_once() == "Gmail is not connected"
        assert google.requests == []


class TestWhatIsKept:
    def test_fields_and_id_not_the_body_once_its_days_are_up(self, google, monkeypatch):
        connect(google)
        google.add("m1", html=RESY_HTML, subject="Your reservation at Lilia")
        mail.run_once()
        row = rows()[0]
        assert row["sender"] == "notify@resy.com" and row["kind"] == "reservation" and row["source"] == "jsonld"
        assert json.loads(row["fields_json"])[0]["fields"]["restaurant"] == "Lilia"
        assert row["raw"] and row["raw_until"]
        public = mail.items()[0]
        assert "raw" not in public and "See you" not in json.dumps(public)
        conn = sqlite3.connect(os.environ["MIRROR_DB_PATH"])
        conn.execute("UPDATE mail_messages SET raw_until = '2000-01-01T00:00:00Z'")
        conn.commit()
        conn.close()
        assert mail.prune() == 1
        assert rows()[0]["raw"] is None

    def test_a_failing_run_still_clears_old_bodies(self, google):
        connect(google)
        google.add("m1", html=RESY_HTML)
        mail.run_once()
        _age_bodies()
        google.refresh_error = "invalid_grant"
        mail.forget_access()
        with pytest.raises(mail.TokenExpired):
            mail.run_once()
        assert rows()[0]["raw"] is None

    def test_a_run_while_disconnected_still_clears_old_bodies(self, google):
        connect(google)
        google.add("m1", html=RESY_HTML)
        mail.run_once()
        _age_bodies()
        conn = sqlite3.connect(os.environ["MIRROR_DB_PATH"])
        conn.execute("DELETE FROM mail_account")
        conn.commit()
        conn.close()
        assert mail.run_once() == "Gmail is not connected"
        assert rows()[0]["raw"] is None

    def test_one_message_that_will_not_read_is_skipped_not_fatal(self, google, monkeypatch):
        mail.register("reservation", "spy", lambda item: mail.Outcome("applied"))
        connect(google)
        google.add("m1", html=RESY_HTML)
        google.add("m2", html=RESY_HTML)
        real = mail.read_message

        def flaky(client, message_id, label):
            if message_id == "m1":
                raise mail.MailError("Gmail answered HTTP 404: Not Found for /messages/m1")
            return real(client, message_id, label)

        monkeypatch.setattr(mail, "read_message", flaky)
        note = mail.run_once()
        assert [r["message_id"] for r in rows()] == ["m2"] and rows()[0]["status"] == "applied"
        assert "1 could not be read" in note and mail.last_run["ok"] is True
        monkeypatch.setattr(mail, "read_message", real)
        mail.run_once()
        assert [r["message_id"] for r in rows()] == ["m1", "m2"]

    def test_zero_days_keeps_no_body(self, google, monkeypatch):
        monkeypatch.setenv("MAIL_RAW_DAYS", "0")
        connect(google)
        google.add("m1", html=RESY_HTML)
        mail.run_once()
        assert rows()[0]["raw"] is None

    def test_a_kept_body_can_be_read_again(self, google):
        connect(google)
        google.add("m1", html=RESY_HTML)
        mail.run_once()
        assert mail.reparse("m1")["fields_json"] == rows()[0]["fields_json"]

    def test_a_reparse_that_finds_the_same_booking_leaves_it_applied_and_its_days_as_they_were(self, google):
        """BRIEF Nov 15: a reparse has no headers to verify, so an applied booking
        became a draft, and the body's days started again."""
        mail.register("reservation", "test", lambda item: mail.Outcome("applied", "done"))
        connect(google)
        google.add("m1", html=RESY_HTML)
        mail.run_once()
        before = rows()[0]
        assert before["status"] == "applied"
        conn = sqlite3.connect(os.environ["MIRROR_DB_PATH"])
        conn.execute("UPDATE mail_messages SET raw_until = '2099-01-02T00:00:00Z'")
        conn.commit()
        conn.close()
        again = mail.reparse("m1")
        after = rows()[0]
        assert again["status"] == after["status"] == "applied" and after["result"] == "test: done"
        assert after["raw_until"] == "2099-01-02T00:00:00Z"

    def test_a_reparse_that_finds_something_new_is_a_draft(self, google):
        mail.register("reservation", "test", lambda item: mail.Outcome("applied", "done"))
        connect(google)
        google.add("m1", html=RESY_HTML)
        mail.run_once()
        conn = sqlite3.connect(os.environ["MIRROR_DB_PATH"])
        conn.execute("UPDATE mail_messages SET raw = replace(raw, 'Lilia', 'Via Carota')")
        conn.commit()
        conn.close()
        assert mail.reparse("m1")["status"] == "draft"


class TestConsumers:
    def test_markup_is_handed_to_its_kind_s_handler_and_applied(self, google):
        seen = []
        mail.register("reservation", "test", lambda item: seen.append(item) or mail.Outcome("applied", "done"))
        connect(google)
        google.add("m1", html=RESY_HTML)
        note = mail.run_once()
        assert seen[0].fields["restaurant"] == "Lilia" and seen[0].source == "jsonld" and not seen[0].confirmed
        assert rows()[0]["status"] == "applied" and rows()[0]["result"] == "test: done"
        assert "1 applied" in note

    def test_a_kind_nobody_handles_is_stored_then_handed_over_later(self, google):
        connect(google)
        google.add("m1", text="Order #112-1234567-7654321 Order Total: $5.00", sender="auto-confirm@amazon.com",
                   subject="Your Amazon.com order")
        mail.run_once()
        assert rows()[0]["status"] == "stored" and rows()[0]["source"] == "amazon"
        mail.register("order", "money", lambda item: mail.Outcome("applied"))
        mail.run_once()
        assert rows()[0]["status"] == "applied"

    def test_no_match_is_asked_again(self, google):
        answers = [mail.Outcome("no_match", "no night"), mail.Outcome("applied", "booked")]
        mail.register("reservation", "dining", lambda item: answers.pop(0))
        connect(google)
        google.add("m1", html=RESY_HTML)
        mail.run_once()
        assert rows()[0]["status"] == "no_match"
        mail.run_once()
        assert rows()[0]["status"] == "applied"

    def test_a_failing_handler_does_not_stop_the_others(self, google):
        def boom(item):
            raise RuntimeError("x")

        mail.register("reservation", "a", boom)
        mail.register("reservation", "b", lambda item: mail.Outcome("applied", "ok"))
        connect(google)
        google.add("m1", html=RESY_HTML)
        mail.run_once()
        assert rows()[0]["status"] == "failed"
        assert "a: failed" in rows()[0]["result"] and "b: ok" in rows()[0]["result"]

    def test_a_failed_handler_is_asked_again_and_the_one_that_worked_is_not(self, google):
        calls = {"a": 0, "b": 0}

        def flaky(item):
            calls["a"] += 1
            if calls["a"] == 1:
                raise RuntimeError("database is locked")
            return mail.Outcome("applied", "ok")

        def steady(item):
            calls["b"] += 1
            return mail.Outcome("applied", "ok")

        mail.register("reservation", "a", flaky)
        mail.register("reservation", "b", steady)
        connect(google)
        google.add("m1", html=RESY_HTML)
        mail.run_once()
        mail.run_once()
        mail.run_once()
        assert rows()[0]["status"] == "applied" and calls == {"a": 2, "b": 1}

    def test_a_handler_that_always_fails_is_given_up_on(self, google, monkeypatch):
        monkeypatch.setattr(mail, "MAX_READ_ATTEMPTS", 3)
        calls = []

        def boom(item):
            calls.append(1)
            raise RuntimeError("x")

        mail.register("reservation", "a", boom)
        connect(google)
        google.add("m1", html=RESY_HTML)
        for _ in range(8):
            mail.run_once()
        assert len(calls) == 4 and rows()[0]["status"] == "failed"          # the first, then three more

    def test_two_bookings_in_one_email_each_find_their_night(self, google):
        """One that matched made the whole email "applied", and the other was
        never asked about again (review 2026-12-24)."""
        planned, seen = {"Lilia"}, []

        def handler(item):
            seen.append(item.fields["restaurant"])
            return mail.Outcome("applied", item.fields["restaurant"]) if item.fields["restaurant"] in planned \
                else mail.Outcome("no_match", "no night")

        mail.register("reservation", "dining", handler)
        connect(google)
        google.add("m1", html=RESY_HTML + RESY_HTML.replace("Lilia", "Misi"))
        mail.run_once()
        assert rows()[0]["status"] == "no_match" and seen == ["Lilia", "Misi"]
        planned.add("Misi")
        mail.run_once()
        assert rows()[0]["status"] == "applied" and seen == ["Lilia", "Misi", "Misi"]
        assert "Lilia" in rows()[0]["result"] and "Misi" in rows()[0]["result"]
        found = mail.items()[0]["found"]
        assert len(found) == 2 and not any("done" in entry for entry in found)

    def test_what_a_half_failed_email_settled_still_counts_as_the_later_word(self, google):
        def handler(item):
            if item.fields["restaurant"] == "Misi":
                raise RuntimeError("x")
            return mail.Outcome("applied")

        mail.register("reservation", "dining", handler)
        connect(google)
        google.add("m1", html=RESY_HTML + RESY_HTML.replace("Lilia", "Misi"))
        mail.run_once()
        assert rows()[0]["status"] == "failed"
        older = mail.Item("m0", "reservation", {}, "jsonld", "", "", "2000-01-01T00:00:00Z", False)
        assert mail.superseded(older, lambda f: f["restaurant"] == "Lilia")
        assert not mail.superseded(older, lambda f: f["restaurant"] == "Misi")

    def test_a_message_that_stops_the_app_is_left_alone_after_two_tries(self, google, monkeypatch):
        """Nothing was written before parsing, so it was read again at every
        start and stopped the app each time (review 2026-12-24)."""
        class Killed(BaseException):
            pass

        tries = []

        def killed(*a, **k):
            tries.append(1)
            raise Killed()

        connect(google)
        google.add("m1", html=RESY_HTML)
        real = mail._ingest
        monkeypatch.setattr(mail, "_ingest", killed)
        for _ in range(2):
            with pytest.raises(Killed):
                mail.run_once()
        google.add("m2", html=RESY_HTML)
        monkeypatch.setattr(mail, "_ingest", lambda message, *a: killed() if message["id"] == "m1" else real(message, *a))
        mail.run_once()
        got = {r["message_id"]: r for r in rows()}
        assert len(tries) == 2 and got["m1"]["status"] == "failed" and "left alone" in got["m1"]["result"]
        assert got["m2"]["status"] == "stored"

    def test_a_parse_that_only_fails_is_tried_again(self, google, monkeypatch):
        connect(google)
        google.add("m1", html=RESY_HTML)
        real = mail._ingest

        def error(*a, **k):
            raise ValueError("x")

        monkeypatch.setattr(mail, "_ingest", error)
        for _ in range(3):
            try:
                mail.run_once()
            except ValueError:
                pass
        monkeypatch.setattr(mail, "_ingest", real)
        mail.run_once()
        assert rows()[0]["status"] == "stored"

    def test_markup_from_a_spoofed_sender_is_a_draft_not_applied(self, google):
        seen = []
        mail.register("reservation", "dining", lambda item: seen.append(item) or mail.Outcome("applied", "ok"))
        connect(google)
        # The From line says Resy; Gmail found no signature for it and DMARC failed.
        google.add("m1", html=RESY_HTML, sender="Resy <notify@resy.com>",
                   auth="mx.google.com; dkim=none; spf=fail smtp.mailfrom=x@evil.example; "
                        "dmarc=fail (p=REJECT) header.from=resy.com")
        # No Authentication-Results at all.
        google.add("m2", html=RESY_HTML, sender="Resy <notify@resy.com>", auth=None)
        # A forged verdict below Gmail's own: only Gmail's counts.
        google.add("m3", html=RESY_HTML, sender="Resy <notify@resy.com>",
                   auth=["mx.google.com; dkim=fail header.i=@resy.com; dmarc=fail header.from=resy.com",
                         "mx.google.com; dkim=pass header.i=@resy.com; dmarc=pass header.from=resy.com"])
        # Signed, but by somebody else's domain.
        google.add("m4", html=RESY_HTML, sender="Resy <notify@resy.com>",
                   auth="mx.google.com; dkim=pass header.i=@evil.example; dmarc=fail header.from=resy.com")
        # Genuinely signed, but not a booking sender.
        google.add("m5", html=RESY_HTML, sender="Totally Resy <x@evil.example>")
        # A perfect verdict in a message that never arrived by SMTP (imported or appended): Gmail
        # wrote no trace above it, so its maker wrote it (BRIEF Nov 15).
        google.add("m6", html=RESY_HTML, sender="Resy <notify@resy.com>", delivered=False)
        mail.run_once()
        assert seen == []
        assert {r["message_id"]: r["status"] for r in rows()} == {f"m{i}": "draft" for i in range(1, 7)}
        assert "could not verify" in rows()[0]["result"] and "not a known booking sender" in rows()[4]["result"]
        assert mail.apply_draft("m1")["status"] == "applied" and seen[0].confirmed is True

    def test_markup_from_a_genuine_sender_is_applied(self, google):
        seen = []
        mail.register("reservation", "dining", lambda item: seen.append(item) or mail.Outcome("applied", "ok"))
        connect(google)
        google.add("m1", html=RESY_HTML, sender="Resy <notify@email.resy.com>",
                   auth="mx.google.com; dkim=pass header.i=@resy.com header.s=k1; dmarc=fail header.from=x")
        google.add("m2", html=RESY_HTML, sender="Resy <notify@resy.com>",
                   auth="mx.google.com; dkim=pass header.i=@sendgrid.net; "
                        "dmarc=pass (p=REJECT sp=REJECT dis=NONE) header.from=resy.com")
        mail.run_once()
        assert [r["status"] for r in rows()] == ["applied", "applied"] and len(seen) == 2

    def test_a_known_sender_s_wording_needs_the_same_proof(self, google):
        mail.register("order", "money", lambda item: mail.Outcome("applied"))
        connect(google)
        google.add("m1", text="Order #112-1234567-7654321 Order Total: $5.00", sender="auto-confirm@amazon.com",
                   subject="Your Amazon.com order", auth=None)
        mail.run_once()
        assert rows()[0]["source"] == "amazon" and rows()[0]["status"] == "draft"

    def test_an_unknown_kind_cannot_be_registered(self):
        with pytest.raises(ValueError):
            mail.register("spaceship", "x", lambda item: None)


class TestTheModel:
    def _model(self, monkeypatch, reply):
        from core import llm

        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
        calls = []

        def fake_claude(prompt, max_tokens, config, model=None, effort=None, **kw):
            calls.append(model)
            return reply

        monkeypatch.setattr(llm, "call_claude", fake_claude)
        return calls

    def test_what_the_model_read_is_a_draft_until_the_owner_applies_it(self, google, monkeypatch):
        calls = self._model(monkeypatch, [{"kind": "reservation",
                                           "fields": {"restaurant": "Via Carota", "date": "2026-11-30",
                                                      "time": "19:00"}}])
        seen = []
        mail.register("reservation", "dining", lambda item: seen.append(item) or mail.Outcome("applied", "ok"))
        connect(google)
        google.add("m1", html="<p>We look forward to seeing you</p>", sender="host@viacarota.example")
        mail.run_once()
        from core import llm

        assert calls == [llm.PERSONAL_MODEL] and llm.PERSONAL_MODEL.startswith("claude-haiku")
        assert rows()[0]["status"] == "draft" and seen == []
        assert mail.apply_draft("m1")["status"] == "applied"
        assert seen[0].confirmed is True and seen[0].fields["restaurant"] == "Via Carota"

    def _cut(self, monkeypatch, items):
        from core import llm

        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
        calls = []

        def cut(*a, **k):
            calls.append(1)
            raise llm.AnswerCutOff(items)

        monkeypatch.setattr(llm, "call_claude", cut)
        return calls

    def test_an_answer_cut_off_is_not_asked_for_again(self, google, monkeypatch):
        """The same request is cut at the same place: it was sent up to 12 times (review Dec 24)."""
        calls = self._cut(monkeypatch, [])
        connect(google)
        google.add("m1", html="<p>Thanks for your order</p>", sender="shop@example.com")
        mail.run_once()
        mail.run_once()
        assert len(calls) == 1 and rows()[0]["status"] == "failed" and "cut off" in rows()[0]["result"]

    def test_what_was_finished_before_the_cut_is_a_draft_that_says_so(self, google, monkeypatch):
        calls = self._cut(monkeypatch, [{"kind": "reservation",
                                         "fields": {"restaurant": "Via Carota", "date": "2026-11-30"}}])
        connect(google)
        google.add("m1", html="<p>Your bookings</p>", sender="host@viacarota.example")
        mail.run_once()
        mail.run_once()
        assert len(calls) == 1 and rows()[0]["status"] == "draft" and "may be more" in rows()[0]["result"]

    def test_a_cut_answer_gets_its_years_right_too(self, google, monkeypatch):
        monkeypatch.setattr(mail, "_received_day", lambda received: date(2026, 12, 30))
        self._cut(monkeypatch, [{"kind": "order", "fields": {"order_number": "7", "expected": "2026-01-05"}}])
        connect(google)
        google.add("m1", html="<p>Order 7</p><p>Arriving Jan 5</p>", sender="hello@shop.example")
        mail.run_once()
        assert json.loads(rows()[0]["fields_json"])[0]["fields"]["expected"] == "2027-01-05"

    @pytest.mark.parametrize("word", ["canceled", "Cancelled", "CANCELED"])
    def test_a_cancellation_reads_the_same_however_it_is_spelled(self, word):
        found = mail.mail_extract.from_model("a@b.com", "s", "t", None, lambda prompt: [
            {"kind": "reservation", "fields": {"restaurant": "Lilia", "date": "2026-11-30", "status": word}},
            {"kind": "lodging", "fields": {"name": "Hotel", "status": word}}])
        assert [f["status"] for _, f in found] == ["cancelled", "cancelled"]

    def test_the_model_answers_in_its_schema_with_thinking_off(self, google, monkeypatch):
        """AI model review, Nov 19, items 7 and 8: extraction is structured output,
        and Haiku's thinking (and its 2,048-token room) is off for it."""
        from core import llm

        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
        seen = []

        def fake_claude(prompt, max_tokens, config, model=None, effort=None, **kw):
            seen.append(dict(kw, max_tokens=max_tokens))
            return []

        monkeypatch.setattr(llm, "call_claude", fake_claude)
        connect(google)
        google.add("m1", html="<p>We look forward to seeing you</p>", sender="host@viacarota.example")
        mail.run_once()
        assert seen == [{"schema": mail.mail_extract.MODEL_SCHEMA, "thinking": False, "whole": True,
                         "max_tokens": mail.MODEL_MAX_TOKENS}]

    def test_every_model_call_is_in_ai_log(self, google, monkeypatch):
        self._model(monkeypatch, [])
        connect(google)
        google.add("m1", html="<p>Nothing to see</p>", sender="a@b.example")
        mail.run_once()
        from core import ai_log

        logged = ai_log.recent(10, feature="mail")
        assert len(logged) == 1 and logged[0]["model"].startswith("claude-haiku")
        assert rows()[0]["status"] == "nothing"

    def test_disconnect_deletes_the_email_text_the_model_was_sent(self, google, monkeypatch):
        """review Nov 15 F2 (decided): ai_log kept the prompt, the email's first 6,000
        characters, after Disconnect said every kept body was cleared."""
        self._model(monkeypatch, [])
        connect(google)
        google.add("m1", html="<p>Your table for two is confirmed, note 7781</p>", sender="a@b.example")
        mail.run_once()
        from core import ai_log, records

        ai_log.record("capture", "m", "not mail", "", 1, "ok")
        mail.disconnect()
        conn = records.connect()
        try:
            prompts = [(r[0], r[1]) for r in conn.execute("SELECT feature, prompt FROM ai_log")]
        finally:
            conn.close()
        # The rows stay, blanked, so their dollars still count (review Nov 20, L1).
        assert sorted(f for f, _ in prompts) == ["capture", "mail"]
        assert not any("7781" in p for _, p in prompts)

    def test_a_read_the_model_could_not_make_is_tried_again_next_run(self, google, monkeypatch):
        """review Nov 15 F3: over the hourly budget (or Anthropic down), the message was
        stored `failed`, counted as known, and never read again."""
        from core import llm

        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
        replies = [llm.ProviderError("the hourly limit for personal-data calls is reached; try again later"),
                   [{"kind": "reservation", "fields": {"restaurant": "Via Carota", "date": "2026-11-30",
                                                       "time": "19:00"}}]]

        def fake_claude(prompt, max_tokens, config, model=None, effort=None, **kw):
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        monkeypatch.setattr(llm, "call_claude", fake_claude)
        connect(google)
        google.add("m1", html="<p>We look forward to seeing you</p>", sender="host@viacarota.example")
        mail.run_once()
        assert rows()[0]["status"] == "unread" and "try 1 of" in rows()[0]["result"]
        mail.run_once()
        row = rows()[0]
        assert row["status"] == "draft" and json.loads(row["fields_json"])[0]["fields"]["restaurant"] == "Via Carota"

    def test_a_claude_timeout_is_unread_and_tried_again(self, google, monkeypatch):
        """Review Nov 20, M3: an httpx timeout was not a ProviderError, so the message
        was `failed` on its first try and never read again."""
        import httpx

        from core import llm

        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")

        def slow(url, headers=None, json=None, timeout=None):
            raise httpx.ReadTimeout("The read operation timed out")

        monkeypatch.setattr(llm.httpx, "post", slow)
        connect(google)
        google.add("m1", html="<p>We look forward to seeing you</p>", sender="host@viacarota.example")
        mail.run_once()
        row = rows()[0]
        assert row["status"] == "unread" and "try 1 of" in row["result"]

    def test_a_refusal_is_final_not_unread(self, google, monkeypatch):
        """A refusal is an answer: asking again gets the same one and spends a call
        (AI model review, Nov 19, item 7). Failed at once, saying why, never retried."""
        from core import llm

        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
        asked = []

        def declines(prompt, max_tokens, config, model=None, effort=None, **kw):
            asked.append(1)
            raise llm.ClaudeRefusal({"stop_reason": "refusal"})

        monkeypatch.setattr(llm, "call_claude", declines)
        connect(google)
        google.add("m1", html="<p>We look forward to seeing you</p>", sender="host@viacarota.example")
        for _ in range(3):
            mail.run_once()
        row = rows()[0]
        assert len(asked) == 1
        assert row["status"] == "failed" and "Claude declined to read it" in row["result"]

    def test_the_retries_are_bounded(self, google, monkeypatch):
        from core import llm

        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
        asked = []

        def down(prompt, max_tokens, config, model=None, effort=None, **kw):
            asked.append(1)
            raise llm.ProviderError("Anthropic is down", 529)

        monkeypatch.setattr(llm, "call_claude", down)
        connect(google)
        google.add("m1", html="<p>We look forward to seeing you</p>", sender="host@viacarota.example")
        for _ in range(mail.MAX_READ_ATTEMPTS + 3):
            mail.run_once()
        assert len(asked) == mail.MAX_READ_ATTEMPTS
        assert rows()[0]["status"] == "failed" and "after {} of".format(mail.MAX_READ_ATTEMPTS) in rows()[0]["result"]

    def test_the_daily_dollar_cap_is_not_a_try(self, google, monkeypatch):
        """Review Nov 20, M2: the cap lasts until midnight, and counting each refused
        run as a try failed the message for good after 3 hours."""
        from core import llm

        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
        capped = [True]

        def claude(prompt, max_tokens, config, model=None, effort=None, **kw):
            if capped[0]:
                raise llm.SpendCapReached("today's Claude spending has reached the daily cap", 429)
            return [{"kind": "reservation", "fields": {"restaurant": "Via Carota", "date": "2026-11-30",
                                                       "time": "19:00"}}]

        monkeypatch.setattr(llm, "call_claude", claude)
        connect(google)
        google.add("m1", html="<p>We look forward to seeing you</p>", sender="host@viacarota.example")
        for _ in range(mail.MAX_READ_ATTEMPTS + 3):
            mail.run_once()
        row = rows()[0]
        assert row["status"] == "unread" and row["read_attempts"] == 0
        assert "waiting for tomorrow" in row["result"]
        capped[0] = False                             # midnight
        mail.run_once()
        assert rows()[0]["status"] == "draft"

    def test_an_unread_message_past_its_days_is_failed(self, google, monkeypatch):
        from core import llm

        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
        monkeypatch.setattr(llm, "call_claude", lambda *a, **k: (_ for _ in ()).throw(llm.ProviderError("down")))
        connect(google)
        google.add("m1", html="<p>We look forward to seeing you</p>", sender="host@viacarota.example")
        mail.run_once()
        conn = sqlite3.connect(os.environ["MIRROR_DB_PATH"])
        conn.execute("UPDATE mail_messages SET created_at = '2000-01-01T00:00:00Z'")
        conn.commit()
        conn.close()
        mail.run_once()
        assert rows()[0]["status"] == "failed" and rows()[0]["result"].startswith("could not be read in")

    def test_markup_never_reaches_the_model(self, google, monkeypatch):
        calls = self._model(monkeypatch, [])
        connect(google)
        google.add("m1", html=RESY_HTML)
        mail.run_once()
        assert calls == []

    def test_switched_off_or_without_a_key_no_model_is_asked(self, google, monkeypatch):
        calls = self._model(monkeypatch, [])
        monkeypatch.setenv("MAIL_MODEL_FALLBACK", "false")
        connect(google)
        google.add("m1", html="<p>Hello</p>", sender="a@b.example")
        mail.run_once()
        assert calls == [] and rows()[0]["status"] == "nothing"

    def test_ignore(self, google, monkeypatch):
        self._model(monkeypatch, [{"kind": "order", "fields": {"order_number": "9"}}])
        connect(google)
        google.add("m1", html="<p>Order 9</p>", sender="a@b.example")
        mail.run_once()
        assert mail.ignore("m1")["status"] == "ignored"
        assert mail.items("draft") == []


class TestSchedule:
    def test_off_unless_enabled(self, monkeypatch):
        monkeypatch.setenv("MAIL_ENABLED", "false")
        assert mail.start_scheduler() is None

    def test_every_fifteen_minutes_and_recorded_like_other_jobs(self, monkeypatch, tmp_path):
        from core import schedules

        monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
        monkeypatch.setenv("MAIL_ENABLED", "true")
        schedules.reset()
        try:
            scheduler = mail.start_scheduler()
            job = scheduler.jobs[mail.JOB_ID]
            assert job.trigger == "interval" and job.kwargs == {"minutes": 15} and job.feature == "mail"
            assert scheduler.recorder is not None
        finally:
            mail.stop_scheduler()
            schedules.reset()
