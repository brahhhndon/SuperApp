"""The gap between manual refreshes (core/cooldown.py): a pull inside it does no new work."""

from core import cooldown


def setup_function():
    cooldown.reset()


def test_the_first_pull_goes_ahead_and_the_next_inside_the_gap_is_held():
    assert cooldown.hold("k", 60, now=100.0) is False
    assert cooldown.hold("k", 60, now=130.0) is True
    assert cooldown.hold("k", 60, now=159.9) is True


def test_a_held_pull_does_not_push_the_gap_back():
    cooldown.hold("k", 60, now=100.0)
    cooldown.hold("k", 60, now=150.0)                # held: still measured from 100
    assert cooldown.hold("k", 60, now=161.0) is False


def test_the_gap_ends_and_a_pull_after_it_goes_ahead():
    cooldown.hold("k", 60, now=100.0)
    assert cooldown.hold("k", 60, now=160.0) is False


def test_each_kind_of_refresh_has_its_own_gap():
    cooldown.hold("money", 60, now=100.0)
    assert cooldown.hold("trip", 60, now=101.0) is False


def test_a_refresh_that_was_not_held_makes_the_next_wait():
    cooldown.note("k", now=100.0)
    assert cooldown.hold("k", 60, now=110.0) is True


def test_a_clock_that_steps_back_never_holds_for_ever():
    cooldown.hold("k", 60, now=100.0)
    assert cooldown.hold("k", 60, now=10.0) is False
