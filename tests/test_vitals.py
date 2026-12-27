"""core.vitals: what the devices report, kept small, summarized honestly."""

from __future__ import annotations

import pytest

from core import vitals


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))


def vital(name="LCP", value=1200, **over):
    return {**dict(name=name, value=value, rating="good", route="/dining/restaurants?x=1",
                   device="phone", installed=True, nav="navigate"), **over}


class TestRecording:
    def test_keeps_a_batch_and_trims_the_route_to_its_section(self):
        assert vitals.record([vital(), vital("INP", 80)]) == {"kept": 2, "skipped": 0}
        rows = vitals.summary()["metrics"]
        assert {(m["name"], m["route"]) for m in rows} >= {("LCP", "/dining"), ("INP", "/dining")}

    def test_skips_what_cannot_be_a_measurement_and_keeps_the_rest(self):
        bad = [vital("XSS"), vital(value="fast"), vital(value=float("nan")), vital(value=-1),
               vital("CLS", 50), vital(value=10_000_000), "not a dict", None]
        assert vitals.record(bad + [vital()]) == {"kept": 1, "skipped": len(bad)}

    def test_a_generator_is_read_once(self):
        assert vitals.record(vital() for _ in range(3)) == {"kept": 3, "skipped": 0}

    def test_never_more_than_a_batch(self):
        assert vitals.record([vital()] * (vitals.MAX_BATCH + 10))["kept"] == vitals.MAX_BATCH

    def test_unknown_device_and_rating_are_coerced_not_trusted(self):
        vitals.record([vital(device="toaster", rating="excellent")])
        assert vitals.summary()["metrics"][0]["device"] == "other"


class TestSummary:
    def test_p75_by_nearest_rank_and_against_the_budget(self):
        vitals.record([vital(value=v) for v in (1000, 1100, 1200, 3000)])
        lcp = next(m for m in vitals.summary()["metrics"] if m["name"] == "LCP" and m["route"] == "all")
        # Nearest rank: ceil(0.75 * 4) = 3rd value.
        assert (lcp["count"], lcp["p75"], lcp["within"], lcp["on_target"]) == (4, 1200, True, True)

    def test_says_when_a_metric_is_over_budget(self):
        vitals.record([vital("INP", 400)] * 4)
        inp = next(m for m in vitals.summary()["metrics"] if m["name"] == "INP" and m["route"] == "all")
        assert inp["within"] is False

    def test_budgets_cover_every_metric(self):
        assert set(vitals.BUDGETS) == set(vitals.NAMES)


class TestFriction:
    def test_flagged_moments_come_back_newest_first(self):
        vitals.flag("friction", "/kitchen/abc", "phone", "search lagged")
        vitals.flag("note", "/trip", "computer", "x" * 900)
        got = vitals.summary()["friction"]
        assert [g["route"] for g in got] == ["/trip", "/kitchen"]
        assert len(got[0]["detail"]) == 500

    def test_unknown_kind_is_refused(self):
        with pytest.raises(ValueError):
            vitals.flag("praise")


class TestOpens:
    """How often each section is opened: numbers only (web/src/shared/opens.js)."""

    def test_counts_by_section_and_device_and_keeps_no_page(self):
        def opened(route, device="phone"):
            return {"name": "open", "route": route, "device": device}
        assert vitals.record([opened("/money/activity?q=x"), opened("/money"), opened("/money", "computer"),
                              opened("/today", "toaster"), opened("/wp-admin"), vital()]) == {"kept": 5, "skipped": 1}
        assert vitals.summary()["opens"] == [
            {"section": "/money", "device": "phone", "count": 2, "days": 1},
            {"section": "/money", "device": "computer", "count": 1, "days": 1},
            {"section": "/today", "device": "other", "count": 1, "days": 1},
        ]
