"""His star and hers, each person's vote, and her drops (the owner, 2026-11-14).

Stars "Split": `starred` is his (his alarms, his calendar, his pushes, his
Launch pad, Notion's Starred); `partner_starred` is hers (her pushes, her
Launch pad, her Needs-you). Nothing of hers chases a surprise's night, and her
star on a surprise's restaurant keeps its drops as they were (2026-11-15). Votes: one each, seen by both. Alarm sync: "Let
her sync to her own calendar, not mine", so nothing she calls writes his.

The routes are called as the gate calls them, with the viewer set; the gate's
own allow-list is in server/tests/test_partner_access.py.
"""

from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models import DropAlarm, PartnerReleasePush, PlannedNight, Restaurant
from app.routers import alarms as alarms_router
from app.routers import restaurants as restaurants_router
from app.schemas import RestaurantRead, RestaurantUpdate, VoteIn
from app.services import drop_alarms, google_calendar, notion_sync
from core import access

# The same fixed moment test_drop_alarms uses: Torrisi (rolling, 30 days out,
# 10:00) drops Aug 25 for a night 35 days on.
NOW = datetime(2026, 8, 20, 12, 0)
NIGHT = NOW.date() + timedelta(days=35)
DROP = datetime(2026, 8, 25, 10, 0)


class Her:
    """`with her():` for a stretch of a test that is hers."""

    def __enter__(self):
        self.token = access.set_viewer(access.PARTNER)

    def __exit__(self, *exc):
        access.reset_viewer(self.token)


her = Her


@pytest.fixture
def clean(db, monkeypatch):
    monkeypatch.setattr(drop_alarms, "now_local", lambda: NOW)
    monkeypatch.setattr(alarms_router, "now_local", lambda: NOW)
    monkeypatch.setattr(notion_sync, "after_change", lambda *a, **k: None)
    yield
    for row in db.scalars(select(PartnerReleasePush)).all():
        db.delete(row)
    for row in db.scalars(select(DropAlarm)).all():
        db.delete(row)
    for row in db.scalars(select(PlannedNight).where(PlannedNight.date == NIGHT)).all():
        db.delete(row)
    for row in db.scalars(select(Restaurant)).all():
        row.starred = False
        row.partner_starred = False
        row.owner_vote = None
        row.partner_vote = None
    db.commit()


def place(db, name="Torrisi"):
    return db.scalar(select(Restaurant).where(Restaurant.name == name))


def names(alarms):
    return {a.restaurant.name for a in alarms}


# ── Stars ────────────────────────────────────────────────────────────────────


class TestHerStarIsHers:
    def test_her_star_sets_hers_and_leaves_his(self, db, clean, monkeypatch):
        written = []
        monkeypatch.setattr(notion_sync, "after_change", lambda *a, **k: written.append(a))
        torrisi = place(db)
        with her():
            out = restaurants_router.update_restaurant(torrisi.id, RestaurantUpdate(starred=True), db)
            assert RestaurantRead.model_validate(out).starred is True
        db.refresh(torrisi)
        assert torrisi.partner_starred is True and torrisi.starred is False
        assert RestaurantRead.model_validate(torrisi).starred is False, "his screen shows his star"
        assert written == [], "her star never writes Notion's Starred (his)"

    def test_his_star_is_not_hers(self, db, clean):
        torrisi = place(db)
        restaurants_router.update_restaurant(torrisi.id, RestaurantUpdate(starred=True), db)
        db.refresh(torrisi)
        assert torrisi.starred is True and torrisi.partner_starred is False
        with her():
            assert RestaurantRead.model_validate(torrisi).starred is False

    def test_she_cannot_clear_a_star_with_null(self, db, clean):
        with her(), pytest.raises(HTTPException) as err:
            restaurants_router.update_restaurant(place(db).id, RestaurantUpdate(starred=None), db)
        assert err.value.status_code == 422

    def test_her_star_drives_her_drops_and_not_his(self, db, clean):
        place(db).partner_starred = True
        db.commit()
        assert "Torrisi" not in names(drop_alarms.plan_alarms(db, NOW)), "her star sets no alarm of his"
        assert "Torrisi" in names(drop_alarms.plan_alarms(db, NOW, person=drop_alarms.PARTNER))

    def test_his_star_drives_his_drops_and_not_hers(self, db, clean):
        place(db).starred = True
        db.commit()
        assert "Torrisi" in names(drop_alarms.plan_alarms(db, NOW))
        assert "Torrisi" not in names(drop_alarms.plan_alarms(db, NOW, person=drop_alarms.PARTNER))

    def test_her_star_never_reaches_his_calendar(self, db, clean, monkeypatch):
        place(db).partner_starred = True
        db.commit()
        inserted = []
        monkeypatch.setattr(google_calendar, "token_available", lambda: True)
        monkeypatch.setattr(google_calendar, "insert_event", lambda db, body: inserted.append(body) or "e1")
        drop_alarms.sync_alarms(db, NOW)
        assert not [b for b in inserted if "Torrisi" in b["summary"]]


class TestHerDropsKeepTheSurprise:
    def plan(self, db, surprise, **over):
        row = PlannedNight(date=NIGHT, restaurant_id=place(db).id, surprise=surprise, **over)
        db.add(row)
        db.commit()
        return row

    def test_her_star_on_a_surprise_restaurant_keeps_all_but_its_night(self, db, clean):
        """Rewritten 2026-11-15: this asserted that every drop of hers at the
        restaurant vanished, which was the surprise told. Only its night goes."""
        place(db).partner_starred = True
        db.commit()
        before = drop_alarms.plan_alarms(db, NOW, person=drop_alarms.PARTNER)
        self.plan(db, surprise=True)
        mine = drop_alarms.plan_alarms(db, NOW, person=drop_alarms.PARTNER)
        assert "Torrisi" in names(mine)
        assert NIGHT not in {d for a in mine for d in a.target_dates}
        assert [(a.drop_at, a.target_dates) for a in mine] == [
            (a.drop_at, a.target_dates) for a in before if NIGHT not in a.target_dates]

    def test_an_ordinary_planned_night_is_hers_too(self, db, clean):
        self.plan(db, surprise=False)
        mine = drop_alarms.plan_alarms(db, NOW, person=drop_alarms.PARTNER)
        assert [(a.drop_at, a.target_dates) for a in mine if a.restaurant.name == "Torrisi"] == [(DROP, [NIGHT])]

    def test_a_surprise_night_is_never_one_of_her_targets(self, db, clean):
        """Her star elsewhere: the surprise's night is Busy to her, not a night to chase."""
        place(db, "Chez Ma Tante").partner_starred = True
        db.commit()
        before = {d for a in drop_alarms.plan_alarms(db, NOW, person=drop_alarms.PARTNER) for d in a.target_dates}
        night = sorted(before)[0]
        row = PlannedNight(date=night, custom_name="x", surprise=True)
        db.add(row)
        db.commit()
        try:
            after = {d for a in drop_alarms.plan_alarms(db, NOW, person=drop_alarms.PARTNER) for d in a.target_dates}
            assert night not in after and after
        finally:
            db.delete(row)
            db.commit()

    def test_a_past_or_cancelled_surprise_does_not_hold_the_restaurant(self, db, clean):
        place(db).partner_starred = True
        db.commit()
        self.plan(db, surprise=True, status="cancelled")
        assert "Torrisi" in names(drop_alarms.plan_alarms(db, NOW, person=drop_alarms.PARTNER))

    def test_her_launch_pad_and_panel_are_her_drops(self, db, clean):
        place(db).starred = True            # his
        place(db, "Chez Ma Tante").partner_starred = True
        db.commit()
        with her():
            pad = {e.restaurant_name for e in alarms_router.launchpad_upcoming(db, limit=50).entries}
            panel = alarms_router.list_alarms(db)
        assert "Torrisi" not in pad
        assert {a.restaurant_name for a in panel.pending} == {"Chez Ma Tante"} and panel.starred_count == 1
        his = {e.restaurant_name for e in alarms_router.launchpad_upcoming(db, limit=50).entries}
        assert "Torrisi" in his and "Chez Ma Tante" not in his

    def test_her_needs_you_is_her_drops(self, db, clean):
        place(db).starred = True
        db.commit()
        assert drop_alarms.planned_for_viewer(db, NOW, partner=True) == []
        assert "Torrisi" in names(drop_alarms.planned_for_viewer(db, NOW, partner=False))


# ── Her pushes ───────────────────────────────────────────────────────────────


class TestHerPushes:
    @pytest.fixture
    def sent(self, monkeypatch):
        from core import notify, push

        seen = {"notify": [], "partner": []}
        monkeypatch.setattr(notify, "send", lambda title, body, **kw: (seen["notify"].append(kw), True)[1])
        monkeypatch.setattr(push, "send", lambda title, body, **kw: seen["partner"].append(
            {"title": title, "body": body, **kw}) or {"sent": 1})
        return seen

    def first_drop(self, db):
        place(db).partner_starred = True
        db.commit()
        return drop_alarms.plan_alarms(db, NOW, person=drop_alarms.PARTNER)[0].drop_at

    def test_her_star_pushes_her_once_at_t15_and_once_at_t2(self, db, clean, sent):
        drop = self.first_drop(db)
        drop_alarms.push_partner_drops(db, drop - timedelta(minutes=15))
        drop_alarms.push_partner_drops(db, drop - timedelta(minutes=14))
        assert [p["kind"] for p in sent["partner"]] == ["release-t15"]
        drop_alarms.push_partner_drops(db, drop - timedelta(minutes=2))
        drop_alarms.push_partner_drops(db, drop - timedelta(minutes=1))
        assert [p["kind"] for p in sent["partner"]] == ["release-t15", "release-t2"]
        assert all(p["person"] == "partner" and "Torrisi" in p["title"] for p in sent["partner"])
        assert sent["notify"] == [], "never ntfy, never his phones"

    def test_no_push_is_for_a_surprise_night_and_her_other_drops_still_push(self, db, clean, sent):
        """Rewritten 2026-11-15: this asserted no push of hers ever named a
        surprise's restaurant, which, against her own star, was the tell."""
        place(db).partner_starred = True
        db.commit()
        torrisi = [a for a in drop_alarms.plan_alarms(db, NOW, person=drop_alarms.PARTNER)
                   if a.restaurant.name == "Torrisi"]
        surprise, other = torrisi[0], torrisi[1]
        night = surprise.target_dates[0]
        db.add(PlannedNight(date=night, restaurant_id=place(db).id, surprise=True))
        db.commit()
        try:
            for minutes in (15, 2):
                drop_alarms.push_partner_drops(db, surprise.drop_at - timedelta(minutes=minutes))
            assert sent["partner"] == [], "the surprise's night gets no push"
            drop_alarms.push_partner_drops(db, other.drop_at - timedelta(minutes=15))
            assert [p["kind"] for p in sent["partner"]] == ["release-t15"]
            assert "Torrisi" in sent["partner"][0]["title"]
        finally:
            for row in db.scalars(select(PlannedNight).where(PlannedNight.date == night)).all():
                db.delete(row)
            db.commit()

    def test_his_star_pushes_her_nothing(self, db, clean, sent):
        place(db).starred = True
        db.commit()
        drop_alarms.push_partner_drops(db, DROP - timedelta(minutes=15))
        assert sent["partner"] == []

    def test_an_undelivered_push_is_tried_again(self, db, clean, monkeypatch):
        from core import push

        drop = self.first_drop(db)
        monkeypatch.setattr(push, "send", lambda *a, **k: {"skipped": "no phone"})
        drop_alarms.push_partner_drops(db, drop - timedelta(minutes=15))
        tries = []
        monkeypatch.setattr(push, "send", lambda *a, **k: tries.append(1) or {"sent": 1})
        drop_alarms.push_partner_drops(db, drop - timedelta(minutes=14))
        assert tries == [1]


# ── Her calendar ─────────────────────────────────────────────────────────────


class TestHerSyncWritesNothingOfHis:
    def test_her_sync_writes_nothing_and_says_to_connect_hers(self, db, clean, monkeypatch):
        place(db).starred = True
        db.commit()
        monkeypatch.setattr(google_calendar, "token_available", lambda: True)
        writes = []
        for name in ("insert_event", "patch_event", "delete_event"):
            monkeypatch.setattr(google_calendar, name, lambda *a, **k: writes.append(a) or "e1")
        with her():
            out = alarms_router.sync_alarms(db)
        assert out.ok is False and out.connect_calendar is True and "calendar" in out.message
        assert writes == [] and db.scalars(select(DropAlarm)).all() == []

    def test_his_sync_still_writes(self, db, clean, monkeypatch):
        place(db).starred = True
        db.commit()
        monkeypatch.setattr(google_calendar, "token_available", lambda: True)
        writes = []
        monkeypatch.setattr(google_calendar, "insert_event", lambda db, body: writes.append(body) or "e1")
        assert alarms_router.sync_alarms(db).ok is True and writes

    def test_she_cannot_remove_his_alarm(self, db, clean):
        row = DropAlarm(restaurant_id=place(db).id, drop_at=DROP, target_dates="[]")
        db.add(row)
        db.commit()
        with her(), pytest.raises(HTTPException) as err:
            alarms_router.delete_alarm(row.id, db)
        assert err.value.status_code == 403 and db.get(DropAlarm, row.id) is not None

    def test_her_panel_cannot_sync_and_reads_none_of_his_events(self, db, clean):
        db.add(DropAlarm(restaurant_id=place(db).id, drop_at=DROP, target_dates='["{}"]'.format(NIGHT),
                         calendar_event_id="his-evt"))
        db.commit()
        with her():
            panel = alarms_router.list_alarms(db)
        assert panel.can_sync is False and panel.alarms == [] and "his-evt" not in str(panel)
        assert alarms_router.list_alarms(db).can_sync is True


# ── Votes ────────────────────────────────────────────────────────────────────


class TestVotes:
    def test_each_votes_their_own_and_both_see_both(self, db, clean):
        torrisi = place(db)
        restaurants_router.vote(torrisi.id, VoteIn(vote="yes"), db)
        with her():
            out = RestaurantRead.model_validate(restaurants_router.vote(torrisi.id, VoteIn(vote="no"), db))
            assert (out.vote, out.their_vote, out.both_want) == ("no", "yes", False)
        db.refresh(torrisi)
        assert (torrisi.owner_vote, torrisi.partner_vote) == ("yes", "no")
        mine = RestaurantRead.model_validate(torrisi)
        assert (mine.vote, mine.their_vote) == ("yes", "no")

    def test_both_want_lists_only_where_both_said_yes(self, db, clean):
        torrisi, chez = place(db), place(db, "Chez Ma Tante")
        restaurants_router.vote(torrisi.id, VoteIn(vote="yes"), db)
        restaurants_router.vote(chez.id, VoteIn(vote="yes"), db)
        with her():
            restaurants_router.vote(torrisi.id, VoteIn(vote="yes"), db)
            restaurants_router.vote(chez.id, VoteIn(vote="no"), db)
            hers = restaurants_router.list_restaurants(db, q=None, both_want=True)
        assert [r.name for r in hers] == ["Torrisi"]
        assert RestaurantRead.model_validate(torrisi).both_want is True

    def test_a_vote_is_taken_back_with_null(self, db, clean):
        torrisi = place(db)
        restaurants_router.vote(torrisi.id, VoteIn(vote="yes"), db)
        restaurants_router.vote(torrisi.id, VoteIn(vote=None), db)
        db.refresh(torrisi)
        assert torrisi.owner_vote is None

    def test_only_yes_or_no(self):
        with pytest.raises(ValueError):
            VoteIn(vote="maybe")

    def test_a_surprise_changes_nothing_she_sees_of_the_votes(self, db, clean):
        """A vote names no night. What she sees of his is the same before and
        after he plans a surprise there: a vote that vanished would be the tell."""
        torrisi = place(db)
        restaurants_router.vote(torrisi.id, VoteIn(vote="yes"), db)
        with her():
            restaurants_router.vote(torrisi.id, VoteIn(vote="yes"), db)
            before = RestaurantRead.model_validate(torrisi).model_dump()
        db.add(PlannedNight(date=NIGHT, restaurant_id=torrisi.id, surprise=True))
        db.commit()
        with her():
            after = RestaurantRead.model_validate(torrisi).model_dump()
            listed = [r.name for r in restaurants_router.list_restaurants(db, q=None, both_want=True)]
        assert before == after and "Torrisi" in listed
        assert NIGHT.isoformat() not in str(after)

    def test_a_vote_never_writes_notion(self, db, clean, monkeypatch):
        written = []
        monkeypatch.setattr(notion_sync, "after_change", lambda *a, **k: written.append(a))
        restaurants_router.vote(place(db).id, VoteIn(vote="yes"), db)
        assert written == []
