"""Web Push from the server: keys that persist, subscriptions kept and
dropped, one-off messages sent once, and a notifier that never raises.

The push service is never reached: `_push` is replaced where delivery is not
the point, and the real `_push` is exercised against a `webpush` double that
answers as the service would — including the 410 that means "this phone
unsubscribed", which must drop the subscription rather than retry forever.
"""

import pytest

from core import push


@pytest.fixture(autouse=True)
def own_store(tmp_path, monkeypatch):
    monkeypatch.setenv("PUSH_DB_PATH", str(tmp_path / "push.db"))
    monkeypatch.setenv("PUSH_CONTACT", "mailto:me@example.com")
    monkeypatch.setattr(push, "RETRY_PAUSE", 0)


SUB = {"endpoint": "https://web.push.apple.com/QW4g", "keys": {"p256dh": "BPp", "auth": "aY"}}


class TestKeysAndContact:
    def test_the_pair_is_made_once_and_kept(self):
        first = push.keys()
        assert first["private_pem"].startswith("-----BEGIN PRIVATE KEY-----")
        assert len(first["public_key"]) == 87          # a 65-byte uncompressed P-256 point, base64url
        assert push.keys() == first

    def test_contact_falls_back_to_the_access_email(self, monkeypatch):
        monkeypatch.delenv("PUSH_CONTACT")
        monkeypatch.setenv("CF_ACCESS_ALLOWED_EMAILS", "me@example.com, partner@example.com")
        assert push.contact() == "mailto:me@example.com"
        monkeypatch.setenv("PUSH_CONTACT", "someone@example.org")
        assert push.contact() == "mailto:someone@example.org"
        monkeypatch.delenv("PUSH_CONTACT")
        monkeypatch.delenv("CF_ACCESS_ALLOWED_EMAILS")
        assert push.contact() is None and push.configured() is False


class TestSubscriptions:
    def test_kept_by_endpoint_and_taken_back(self):
        assert push.subscribe(SUB, label="iPhone")["subscriptions"] == 1
        assert push.subscribe(SUB, label="iPhone again")["subscriptions"] == 1     # the same phone, once
        assert push.subscriptions()[0]["label"] == "iPhone again"
        assert push.unsubscribe(SUB["endpoint"]) == {"removed": 1, "subscriptions": 0}

    @pytest.mark.parametrize("bad", [{}, {"endpoint": "http://plain"}, {"endpoint": "https://x", "keys": {}}, "text"])
    def test_only_a_browsers_own_shape(self, bad):
        with pytest.raises(ValueError):
            push.subscribe(bad)


class TestOnlyPushServices:
    """review Nov 15 F7: any https endpoint was kept, and the server POSTed to it."""

    @pytest.mark.parametrize("endpoint", [
        "https://web.push.apple.com/QW4g", "https://fcm.googleapis.com/fcm/send/abc",
        "https://updates.push.services.mozilla.com/wpush/v2/x", "https://wns2-par02p.notify.windows.com/w/?token=x"])
    def test_the_browsers_push_services_are_kept(self, endpoint):
        assert push.subscribe({"endpoint": endpoint, "keys": {"p256dh": "p", "auth": "a"}})["subscriptions"] == 1

    @pytest.mark.parametrize("endpoint", [
        "https://192.168.1.20:8090/api/x", "https://evil.example/web.push.apple.com", "https://push.apple.com.evil.example/",
        "https://localhost/hook"])
    def test_any_other_host_is_refused(self, endpoint):
        with pytest.raises(ValueError, match="push service"):
            push.subscribe({"endpoint": endpoint, "keys": {"p256dh": "p", "auth": "a"}})

    def test_a_kept_one_from_before_is_never_posted_to_and_is_dropped(self, monkeypatch):
        import pywebpush

        posted = []
        monkeypatch.setattr(pywebpush, "webpush", lambda **k: posted.append(k))
        conn = push._connect()
        conn.execute("INSERT INTO subscriptions (endpoint, body, label, created_at) VALUES (?, ?, '', ?)",
                     ("https://10.0.0.1/x", '{"endpoint": "https://10.0.0.1/x", "keys": {"p256dh": "p", "auth": "a"}}',
                      "2026-01-01T00:00:00Z"))
        conn.commit()
        conn.close()
        assert push.send("x", "y")["gone"] == 1 and posted == [] and push.subscriptions() == []

    def test_a_person_has_at_most_ten_phones(self):
        for n in range(push.MAX_SUBSCRIPTIONS):
            push.subscribe({"endpoint": "https://web.push.apple.com/{}".format(n), "keys": {"p256dh": "p", "auth": "a"}})
        with pytest.raises(ValueError, match="devices already"):
            push.subscribe({"endpoint": "https://web.push.apple.com/more", "keys": {"p256dh": "p", "auth": "a"}})
        # The same phone again is still an update, not a new one.
        push.subscribe({"endpoint": "https://web.push.apple.com/0", "keys": {"p256dh": "p", "auth": "a"}})


class TestSendHoldsNoLock:
    """review Nov 15 F8: a write transaction was held across every phone's send."""

    def test_the_database_is_free_while_a_push_is_on_the_wire(self, monkeypatch):
        import sqlite3

        push.subscribe(SUB)
        push.subscribe({"endpoint": "https://web.push.apple.com/two", "keys": {"p256dh": "p", "auth": "a"}})
        writes = []

        def slow(sub, *a, **k):
            # Both phones' at once now, so one waits for the other's write; a lock held by `send` never ends.
            other = sqlite3.connect(push._path(), timeout=2)
            try:
                other.execute("UPDATE subscriptions SET label = 'x'")
                other.commit()
                writes.append("ok")
            finally:
                other.close()
            return "ok"

        monkeypatch.setattr(push, "_push", slow)
        assert push.send("x", "y") == {"sent": 2, "failed": 0, "gone": 0}
        assert writes == ["ok", "ok"]

    def test_it_never_raises(self, monkeypatch):
        push.subscribe(SUB)

        def broken():
            raise RuntimeError("disk")

        monkeypatch.setattr(push, "keys", broken)
        assert push.send("x", "y")["failed"] == 1

    def test_once_keys_past_ninety_days_are_pruned(self, monkeypatch):
        push.subscribe(SUB)
        monkeypatch.setattr(push, "_push", lambda *a, **k: "ok")
        conn = push._connect()
        conn.execute("INSERT INTO once (key, sent_at) VALUES ('stop:old', '2025-01-01T00:00:00Z')")
        conn.commit()
        conn.close()
        push.send("x", "y", once="stop:new")
        conn = push._connect()
        try:
            assert [r[0] for r in conn.execute("SELECT key FROM once")] == ["stop:new"]
        finally:
            conn.close()

    def test_once_is_released_when_nothing_was_delivered(self, monkeypatch):
        push.subscribe(SUB)
        monkeypatch.setattr(push, "_push", lambda *a, **k: "failed")
        assert push.send("Em", "in an hour", once="k")["failed"] == 1
        monkeypatch.setattr(push, "_push", lambda *a, **k: "ok")
        assert push.send("Em", "in an hour", once="k")["sent"] == 1
        assert push.send("Em", "in an hour", once="k") == {"skipped": "already sent"}


class TestSending:
    def test_once_means_once(self, monkeypatch):
        push.subscribe(SUB)
        calls = []
        monkeypatch.setattr(push, "_push", lambda *a, **k: calls.append(a) or "ok")
        assert push.send("Em", "in an hour", once="stop:em:60") == {"sent": 1, "failed": 0, "gone": 0}
        assert push.send("Em", "in an hour", once="stop:em:60") == {"skipped": "already sent"}
        assert len(calls) == 1

    def test_a_phone_that_unsubscribed_is_dropped(self, monkeypatch):
        push.subscribe(SUB)
        monkeypatch.setattr(push, "_push", lambda *a, **k: "gone")
        assert push.send("x", "y") == {"sent": 0, "failed": 0, "gone": 1}
        assert push.subscriptions() == []

    def test_nothing_to_send_to_and_not_configured_are_said_not_raised(self, monkeypatch):
        assert "no phone" in push.send("x", "y")["skipped"]
        monkeypatch.delenv("PUSH_CONTACT")
        monkeypatch.delenv("CF_ACCESS_ALLOWED_EMAILS", raising=False)
        assert "not configured" in push.send("x", "y")["skipped"]

    def test_the_real_delivery_reads_the_service_the_way_pywebpush_reports_it(self, monkeypatch):
        import pywebpush

        class Reply:
            def __init__(self, code):
                self.status_code = code

        seen = {}

        def fake_webpush(subscription_info, data, headers, ttl, timeout):
            seen.update(headers=headers, ttl=ttl, data=data, endpoint=subscription_info["endpoint"])
            code = seen.get("code")
            if code:
                exc = pywebpush.WebPushException("refused")
                exc.response = Reply(code)
                raise exc
            return object()

        monkeypatch.setattr(pywebpush, "webpush", fake_webpush)
        pem = push.keys()["private_pem"]
        assert push._push(SUB, "{}", pem, "mailto:me@example.com", 60) == "ok"
        # VAPID: signed for the push service's origin, with the contact.
        assert seen["headers"]["Authorization"].startswith("vapid t=")
        assert seen["ttl"] == 60 and "Urgency" not in seen["headers"]
        assert push._push(SUB, "{}", pem, "mailto:me@example.com", 60, True) == "ok"
        assert seen["headers"]["Urgency"] == "high"
        seen["code"] = 410
        assert push._push(SUB, "{}", pem, "mailto:me@example.com", 60) == "gone"
        seen["code"] = 403
        assert push._push(SUB, "{}", pem, "mailto:me@example.com", 60) == "failed"


class TestAnAlertAboutOneMoment:
    """An iPhone shortcut sounds an alarm when one of these arrives, so a late one is dropped (Dec 25)."""

    @pytest.mark.parametrize("kind,longest", [("release-t15", 15 * 60), ("release-t2", 5 * 60), ("timer", 15 * 60)])
    def test_it_is_urgent_and_kept_minutes_not_hours(self, monkeypatch, kind, longest):
        push.subscribe(SUB)
        calls = []
        monkeypatch.setattr(push, "_push", lambda *a: calls.append(a) or "ok")
        assert push.send("x", "y", kind=kind)["sent"] == 1
        ttl, urgent = calls[0][4:]
        assert ttl == longest and urgent is True

    @pytest.mark.parametrize("kind", [None, "brief", "trip", "needs-bills"])
    def test_the_rest_are_kept_as_before(self, monkeypatch, kind):
        push.subscribe(SUB)
        calls = []
        monkeypatch.setattr(push, "_push", lambda *a: calls.append(a) or "ok")
        assert push.send("x", "y", kind=kind)["sent"] == 1
        assert calls[0][4:] == (push.TTL, False)


class TestPreferences:
    """Phase 2.8: each phone says which kinds it wants (display-and-settings.md)."""

    OTHER = {"endpoint": "https://web.push.apple.com/Mac", "keys": {"p256dh": "BPq", "auth": "aZ"}}

    def test_every_kind_is_on_until_switched_off(self):
        push.subscribe(SUB)
        assert push.get_prefs(SUB["endpoint"]) == {
            "brief": "on", "releases": "both", "timers": "on", "trip": "on", "follows": "on",
            # Needs you, pushed (X4): every group on, quiet from 10pm to 8am.
            "needs_bills": "on", "needs_charges": "on", "needs_recurring": "on", "needs_pace": "on",
            "needs_banks": "on", "needs_sync": "on", "quiet": "22-8"}
        assert push.get_prefs("https://web.push.apple.com/nobody") is None

    def test_a_change_merges_and_a_bad_one_is_refused_whole(self):
        push.subscribe(SUB)
        assert push.set_prefs(SUB["endpoint"], {"releases": "t2"})["releases"] == "t2"
        assert push.get_prefs(SUB["endpoint"])["brief"] == "on"
        with pytest.raises(ValueError):
            push.set_prefs(SUB["endpoint"], {"trip": "off", "releases": "sometimes"})
        assert push.get_prefs(SUB["endpoint"])["trip"] == "on"
        assert push.set_prefs("https://web.push.apple.com/nobody", {"trip": "off"}) is None

    def test_a_kind_skips_the_phones_that_switched_it_off(self, monkeypatch):
        push.subscribe(SUB)
        push.subscribe(self.OTHER)
        push.set_prefs(SUB["endpoint"], {"trip": "off", "releases": "t2"})
        sent_to = []
        monkeypatch.setattr(push, "_push", lambda sub, *a, **k: sent_to.append(sub["endpoint"]) or "ok")
        assert push.send("Em", "in an hour", kind="trip")["sent"] == 1
        assert sent_to == [self.OTHER["endpoint"]]
        assert push.send("Lilia", "in 15 minutes", kind="release-t15")["sent"] == 1
        assert push.send("Lilia", "in 2 minutes", kind="release-t2")["sent"] == 2
        assert push.send("A job failed", "x")["sent"] == 2            # no kind: every phone
        push.set_prefs(self.OTHER["endpoint"], {"trip": "off"})
        assert "switched" in push.send("Em", "x", kind="trip")["skipped"]

    def test_a_store_from_before_preferences_gains_them(self, tmp_path, monkeypatch):
        import sqlite3

        path = tmp_path / "old.db"
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE subscriptions (endpoint TEXT PRIMARY KEY, body TEXT NOT NULL, label TEXT, "
                     "created_at TEXT NOT NULL, last_ok TEXT, failures INTEGER NOT NULL DEFAULT 0)")
        conn.execute("INSERT INTO subscriptions (endpoint, body, created_at) VALUES (?, ?, ?)",
                     (SUB["endpoint"], '{"endpoint": "%s"}' % SUB["endpoint"], "2026-10-20T00:00:00Z"))
        conn.commit()
        conn.close()
        monkeypatch.setenv("PUSH_DB_PATH", str(path))
        assert push.get_prefs(SUB["endpoint"])["trip"] == "on"


class TestDeclarativePush:
    """Declarative Web Push (WebKit, iOS 18.4+): the phone shows the message
    itself even if the service worker never runs. Its link must be a whole
    URL, so the phone's origin is kept when it subscribes."""

    def test_with_the_origin_known_the_message_is_declarative_and_still_flat(self):
        import json

        msg = json.loads(push.message("Timer done", "Bake", url="/kitchen#week", tag="timer-1",
                                      origin="https://super.example"))
        assert msg["web_push"] == 8030
        assert msg["notification"]["navigate"] == "https://super.example/kitchen#week"
        assert (msg["notification"]["title"], msg["notification"]["body"], msg["notification"]["silent"]) == (
            "Timer done", "Bake", False)
        # The old shape rides along for a service worker that predates this.
        assert (msg["title"], msg["url"], msg["tag"]) == ("Timer done", "/kitchen#week", "timer-1")

    def test_without_an_origin_or_with_an_outside_link_it_stays_flat(self):
        import json

        assert "web_push" not in json.loads(push.message("x", "y", url="/today"))
        assert "web_push" not in json.loads(push.message("x", "y", url="//evil.example", origin="https://super.example"))

    def test_the_origin_is_kept_from_subscribing_and_a_bad_one_is_not(self, monkeypatch):
        push.subscribe(SUB, origin="https://super.example")
        payloads = []
        monkeypatch.setattr(push, "_push", lambda sub, payload, *a: payloads.append(payload) or "ok")
        push.send("Em", "in an hour", url="/trip")
        assert '"navigate": "https://super.example/trip"' in payloads[-1]
        # A resubscribe with no Origin keeps the one known; a junk one is ignored.
        push.subscribe(SUB)
        push.subscribe(SUB, origin="javascript:alert(1)")
        push.send("Em", "in an hour", url="/trip")
        assert '"navigate": "https://super.example/trip"' in payloads[-1]

    def test_a_message_carries_the_home_screen_badge_where_safari_26_reads_it(self):
        """`app_badge` at the top level beside `web_push`, as a string (WebKit
        bug 293457, shipped in Safari 26), and not nested in `notification`,
        which Safari 26 ignores and bug 297907 saw crash Safari 18.6."""
        import json

        msg = json.loads(push.message("x", "y", url="/today", origin="https://super.example", badge=3))
        assert msg["web_push"] == 8030 and msg["app_badge"] == "3"
        assert "app_badge" not in msg["notification"]
        assert "mutable" not in msg            # shown by the phone itself; see message()
        plain = json.loads(push.message("x", "y", url="/today", origin="https://super.example"))
        assert "app_badge" not in plain and "app_badge" not in plain["notification"]

    def test_a_flat_message_carries_the_badge_for_the_service_worker(self):
        """No origin known: no declarative wrapper, but the worker that draws
        it still finds the count in the same top-level field."""
        import json

        msg = json.loads(push.message("x", "y", url="/today", badge=0))
        assert "web_push" not in msg and msg["app_badge"] == "0"

    def test_send_asks_for_the_badge_once_and_survives_it_failing(self, monkeypatch):
        import json

        push.subscribe(SUB, origin="https://super.example")
        payloads, asked = [], []
        monkeypatch.setattr(push, "_push", lambda sub, payload, *a: payloads.append(payload) or "ok")
        push.set_badge_source(lambda: asked.append(1) or 2)
        try:
            push.send("Em", "in an hour", url="/trip")
            assert json.loads(payloads[-1])["app_badge"] == "2"
            assert asked == [1]
            push.set_badge_source(lambda: 1 / 0)
            assert push.send("Em", "in an hour", url="/trip")["sent"] == 1
            assert "app_badge" not in json.loads(payloads[-1])
        finally:
            push.set_badge_source(None)


class TestWhoseThePhoneIs:
    """A phone is the owner's or the partner's (2026-11-11). Every phone kept before this is the owner's;
    a message goes to his phones as it always did, and to hers only if it is a kind she is meant to have."""

    HERS = {"endpoint": "https://web.push.apple.com/HERS", "keys": {"p256dh": "BPq", "auth": "bZ"}}

    @pytest.fixture
    def both(self, monkeypatch):
        sent = []
        monkeypatch.setattr(push, "_push", lambda sub, *a: sent.append(sub["endpoint"][-4:]) or "ok")
        push.subscribe(SUB, label="his")                                   # no person: the owner's
        push.subscribe(self.HERS, label="hers", person="partner")
        return sent

    def test_a_phone_with_no_person_is_the_owners(self, both):
        assert {s["label"]: s["person"] for s in push.subscriptions()} == {"his": "owner", "hers": "partner"}

    @pytest.mark.parametrize("kind,reaches_her", [
        (None, False), ("brief", False), ("needs-bills", False), ("needs-banks", False), ("needs-sync", False),
        ("timer", True), ("trip", True), ("release-t15", True), ("release-t2", True),
    ])
    def test_what_reaches_each(self, both, kind, reaches_her):
        push.send("t", "b", kind=kind)
        assert "QW4g" in both and ("HERS" in both) is reaches_her

    def test_every_kind_is_decided_for_her(self):
        """A kind added tomorrow is not hers until it is named: PARTNER_KINDS holds only what was chosen."""
        assert set(push.PARTNER_KINDS) == {"timer", "trip", "release-t15", "release-t2"}
        assert set(push.PARTNER_KINDS) <= set(push.KINDS)

    def test_a_message_for_a_person_goes_to_that_persons_phones_only(self, both):
        push.send("t", "b", person="partner")
        assert both == ["HERS"]
        both.clear()
        push.send("t", "b", endpoint=SUB["endpoint"], person="partner")          # his address, asked for by her
        assert both == []

    def test_her_status_is_her_phones_and_not_the_owners_contact(self):
        push.subscribe(SUB, label="his")
        push.subscribe(self.HERS, label="hers", person="partner")
        hers, his = push.status(person="partner"), push.status()
        assert [p["label"] for p in hers["phones"]] == ["hers"] and "contact" not in hers
        assert len(his["phones"]) == 2 and his["contact"] == "mailto:me@example.com"

    def test_she_cannot_take_over_his_address_and_he_cannot_take_hers(self):
        push.subscribe(SUB, label="his")
        with pytest.raises(ValueError):
            push.subscribe(SUB, label="mine now", person="partner")
        push.subscribe(self.HERS, label="hers", person="partner")
        with pytest.raises(ValueError):
            push.subscribe(self.HERS, label="his now")
        assert {s["label"]: s["person"] for s in push.subscriptions()} == {"his": "owner", "hers": "partner"}

    def test_she_changes_and_drops_only_her_own(self):
        push.subscribe(SUB, label="his")
        push.subscribe(self.HERS, label="hers", person="partner")
        assert push.set_prefs(SUB["endpoint"], {"timers": "off"}, person="partner") is None
        assert push.get_prefs(SUB["endpoint"], person="partner") is None
        assert push.get_prefs(SUB["endpoint"])["timers"] == "on"
        assert push.set_prefs(self.HERS["endpoint"], {"timers": "off"}, person="partner")["timers"] == "off"
        assert push.unsubscribe(SUB["endpoint"], person="partner")["removed"] == 0
        assert push.unsubscribe(self.HERS["endpoint"], person="partner")["removed"] == 1
        assert push.unsubscribe(SUB["endpoint"])["removed"] == 1                 # the owner drops any, as before

    def test_a_store_from_before_people_gains_the_column_and_every_phone_is_his(self, tmp_path, monkeypatch):
        import sqlite3

        old = tmp_path / "old.db"
        conn = sqlite3.connect(str(old))
        conn.executescript("""
            CREATE TABLE subscriptions (endpoint TEXT PRIMARY KEY, body TEXT NOT NULL, label TEXT,
                created_at TEXT NOT NULL, last_ok TEXT, failures INTEGER NOT NULL DEFAULT 0);
            INSERT INTO subscriptions (endpoint, body, label, created_at) VALUES ('https://old.example/1', '{}', 'old', 'x');
        """)
        conn.commit()
        conn.close()
        monkeypatch.setenv("PUSH_DB_PATH", str(old))
        assert [(s["label"], s["person"]) for s in push.subscriptions()] == [("old", "owner")]


class TestEveryPhone:
    TWO = {"endpoint": "https://web.push.apple.com/two", "keys": {"p256dh": "p", "auth": "a"}}

    def test_a_phone_that_failed_is_tried_again_and_the_other_is_not(self, monkeypatch):
        """`once` was spent on the phone that worked, so the one that failed never heard."""
        push.subscribe(SUB)
        push.subscribe(self.TWO)
        tried = []

        def flaky(sub, *a, **k):
            tried.append(sub["endpoint"])
            return "failed" if sub["endpoint"] == self.TWO["endpoint"] and tried.count(sub["endpoint"]) == 1 else "ok"

        monkeypatch.setattr(push, "_push", flaky)
        assert push.send("Em", "in an hour", once="k") == {"sent": 2, "failed": 0, "gone": 0}
        assert (tried.count(SUB["endpoint"]), tried.count(self.TWO["endpoint"])) == (1, 2)

    def test_a_phone_whose_service_hangs_does_not_hold_the_next(self, monkeypatch):
        import threading

        push.subscribe(SUB)
        push.subscribe(self.TWO)
        both = threading.Barrier(2, timeout=5)              # passes only if the two are out at the same time
        monkeypatch.setattr(push, "_push", lambda *a, **k: both.wait() is not None and "ok")
        assert push.send("x", "y")["sent"] == 2
