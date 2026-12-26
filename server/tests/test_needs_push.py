"""Needs you, pushed (roadmap X4; server/needs_push.py).

A new item in the bell reaches each phone once; the first run sends nothing;
quiet hours hold, never drop; a dismissed item is never sent; a phone the
push service says is gone (404 or 410) is dropped with its record; and what
a lock screen shows never names a shop, a payee, an account or an amount.
The push service is never reached: the sender is replaced, or the real one
runs against a `webpush` double.
"""

from __future__ import annotations

import json
import os
import re
import stat
from datetime import date, datetime

import pytest

from core import push
from server import needs_push

ZONE = needs_push.zone()
PHONE = {"endpoint": "https://web.push.apple.com/QW4g", "keys": {"p256dh": "BPp", "auth": "aY"}}
MAC = {"endpoint": "https://web.push.apple.com/TWFj", "keys": {"p256dh": "BPq", "auth": "aZ"}}


@pytest.fixture(autouse=True)
def own_store(tmp_path, monkeypatch):
    monkeypatch.setenv("PUSH_DB_PATH", str(tmp_path / "push.db"))
    monkeypatch.setenv("PUSH_CONTACT", "mailto:me@example.com")
    # Phones turned alerts on before the days these tests run on, whatever
    # the wall clock says; and no Money database is opened for a card's date.
    monkeypatch.setattr(push, "_now", lambda: "2026-11-01T00:00:00Z")
    monkeypatch.setattr(needs_push, "_card_due", lambda account, issued: None)


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=ZONE)


def item(id: str, title: str = "Netflix went up: $15.49 to $17.99 a month", href: str = "/money#recurring",
         detail: str = "$2.50 more a month.", level: str = "today") -> dict:
    return {"id": id, "level": level, "section": "money", "title": title, "detail": detail,
            "actions": [{"label": "Open", "href": href}], "at": None}


class Sender:
    """push.send's shape, recording what went to which phone."""

    def __init__(self, answer=None):
        self.calls, self.answer = [], answer or {"sent": 1, "failed": 0, "gone": 0}

    def __call__(self, title, body, *, url="/", tag=None, endpoint=None, kind=None, **_):
        self.calls.append({"title": title, "body": body, "url": url, "tag": tag, "endpoint": endpoint, "kind": kind})
        return self.answer


def started(items=(), when=None):
    """The first run, which only notes what is already there."""
    assert "baseline" in needs_push.run(now=when or at(7, 9), items=list(items), send=Sender())


class TestOnceAndOnlyNew:
    def test_the_first_run_marks_what_is_there_and_sends_nothing(self):
        push.subscribe(PHONE)
        send = Sender()
        old = item("money:price-up:4:2026-11-01")
        assert needs_push.run(now=at(7, 9), items=[old], send=send) == {"baseline": 1}
        assert needs_push.run(now=at(7, 10), items=[old], send=send)["sent"] == 0
        assert send.calls == []

    def test_a_new_item_goes_once(self):
        push.subscribe(PHONE)
        started()
        send = Sender()
        new = item("money:double:a:b")
        assert needs_push.run(now=at(7, 12), items=[new], send=send)["sent"] == 1
        assert needs_push.run(now=at(7, 12, 10), items=[new], send=send)["sent"] == 0
        # A sync finding it again, or a snooze ending: the same id, not again.
        assert needs_push.run(now=at(8, 12), items=[new], send=send)["sent"] == 0
        assert len(send.calls) == 1
        call = send.calls[0]
        assert call["endpoint"] == PHONE["endpoint"] and call["kind"] == "needs-charges"
        assert (call["title"], call["body"]) == ("Money", "A charge may have gone through twice")

    def test_a_phone_hears_only_of_what_came_after_it_turned_on(self, monkeypatch):
        started()
        before = item("money:fee:t1")
        assert needs_push.run(now=at(7, 10), items=[before], send=Sender())["sent"] == 0   # no phone yet
        monkeypatch.setattr(push, "_now", lambda: "2026-11-07T16:00:00Z")
        push.subscribe(PHONE)
        send = Sender()
        after = item("money:fee:t2")
        needs_push.run(now=at(7, 12, 30), items=[before, after], send=send)
        assert len(send.calls) == 1 and send.calls[0]["body"] == "A bank fee was charged"

    def test_what_is_not_news_is_not_pushed(self):
        """Trip deadlines and releases push on their own; a failing job has
        the scheduler's notifier; captures are a list to file."""
        push.subscribe(PHONE)
        started()
        send = Sender()
        others = [item("trip:1:2026-11-08:cancel"), item("drop:3:2026-11-07T09:00"), item("job:money_sync"),
                  item("captures"), item("money:something-new:1")]
        assert needs_push.run(now=at(7, 12), items=others, send=send)["sent"] == 0
        assert send.calls == []

    def test_notion_sync_items_are_pushed_in_their_own_words(self):
        push.subscribe(PHONE)
        started()
        send = Sender()
        needs_push.run(now=at(7, 12), items=[item("conflict:abc", title="Status changed: Been / Booked")], send=send)
        assert (send.calls[0]["title"], send.calls[0]["body"]) == ("Notion sync", "An edit changed in the app and in Notion")
        assert send.calls[0]["kind"] == "needs-sync"


class TestQuietHours:
    def test_held_overnight_then_one_push_in_the_morning(self):
        push.subscribe(PHONE)
        started()
        send = Sender()
        late = [item("money:price-up:4:2026-11-07"), item("money:double:a:b")]
        result = needs_push.run(now=at(7, 23), items=late, send=send)
        assert result["held"] == 2 and send.calls == []
        assert needs_push.run(now=at(8, 7, 50), items=late, send=send)["held"] == 2
        assert needs_push.run(now=at(8, 8, 0), items=late, send=send)["sent"] == 2
        [call] = send.calls
        assert call["body"] == "A charge went up, and 1 more"
        assert call["url"] == "/money?needs=1#overview" and call["kind"] is None
        assert needs_push.run(now=at(8, 9), items=late, send=send)["sent"] == 0

    def test_what_can_wait_comes_together_each_morning(self):
        """The bell's FYI items (a larger purchase, a price rise) are batched:
        the first run of the morning, once a day; today's go at once."""
        push.subscribe(PHONE)
        started()
        send = Sender()
        assert needs_push.run(now=at(7, 8, 0), items=[], send=send)["sent"] == 0      # the morning's run
        fyi = item("money:price-up:4:2026-11-07", level="fyi")
        assert needs_push.run(now=at(7, 12), items=[fyi], send=send) == {"sent": 0, "held": 1, "failed": 0, "gone": 0}
        double = item("money:double:a:b")
        needs_push.run(now=at(7, 13), items=[fyi, double], send=send)
        assert [c["body"] for c in send.calls] == ["A charge may have gone through twice"]
        later = item("money:large:t9", level="fyi")
        needs_push.run(now=at(8, 8, 0), items=[fyi, double, later], send=send)
        assert send.calls[-1]["body"] == "A charge went up, and 1 more"
        # The morning's batch is once a day: one more FYI waits for tomorrow.
        another = item("money:maybe-sub:12", level="fyi")
        assert needs_push.run(now=at(8, 9), items=[fyi, double, later, another], send=send)["held"] == 1
        needs_push.run(now=at(9, 8, 5), items=[another], send=send)
        assert send.calls[-1]["body"] == "Looks like a new subscription"
        assert len(send.calls) == 3

    def test_the_morning_follows_the_phones_quiet_hours(self):
        push.subscribe(PHONE)
        push.set_prefs(PHONE["endpoint"], {"quiet": "23-7"})
        started()
        send = Sender()
        fyi = item("money:pace:2026-11:food:near", level="fyi")
        needs_push.run(now=at(8, 6, 50), items=[fyi], send=send)
        assert send.calls == []
        needs_push.run(now=at(8, 7, 0), items=[fyi], send=send)
        assert send.calls[0]["body"] == "A category is nearly spent for the month"

    def test_dismissed_before_morning_is_never_sent(self):
        push.subscribe(PHONE)
        started()
        send = Sender()
        card = item("money:card-due:amex:2026-10-10")
        needs_push.run(now=at(7, 22, 30), items=[card], send=send)
        # "I paid it" at 11pm: the bell no longer has it.
        assert needs_push.run(now=at(8, 8, 10), items=[], send=send)["sent"] == 0
        assert send.calls == []

    def test_each_phone_keeps_its_own_hours_and_kinds(self):
        push.subscribe(PHONE)
        push.subscribe(MAC)
        push.set_prefs(MAC["endpoint"], {"quiet": "off", "needs_pace": "off"})
        started()
        send = Sender()
        late = [item("money:pace:2026-11:food:over"), item("money:fee:t3")]
        result = needs_push.run(now=at(7, 23, 30), items=late, send=send)
        assert result == {"sent": 1, "held": 2, "failed": 0, "gone": 0}
        assert [(c["endpoint"], c["body"]) for c in send.calls] == [(MAC["endpoint"], "A bank fee was charged")]

    @pytest.mark.parametrize("choice,hour,held", [
        ("22-8", 21, False), ("22-8", 22, True), ("22-8", 3, True), ("22-8", 7, True), ("22-8", 8, False),
        ("23-7", 22, False), ("21-7", 21, True), ("off", 2, False), (None, 2, False), ("nonsense", 2, False)])
    def test_the_window(self, choice, hour, held):
        assert needs_push.quiet(choice, at(7, hour)) is held

    def test_quiet_hours_are_a_phone_preference_and_refuse_odd_values(self):
        push.subscribe(PHONE)
        assert push.get_prefs(PHONE["endpoint"])["quiet"] == "22-8"
        assert push.set_prefs(PHONE["endpoint"], {"quiet": "23-7"})["quiet"] == "23-7"
        with pytest.raises(ValueError):
            push.set_prefs(PHONE["endpoint"], {"quiet": "1-2"})


class TestGonePhones:
    @pytest.mark.parametrize("code", [404, 410])
    def test_a_phone_the_service_says_is_gone_is_dropped_with_its_record(self, monkeypatch, code):
        import pywebpush

        class Reply:
            status_code = code

        def refused(**_):
            exc = pywebpush.WebPushException("gone")
            exc.response = Reply()
            raise exc

        monkeypatch.setattr(pywebpush, "webpush", refused)
        push.subscribe(PHONE)
        push.subscribe(MAC)
        started()
        conn = push._connect()
        conn.execute("INSERT INTO needs_sent (endpoint, item_id, sent_at) VALUES (?, 'money:fee:old', '2026-11-07T00:00:00Z')",
                     (PHONE["endpoint"],))
        conn.commit()
        conn.close()
        result = needs_push.run(now=at(7, 12), items=[item("money:fee:t4")])
        assert result["gone"] == 2
        assert push.subscriptions() == []
        conn = push._connect()
        try:
            assert conn.execute("SELECT COUNT(*) FROM needs_sent").fetchone()[0] == 0
        finally:
            conn.close()

    def test_a_failure_is_tried_again_next_time(self):
        push.subscribe(PHONE)
        started()
        new = item("money:fee:t5")
        assert needs_push.run(now=at(7, 12), items=[new], send=Sender({"sent": 0, "failed": 1, "gone": 0}))["failed"] == 1
        assert needs_push.run(now=at(7, 12, 10), items=[new], send=Sender())["sent"] == 1


SECRETS = ("catbird", "sparkle", "jane", "amex", "coastal", "blue bottle", "netflix", "$", "186.00", "17.99")


class TestWhatTheLockScreenSays:
    """Words from the kind alone: a title or detail (which may name a shop,
    a payee or an account, and an amount) is never read."""

    KINDS = sorted(needs_push.MONEY_GROUPS) + list(needs_push.SYNC_KINDS)

    def _item_of(self, kind):
        id = "money:{}:x:2026-11-14".format(kind) if kind in needs_push.MONEY_GROUPS else "{}:x".format(kind)
        if kind == "pace":
            id = "money:pace:2026-11:food:over"
        return item(id, title="Catbird (Sparkle) $186.00 to Jane on Amex", detail="Jane, Coastal checking, $17.99",
                    href="/money?from=2026-11-01&to=2026-11-07&shop=m%3Acatbird&shopname=Sparkle+Jewelers#activity")

    @pytest.mark.parametrize("kind", KINDS)
    def test_no_name_and_no_amount_in_the_whole_payload(self, kind, monkeypatch):
        monkeypatch.setattr(needs_push, "_card_due", lambda account, issued: date(2026, 11, 13))
        one = self._item_of(kind)
        assert needs_push.group_of(one)
        msg = needs_push.message([one], date(2026, 11, 11))
        # As it leaves for the phone: the declarative payload and the flat one.
        payload = push.message(msg["title"], msg["body"], url=msg["url"], tag=msg["tag"],
                               origin="https://app.example", badge=3).lower()
        for secret in SECRETS:
            assert secret not in payload, "{} put {!r} in a push".format(kind, secret)
        assert "needs=1" in json.loads(payload)["url"]

    def test_card_due_says_when_from_the_statement(self, monkeypatch):
        due = {"d": date(2026, 11, 13)}
        monkeypatch.setattr(needs_push, "_card_due", lambda account, issued: due["d"])
        card = item("money:card-due:amex:2026-10-10")
        today = date(2026, 11, 11)                      # a Wednesday
        assert needs_push.words(card, today) == "Card payment due Friday"
        due["d"] = today
        assert needs_push.words(card, today) == "Card payment due today"
        due["d"] = date(2026, 11, 12)
        assert needs_push.words(card, today) == "Card payment due tomorrow"
        due["d"] = date(2026, 11, 3)
        assert needs_push.words(card, today) == "A card payment is past due"
        due["d"] = None
        assert needs_push.words(card, today) == "A card payment is due soon"

    def test_the_link_keeps_the_place_and_drops_the_shop(self):
        shop = item("money:double:a:b",
                    href="/money?from=2026-11-01&to=2026-11-02&shop=m%3Acatbird&shopname=Catbird#activity")
        assert needs_push.link(shop) == "/money?from=2026-11-01&to=2026-11-02&needs=1#activity"
        assert needs_push.link(item("money:pace:x", href="/money#spending")) == "/money?needs=1#spending"
        assert needs_push.link({"id": "conflict:1", "actions": [{"label": "Keep mine", "op": "conflict"}]}) == "/?needs=1"
        assert needs_push.link(item("money:fee:1", href="https://elsewhere.example/x")) == "/?needs=1"

    def test_every_kind_money_raises_is_mapped(self):
        """A kind added to signals.py must be given words here (or it is not
        pushed at all): this lists every id signals.py makes."""
        from apps.money import signals

        source = open(signals.__file__, encoding="utf-8").read()
        kinds = set(re.findall(r'_item\(\s*"([a-z0-9-]+)[:"]', source))
        assert kinds, "the pattern found no items in signals.py"
        assert kinds <= set(needs_push.MONEY_GROUPS), kinds - set(needs_push.MONEY_GROUPS)
        assert set(needs_push.MONEY_GROUPS) <= kinds, set(needs_push.MONEY_GROUPS) - kinds


class TestTheKey:
    def test_the_key_store_is_the_app_users_alone(self, tmp_path):
        push.keys()
        mode = stat.S_IMODE(os.stat(os.environ["PUSH_DB_PATH"]).st_mode)
        assert mode == 0o600

    def test_a_store_made_before_is_tightened(self, tmp_path, monkeypatch):
        path = tmp_path / "older.db"
        path.write_bytes(b"")
        os.chmod(path, 0o644)
        monkeypatch.setenv("PUSH_DB_PATH", str(path))
        push.keys()
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600

    def test_status_carries_the_public_half_only(self):
        pair = push.keys()
        status = json.dumps(push.status())
        assert pair["public_key"] in status
        assert "PRIVATE" not in status and pair["private_pem"].splitlines()[1] not in status


class TestHerPhone:
    def test_her_own_bell_reaches_her_phone_through_the_real_sender(self, monkeypatch):
        """review Nov 15: run() called push.send with no person=, and push.send drops a
        partner's phone for a Needs-you kind, so her push never went ("skipped") and the
        job counted it failed every ten minutes."""
        went = []
        monkeypatch.setattr(push, "_push", lambda sub, payload, *a, **k: went.append(sub["endpoint"]) or "ok")
        monkeypatch.setattr(push, "keys", lambda: {"private_pem": "x"})
        push.subscribe(PHONE, person="partner")
        push.subscribe(MAC)
        needs_push.run(now=at(7, 9), items={"owner": [], "partner": []}, send=Sender())
        hers = item("money:reconnect:9", title="Sign in to your bank again")
        result = needs_push.run(now=at(7, 12), items={"owner": [], "partner": [hers]})
        assert result["sent"] == 1 and result["failed"] == 0
        assert went == [PHONE["endpoint"]]
        # Sent once: the next run has nothing left for her.
        assert needs_push.run(now=at(7, 12, 10), items={"owner": [], "partner": [hers]})["sent"] == 0


class TestTheSameThingAgain:
    """A bank's sign-in item has the bank's id, not the occasion's: asked again weeks later, it was never pushed."""

    BANK = item("money:reconnect:4", title="Sign in to Chase again")

    def test_back_after_a_day_away_is_news(self):
        push.subscribe(PHONE)
        started()
        send = Sender()
        assert needs_push.run(now=at(7, 12), items=[self.BANK], send=send)["sent"] == 1
        needs_push.run(now=at(8, 12), items=[], send=send)
        needs_push.run(now=at(9, 12), items=[], send=send)
        assert needs_push.run(now=at(20, 12), items=[self.BANK], send=send)["sent"] == 1

    def test_gone_for_an_hour_is_the_same_one(self):
        push.subscribe(PHONE)
        started()
        send = Sender()
        needs_push.run(now=at(7, 12), items=[self.BANK], send=send)
        needs_push.run(now=at(7, 13), items=[], send=send)
        needs_push.run(now=at(7, 14), items=[self.BANK], send=send)
        needs_push.run(now=at(9, 12), items=[], send=send)          # the hour away is not counted from the 7th
        assert needs_push.run(now=at(9, 13), items=[self.BANK], send=send)["sent"] == 0
        assert len(send.calls) == 1

    def test_a_charge_stays_said(self):
        push.subscribe(PHONE)
        started()
        send = Sender()
        charge = item("money:double:a:b")
        needs_push.run(now=at(7, 12), items=[charge], send=send)
        needs_push.run(now=at(8, 12), items=[], send=send)
        needs_push.run(now=at(10, 12), items=[], send=send)
        needs_push.run(now=at(11, 12), items=[charge], send=send)
        assert len(send.calls) == 1

    def test_a_bell_that_could_not_be_read_is_not_an_empty_one(self, monkeypatch):
        from server import attention

        push.subscribe(PHONE)
        started()
        send = Sender()
        needs_push.run(now=at(7, 12), items=[self.BANK], send=send)
        monkeypatch.setattr(attention, "collect", lambda **k: {"items": [], "unread_sources": ["money"]})
        needs_push.run(now=at(8, 12), send=send)
        needs_push.run(now=at(10, 12), send=send)
        assert needs_push.run(now=at(10, 13), items=[self.BANK], send=send)["sent"] == 0
