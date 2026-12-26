"""Table releases in Needs you (server/attention.py): which of them are tonight's."""

from datetime import datetime


class TestAReleaseJustAfterMidnight:
    """By the date alone, a 12:00am release was tomorrow's until it had happened."""

    def at(self, monkeypatch, now, drops, zone=None):
        from types import SimpleNamespace

        from app.services import drop_alarms
        from apps.trip import trips, when
        from server import attention

        alarms = [SimpleNamespace(restaurant=SimpleNamespace(id=n, name="Place {}".format(n)), drop_at=at, target_dates=[], surprise_dates=[],
                                  summary=lambda: "")
                  for n, at in enumerate(drops)]
        monkeypatch.setattr(drop_alarms, "plan_alarms", lambda *a, **k: alarms)
        monkeypatch.setattr(trips, "active", lambda *a, **k: ["a-trip"] if zone else [])
        if zone:
            from zoneinfo import ZoneInfo
            monkeypatch.setattr(when, "zone", lambda trip_id=None: ZoneInfo(zone))
        return attention.dining_drops(now)

    def test_tonight_is_until_an_hour_past_midnight(self, monkeypatch):
        found = self.at(monkeypatch, datetime(2026, 11, 14, 23, 50),
                        [datetime(2026, 11, 15, 0, 0), datetime(2026, 11, 15, 0, 30), datetime(2026, 11, 15, 9, 0)])
        assert [(i["title"], i["level"]) for i in found] == [
            ("Place 0 releases tables tonight at 12:00am (midnight)", "now"),
            ("Place 1 releases tables tonight at 12:30am", "today")]

    def test_abroad_the_day_is_the_trips(self, monkeypatch):
        # 6am in New York is 8pm in Tokyo: its day ends at 10am here, and the hour after.
        found = self.at(monkeypatch, datetime(2026, 11, 14, 6, 0),
                        [datetime(2026, 11, 14, 9, 0), datetime(2026, 11, 14, 12, 0)], "Asia/Tokyo")
        assert [i["title"] for i in found] == ["Place 0 releases tables at 9:00am"]
