"""The shared budget, and the starvation floors that make sharing survivable."""

from __future__ import annotations

import threading

import pytest

from core import budget as budget_module
from core.budget import Budget


class Clock:
    """A hand-wound clock, so window expiry is tested without sleeping."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> Clock:
    return Clock()


def budget(clock, **kw) -> Budget:
    kw.setdefault("floors", {})
    return Budget(clock=clock, **kw)


# ── The window ───────────────────────────────────────────────────────────────


class TestWindow:
    def test_allows_up_to_the_limit_then_refuses(self, clock):
        b = budget(clock, default_limit=3)
        assert [b.allow("groq") for _ in range(4)] == [True, True, True, False]

    def test_is_per_key(self, clock):
        b = budget(clock, default_limit=1)
        assert b.allow("groq") and b.allow("gemini")
        assert not b.allow("groq")

    def test_the_window_slides(self, clock):
        b = budget(clock, default_limit=1, window_seconds=3600)
        assert b.allow("groq")
        clock.advance(3599)
        assert not b.allow("groq")
        clock.advance(2)
        assert b.allow("groq")

    def test_claude_is_tighter_than_the_free_four(self):
        """Claude spends real money; the free four only spend a quota."""
        b = Budget(floors={})
        assert b.limit_for("claude") == 10
        assert b.limit_for("groq") == 30

    def test_a_per_call_limit_overrides_the_table(self, clock):
        """dining's web search carries its own hourly cap."""
        b = budget(clock, default_limit=30)
        assert all(b.allow("web:brave", limit=2) for _ in range(2))
        assert not b.allow("web:brave", limit=2)

    def test_a_refused_call_is_not_recorded(self, clock):
        """Refusals must not extend the window, or a hammering caller would keep
        pushing its own recovery further away."""
        b = budget(clock, default_limit=1, window_seconds=100)
        assert b.allow("groq")
        clock.advance(50)
        assert not b.allow("groq")
        clock.advance(51)
        assert b.allow("groq")


# ── Floors ───────────────────────────────────────────────────────────────────


class TestFloors:
    def test_one_feature_cannot_consume_the_whole_budget(self, clock):
        """The problem merging the two limiters created: dining's discovery run
        and kitchen's Make Something now share one pot."""
        b = Budget(clock=clock, default_limit=30, floors={"dining": 5, "kitchen": 5, "city": 5})
        granted = sum(1 for _ in range(30) if b.allow("groq", feature="dining"))
        assert granted == 20  # 30 minus the 10 reserved for kitchen and city

    def test_a_starved_feature_still_reaches_its_floor(self, clock):
        b = Budget(clock=clock, default_limit=30, floors={"dining": 5, "kitchen": 5, "city": 5})
        for _ in range(30):
            b.allow("groq", feature="dining")
        assert sum(1 for _ in range(10) if b.allow("groq", feature="kitchen")) == 5

    def test_a_feature_can_exceed_its_floor_when_nobody_else_wants_it(self, clock):
        b = Budget(clock=clock, default_limit=30, floors={"dining": 5, "kitchen": 5, "city": 5})
        assert sum(1 for _ in range(30) if b.allow("groq", feature="dining")) > 5

    def test_a_feature_private_key_skips_floors_entirely(self, clock):
        """dining's "web:brave" is dining's alone. Reserving part of it for
        kitchen and city would shrink the budget of the only caller."""
        b = Budget(clock=clock, default_limit=30, floors={"dining": 5, "kitchen": 5, "city": 5})
        granted = sum(
            1 for _ in range(40) if b.allow("web:brave", feature="dining", shared=False)
        )
        assert granted == 30

    def test_a_shared_key_still_carries_floors(self, clock):
        """The counterpart: `shared` is said at the call site, so a provider pot
        cannot quietly lose its floors just because someone passed a limit."""
        b = Budget(clock=clock, default_limit=30, floors={"dining": 5, "kitchen": 5, "city": 5})
        granted = sum(1 for _ in range(40) if b.allow("groq", feature="dining", limit=30))
        assert granted == 20

    def test_floors_only_bind_between_features(self, clock):
        """An unattributed call competes for the shared pool but reserves nothing."""
        b = Budget(clock=clock, default_limit=10, floors={"dining": 3, "kitchen": 3})
        assert sum(1 for _ in range(10) if b.allow("groq")) == 10

    def test_oversubscribed_floors_are_scaled_not_fatal(self, clock, caplog):
        """Floors bigger than the limit would refuse everything, including the
        feature the reservation was protecting."""
        import logging

        b = Budget(clock=clock, default_limit=6, floors={"a": 10, "b": 10, "c": 10})
        with caplog.at_level(logging.WARNING):
            assert b.allow("groq", feature="a")
        assert "scaling floors down" in caplog.text

    def test_the_scaling_is_said_once_not_on_every_call(self, clock, caplog):
        import logging

        b = Budget(clock=clock, default_limit=6, floors={"a": 10, "b": 10, "c": 10})
        with caplog.at_level(logging.WARNING):
            for _ in range(3):
                b.allow("groq", feature="a")
        assert caplog.text.count("scaling floors down") == 1

    def test_kitchen_gets_the_claude_keys_ten_an_hour(self, clock):
        """review Nov 15 F4: the four shared floors (20) were scaled into the
        "claude" limit (10), so kitchen, its only caller, got 4 calls an hour."""
        b = Budget(clock=clock)
        assert sum(1 for _ in range(20) if b.allow("claude", feature="kitchen")) == 10

    def test_floors_scaled_still_let_every_feature_in(self, clock):
        b = Budget(clock=clock, default_limit=6, floors={"a": 10, "b": 10, "c": 10})
        for name in ("a", "b", "c"):
            assert b.allow("groq", feature=name), name


# ── Observability ────────────────────────────────────────────────────────────


class TestUsage:
    def test_usage_attributes_spending_to_features(self, clock):
        b = budget(clock, default_limit=30)
        b.allow("groq", feature="dining")
        b.allow("groq", feature="dining")
        b.allow("groq", feature="kitchen")
        usage = b.usage("groq")
        assert usage["used"] == 3
        assert usage["by_feature"] == {"dining": 2, "kitchen": 1}
        assert usage["remaining"] == 27

    def test_unattributed_calls_are_labeled_not_dropped(self, clock):
        b = budget(clock, default_limit=30)
        b.allow("groq")
        assert b.usage("groq")["by_feature"] == {"unattributed": 1}

    def test_usage_forgets_what_left_the_window(self, clock):
        b = budget(clock, default_limit=30, window_seconds=100)
        b.allow("groq", feature="dining")
        clock.advance(101)
        assert b.usage("groq")["used"] == 0

    def test_report_covers_every_key_touched(self, clock):
        b = budget(clock, default_limit=30)
        b.allow("groq", feature="dining")
        b.allow("claude", feature="kitchen")
        assert sorted(b.report()) == ["claude", "groq"]

    def test_reset_clears_everything(self, clock):
        b = budget(clock, default_limit=1)
        b.allow("groq")
        b.reset()
        assert b.allow("groq")


# ── Concurrency ──────────────────────────────────────────────────────────────


class TestThreadSafety:
    def test_a_limit_holds_under_concurrent_callers(self):
        """city fans out ~18 threads per search, so `allow` really is called
        from several at once. A plain read-modify-write would let two threads
        past a limit of one."""
        b = Budget(default_limit=50, floors={})
        granted = []
        lock = threading.Lock()

        def worker():
            ok = b.allow("groq", feature="city")
            with lock:
                granted.append(ok)

        threads = [threading.Thread(target=worker) for _ in range(200)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert sum(granted) == 50
        assert b.usage("groq")["used"] == 50


class TestEveryFeatureHasAFloor:
    """The comment above FLOORS says a floor has to exist before the first
    feature learns to depend on getting the whole budget. career arrived after
    this file and did not get one — it spent months outside the window
    entirely, which is the double-spend this module was written to end,
    reintroduced by a fourth feature.

    Checked as a set so the *fifth* feature cannot repeat it."""

    FEATURES = ("dining", "kitchen", "city", "career")

    def test_the_four_features_each_have_one(self):
        assert set(budget_module.FLOORS) == set(self.FEATURES)
        assert all(budget_module.FLOORS[f] > 0 for f in self.FEATURES)

    def test_the_floors_leave_room_above_them(self):
        """They are a starvation floor, not an allocation. If they summed to
        the whole limit there would be nothing left to compete for and the
        window would stop meaning anything."""
        assert sum(budget_module.FLOORS.values()) < budget_module.DEFAULT_LIMIT

    def test_a_feature_gets_its_floor_when_another_has_taken_everything(self):
        pot = Budget(limits={"groq": 10}, floors={"greedy": 2, "quiet": 2})
        for _ in range(10):
            pot.allow("groq", feature="greedy")

        # The floor is what makes this true. Without one, first-come wins and
        # the quiet feature never runs.
        assert pot.allow("groq", feature="quiet") is True
