"""The one channel for things that fail quietly.

Nothing here could tell you something had broken. The scheduler catches every
exception so one bad job cannot stop the others — correct, and it means a job
can fail every six hours for a week with the only trace a line in `docker logs`.

What is tested here is mostly restraint. A channel that cries wolf gets muted,
and a muted channel is worse than none because you believe you have one.
"""

from __future__ import annotations

import pytest

from core import notify


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    notify.reset()
    monkeypatch.delenv("NOTIFY_URL", raising=False)
    monkeypatch.delenv("NOTIFY_TOKEN", raising=False)
    yield
    notify.reset()


class TestBeingUnconfiguredIsNormal:
    def test_it_is_off_until_a_url_is_set(self):
        assert notify.configured() is False
        assert notify.send("t", "b") is False

    def test_it_says_so_once_rather_than_failing_repeatedly(self):
        assert "off" in notify.describe()

    def test_it_never_prints_the_url(self, monkeypatch):
        """An ntfy topic *is* the credential — anyone who knows it can read and
        post to it. The host is enough to confirm it is pointed somewhere."""
        monkeypatch.setenv("NOTIFY_URL", "https://ntfy.sh/a-private-topic-name")
        described = notify.describe()
        assert "ntfy.sh" in described
        assert "a-private-topic-name" not in described


class TestItOnlySpeaksOnTransitions:
    """The whole anti-noise mechanism. A job failing every six hours has to
    produce one message, not four a day."""

    def test_a_first_failure_is_news(self):
        assert notify.state_changed("job:x", False) is True

    def test_a_first_success_is_not(self):
        assert notify.state_changed("job:x", True) is False

    def test_the_same_failure_repeated_stays_quiet(self):
        notify.state_changed("job:x", False)
        assert [notify.state_changed("job:x", False) for _ in range(5)] == [False] * 5

    def test_recovery_is_news(self):
        notify.state_changed("job:x", False)
        assert notify.state_changed("job:x", True) is True

    def test_continued_success_is_not(self):
        notify.state_changed("job:x", False)
        notify.state_changed("job:x", True)
        assert notify.state_changed("job:x", True) is False

    def test_it_flips_back(self):
        assert notify.state_changed("job:x", False) is True
        assert notify.state_changed("job:x", True) is True
        assert notify.state_changed("job:x", False) is True

    def test_two_jobs_do_not_share_a_state(self):
        assert notify.state_changed("job:a", False) is True
        assert notify.state_changed("job:b", False) is True

    def test_a_problem_left_unfixed_speaks_again_eventually(self, monkeypatch):
        """Silence forever is its own failure mode: a thing you never fixed
        should say so again a day later, not disappear."""
        import time

        notify.state_changed("job:x", False)
        real = time.time
        monkeypatch.setattr(time, "time", lambda: real() + notify.REMIND_AFTER_SECONDS + 1)
        assert notify.state_changed("job:x", False) is True
        # And then goes quiet again from the new mark.
        assert notify.state_changed("job:x", False) is False


class TestAnAlertThatDidNotGoOutIsNotAnAlert:
    """The transition *is* the alert, and `state_changed` consumed it on being
    asked — before anything had been sent. So a send that failed still filed
    the flip as announced, and nothing was attempted again for a day."""

    def test_a_failed_send_leaves_the_transition_unspent(self, monkeypatch):
        sent = []
        monkeypatch.setattr(notify, "send",
                            lambda *a, **k: (sent.append(a[0]), False)[1])

        for _ in range(3):
            assert notify.announce("job:x", False, "down", "body") is False
        # Every run tried again, rather than one try and silence.
        assert len(sent) == 3
        assert notify._state.get("job:x") is None

    def test_a_delivered_send_does_spend_it(self, monkeypatch):
        sent = []
        monkeypatch.setattr(notify, "send",
                            lambda *a, **k: (sent.append(a[0]), True)[1])

        assert notify.announce("job:x", False, "down", "body") is True
        for _ in range(3):
            assert notify.announce("job:x", False, "down", "body") is False
        assert len(sent) == 1, "a delivered alert repeated itself"

    def test_it_retries_until_it_gets_through_then_stops(self, monkeypatch):
        sent, up = [], []
        monkeypatch.setattr(notify, "send",
                            lambda *a, **k: (sent.append(a[0]), bool(up))[1])

        notify.announce("job:x", False, "down", "body")   # ntfy down
        notify.announce("job:x", False, "down", "body")   # still down
        up.append(True)
        assert notify.announce("job:x", False, "down", "body") is True
        notify.announce("job:x", False, "down", "body")
        assert len(sent) == 3, "it kept shouting after getting through"

    def test_a_recovery_is_not_announced_for_a_failure_nobody_heard(self, monkeypatch):
        """Nothing to recover *from*. Saying "working again" about a failure
        that was never delivered is a message with no antecedent."""
        monkeypatch.setattr(notify, "send", lambda *a, **k: False)
        notify.announce("job:x", False, "down", "body")

        sent = []
        monkeypatch.setattr(notify, "send",
                            lambda *a, **k: (sent.append(a[0]), True)[1])
        assert notify.announce("job:x", True, "working again", "body") is False
        assert sent == []

    def test_should_speak_remembers_nothing(self):
        """The split that makes the rest of this possible."""
        assert notify.should_speak("job:x", False) is True
        assert notify.should_speak("job:x", False) is True
        assert notify._state.get("job:x") is None
        notify.record("job:x", False)
        assert notify.should_speak("job:x", False) is False


class TestSendingCannotBreakTheCaller:
    """It is called from inside the scheduler's job wrapper. A notifier that can
    break the job it reports on is worse than no notifier."""

    def test_a_dead_endpoint_is_false_not_an_exception(self, monkeypatch):
        monkeypatch.setenv("NOTIFY_URL", "http://127.0.0.1:9/nothing-listens-here")
        assert notify.send("t", "b") is False

    def test_a_refusing_endpoint_is_false_not_an_exception(self, monkeypatch):
        import httpx

        monkeypatch.setenv("NOTIFY_URL", "https://example.test/hook")
        monkeypatch.setattr(httpx, "post",
                            lambda *a, **k: httpx.Response(503, request=httpx.Request("POST", "https://example.test/hook")))
        assert notify.send("t", "b") is False

    def test_anything_raising_inside_httpx_is_swallowed(self, monkeypatch):
        import httpx

        monkeypatch.setenv("NOTIFY_URL", "https://example.test/hook")

        def boom(*a, **k):
            raise RuntimeError("dns exploded")

        monkeypatch.setattr(httpx, "post", boom)
        assert notify.send("t", "b") is False


class TestWhatGoesOnTheWire:
    def _capture(self, monkeypatch):
        import httpx

        sent = {}

        def fake_post(url, content=None, headers=None, timeout=None):
            sent.update(url=url, content=content, headers=headers, timeout=timeout)
            return httpx.Response(200, request=httpx.Request("POST", url))

        monkeypatch.setattr(httpx, "post", fake_post)
        return sent

    def test_the_title_and_body_travel_the_way_ntfy_expects(self, monkeypatch):
        monkeypatch.setenv("NOTIFY_URL", "https://ntfy.sh/topic")
        sent = self._capture(monkeypatch)
        notify.send("Calendar sync is failing", "google_calendar_sync — HttpError: 401")
        assert sent["headers"]["Title"] == "Calendar sync is failing"
        assert sent["content"] == b"google_calendar_sync \xe2\x80\x94 HttpError: 401"

    def test_a_token_becomes_a_bearer_header(self, monkeypatch):
        monkeypatch.setenv("NOTIFY_URL", "https://ntfy.example/topic")
        monkeypatch.setenv("NOTIFY_TOKEN", "tk_live_xyz")
        sent = self._capture(monkeypatch)
        notify.send("t", "b")
        assert sent["headers"]["Authorization"] == "Bearer tk_live_xyz"

    def test_no_token_means_no_authorization_header(self, monkeypatch):
        monkeypatch.setenv("NOTIFY_URL", "https://ntfy.example/topic")
        sent = self._capture(monkeypatch)
        notify.send("t", "b")
        assert "Authorization" not in sent["headers"]

    def test_it_does_not_wait_long(self, monkeypatch):
        """Called from the scheduler thread. A hung endpoint must not hold a
        job open."""
        monkeypatch.setenv("NOTIFY_URL", "https://ntfy.example/topic")
        sent = self._capture(monkeypatch)
        notify.send("t", "b")
        assert sent["timeout"] <= 10

    def test_an_enormous_body_is_truncated(self, monkeypatch):
        monkeypatch.setenv("NOTIFY_URL", "https://ntfy.example/topic")
        sent = self._capture(monkeypatch)
        notify.send("t" * 500, "b" * 50000)
        assert len(sent["headers"]["Title"]) <= 200
        assert len(sent["content"]) <= 2000


class TestAgainstARealSocket:
    """Everything above mocks `httpx.post`. This one does not.

    A mocked test proves the arguments are assembled correctly and says nothing
    about whether the bytes on the wire are what the receiver expects. ntfy's
    contract is unusual enough to be worth checking for real: the topic is the
    *path*, the message is the raw body rather than a JSON field, and the title
    and priority are headers. Getting that wrong produces a 200 and a
    notification that says nothing useful.
    """

    def _listener(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        received = {}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                received["body"] = self.rfile.read(length).decode("utf-8")
                received["headers"] = dict(self.headers.items())
                received["path"] = self.path
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass

        # Port 0: the OS picks a free one, so this cannot collide with anything
        # else on the machine or with a parallel test run.
        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, received

    def test_the_bytes_are_what_ntfy_expects(self, monkeypatch):
        server, received = self._listener()
        try:
            port = server.server_address[1]
            monkeypatch.setenv("NOTIFY_URL", "http://127.0.0.1:%d/a-topic" % port)
            monkeypatch.setenv("NOTIFY_TOKEN", "tk_test_value")

            assert notify.send(
                "Nightly backup is failing",
                "nightly_backup (dining) — OSError: disk full",
                priority="high", tags="warning",
            ) is True
        finally:
            server.shutdown()

        assert received["path"] == "/a-topic"
        # The message is the body itself, not a JSON envelope.
        assert received["body"] == "nightly_backup (dining) — OSError: disk full"
        assert received["headers"]["Title"] == "Nightly backup is failing"
        assert received["headers"]["Priority"] == "high"
        assert received["headers"]["Tags"] == "warning"
        assert received["headers"]["Authorization"] == "Bearer tk_test_value"

    def test_a_title_that_is_not_ascii_still_goes(self, monkeypatch):
        """Neon review Nov 22 #13: httpx refuses a header that is not ASCII, so the
        mail job's failure alert (its description quotes the label in curly quotes)
        and any accented restaurant were dropped. ntfy decodes an RFC 2047 title."""
        import email.header

        server, received = self._listener()
        title = "every 15 minutes: read new mail labeled \u201cSuperApp\u201d is failing at Caf\u00e9"
        try:
            port = server.server_address[1]
            monkeypatch.setenv("NOTIFY_URL", "http://127.0.0.1:%d/a-topic" % port)
            assert notify.send(title + "\r\nX-Injected: 1", "b") is True
        finally:
            server.shutdown()
        raw = received["headers"]["Title"]
        assert raw.isascii() and "X-Injected" not in received["headers"]
        decoded = "".join(part.decode(charset) if charset else part
                          for part, charset in email.header.decode_header(raw))
        assert decoded == title + " X-Injected: 1"

    def test_an_em_dash_survives_the_round_trip(self, monkeypatch):
        """Every message this app sends contains one, and a body encoded as
        anything but UTF-8 arrives as mojibake rather than as an error."""
        server, received = self._listener()
        try:
            port = server.server_address[1]
            monkeypatch.setenv("NOTIFY_URL", "http://127.0.0.1:%d/t" % port)
            notify.send("t", "Reddit — 403 Blocked · café")
        finally:
            server.shutdown()
        assert received["body"] == "Reddit — 403 Blocked · café"

    def test_a_server_that_refuses_is_reported_as_false(self, monkeypatch):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class Refuse(BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(401)
                self.end_headers()

            def log_message(self, *a):
                pass

        server = HTTPServer(("127.0.0.1", 0), Refuse)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            monkeypatch.setenv("NOTIFY_URL",
                               "http://127.0.0.1:%d/t" % server.server_address[1])
            assert notify.send("t", "b") is False
        finally:
            server.shutdown()



class TestThePhoneIsAChannelToo:
    """core/push.py arrived on 2026-10-18: a phone with alerts on is a place
    for every section's messages to go, with or without an ntfy topic."""

    def test_a_subscribed_phone_makes_it_configured_and_receives_the_send(self, monkeypatch, tmp_path):
        from core import push

        monkeypatch.delenv("NOTIFY_URL", raising=False)
        monkeypatch.setenv("PUSH_DB_PATH", str(tmp_path / "push.db"))
        monkeypatch.setenv("PUSH_CONTACT", "mailto:me@example.com")
        assert notify.configured() is False                 # no phone, no topic
        push.subscribe({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": "p", "auth": "a"}})
        assert notify.configured() is True
        seen = []
        monkeypatch.setattr(push, "_push", lambda sub, payload, *a: seen.append(payload) or "ok")
        assert notify.send("Books open in 5 min: Rosetta", "10:00", tags="alarm_clock", url="/dining") is True
        assert '"url": "/dining"' in seen[0] and '"tag": "alarm_clock"' in seen[0]

    def test_a_tag_of_its_own_keeps_two_messages_apart_on_the_phone(self, monkeypatch, tmp_path):
        """Without one, the tag is the first of `tags`, and every drop alarm
        shared "alarm_clock": two drops in one minute were one notification."""
        from core import push

        monkeypatch.delenv("NOTIFY_URL", raising=False)
        monkeypatch.setenv("PUSH_DB_PATH", str(tmp_path / "push.db"))
        monkeypatch.setenv("PUSH_CONTACT", "mailto:me@example.com")
        push.subscribe({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": "p", "auth": "a"}})
        seen = []
        monkeypatch.setattr(push, "_push", lambda sub, payload, *a: seen.append(payload) or "ok")
        assert notify.send("Rosetta opens in 2 min", "now", tags="alarm_clock", tag="release-t2-7") is True
        assert '"tag": "release-t2-7"' in seen[0]

    def test_asking_never_creates_a_store(self, monkeypatch, tmp_path):
        monkeypatch.delenv("NOTIFY_URL", raising=False)
        monkeypatch.setenv("PUSH_DB_PATH", str(tmp_path / "never.db"))
        assert notify.configured() is False
        assert not (tmp_path / "never.db").exists()


def test_send_passes_the_person_to_push(monkeypatch):
    from core import notify, push

    seen = {}
    monkeypatch.setattr(notify, "_phones", lambda: True)
    monkeypatch.setattr(notify, "_url", lambda: "")
    monkeypatch.setattr(push, "send", lambda *a, **k: seen.update(k) or {"sent": 1})
    assert notify.send("t", "b", kind="trip", person=push.OWNER) is True
    assert seen["person"] == push.OWNER


class TestACallerThatTriesAgain:
    """`retry` (a table's release, each minute): ntfy taking the message is not the phone having it."""

    def test_a_silent_phone_is_not_sent_and_ntfy_is_not_told_twice(self, monkeypatch):
        from core import push

        outcomes = [{"sent": 0, "failed": 1}, {"sent": 0, "failed": 1}, {"sent": 1, "failed": 0}]
        posts = []
        monkeypatch.setattr(notify, "_phones", lambda: True)
        monkeypatch.setattr(notify, "_post", lambda *a: posts.append(a) or True)
        monkeypatch.setattr(push, "send", lambda *a, **k: outcomes.pop(0))
        said = [notify.send("Lilia opens in 2 min", "now", tag="release-t2-1", retry=True) for _ in range(3)]
        assert said == [False, False, True] and len(posts) == 1
        # The next message under that tag is a new one.
        outcomes.append({"sent": 1, "failed": 0})
        assert notify.send("Lilia opens in 2 min", "now", tag="release-t2-1", retry=True) and len(posts) == 2

    def test_no_phone_for_it_leaves_ntfy_as_the_answer(self, monkeypatch):
        from core import push

        monkeypatch.setattr(notify, "_phones", lambda: True)
        monkeypatch.setattr(notify, "_post", lambda *a: True)
        monkeypatch.setattr(push, "send", lambda *a, **k: {"skipped": "every phone has switched this kind of alert off"})
        assert notify.send("x", "y", tag="t", retry=True) is True
