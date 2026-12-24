"""Opening hours, against the sentences the trip's Places database really holds.

Every string here is copied from the Mexico City trip's `Hours` column as it
stood on 2026-10-13. Each was written by a person or a model doing research,
not by a form, which is the whole difficulty — and the reason these tests use
the real sentences rather than tidy ones.
"""

from datetime import date

import pytest

from apps.trip import hours

FRI, SAT, SUN, MON, TUE, WED, THU = (date(2026, 10, d) for d in (23, 24, 25, 26, 27, 28, 29))

ROSETTA = "Mon-Sat 13:00-17:30 & 18:30-23:00 · Closed: Sun"
CONTRAMAR = "Mon-Fri 12:00-20:00; Sat-Sun 11:00-20:00"
VORAZ = "Mon-Sat 13:00-01:00; Sun 13:00-22:00"
CASA_AZUL = ("Tue & Thu-Sun 10:00-18:00; Wed 11:00-18:00 (Thu 'Noche Azul' 17:15-21:00) "
             "· Closed: Mon")
TAVERNA = ("Sources conflict. Chilango (Dec 2023): Tue-Wed 13:30-00:00, Thu-Sat 13:30-01:00, "
           "Sun 13:30-19:00. AAA: Mon-Sat 14:00-23:00. · Closed: unknown (Mon per Chilango, "
           "Sun per AAA)")
BAR_MAURO = ("Mon & Wed–Thu 5–11pm; Fri–Sat 4pm–midnight; Sun 3–10pm (Time Out México, Feb "
             "2025). World's 50 Best listing (2026) says open Tue–Sun. · Closed: Conflicting: "
             "Time Out (2025) omits Tuesday; 50 Best (2026) omits Monday — verify on Instagram "
             "@barmauromx")
ESQUINA = "Thu 4–10pm; Fri 1–11pm; Sat–Sun 1–10pm (MICHELIN 2026) · Closed: Mon, Tue, Wed"
BIJOU = "Tue-Sat 19:00-02:00 · Closed: Sun; Mon"
HANDSHAKE = "Sun-Thu 18:00-01:00; Fri-Sat 18:00-02:00"
TACO_ROOM = ("Wed–Mon 1–11pm; seatings Mon/Wed/Thu 1:30, 4:30, 8:30pm; Fri–Sun 1, 3:30, 6, "
             "8:30pm (tacotastingroom.com, 2026) · Closed: Tuesday")
BARRAGAN = ("Guided visits by appointment only; days and slot times are shown only in the "
            "ticketing app (not confirmed). Bookstore Mon-Fri 11:00-17:00, Sat 11:00-14:00. "
            "· Closed: unknown (bookstore closed Sun)")
ARCA = ("Public experiences on weekends (and long weekends) only; private experiences on "
        "weekdays with 48h notice (priced for 10+ people). Amanecer chinampero departs "
        "05:30-06:30; each experience is at least 3 hours. · Closed: No public experiences Mon-Fri")
MIRALTO = ("Mon 9am–8pm; Tue–Thu 9am–11pm; Fri–Sat 9am–midnight; Sun 9am–10pm (The Rooftop "
           "Guide, 2023 — verify)")
LINDY = "All-day restaurant; exact hours not published in sources (Infatuation 2026) · Closed: Unknown"
KING_COLE = "Mon–Sat 11:30am–2am; Sun 11am–1am; smoking lounge nightly 7pm–2am (Marriott, 2026)"


def at(text, on, time):
    window, exact = hours.stop_window(time)
    return hours.check(hours.parse(text), on, window, exact)


class TestTheTripsOwnStops:
    """The itinerary's actual stops, checked against their places' hours."""

    def test_rosetta_thursday_dinner_is_open(self):
        assert at(ROSETTA, THU, "Dinner").status == "open"

    def test_contramar_tuesday_at_two(self):
        assert at(CONTRAMAR, TUE, "~2pm").status == "open"

    def test_voraz_saturday_after_ten_runs_past_midnight(self):
        assert at(VORAZ, date(2026, 10, 31), "~22:15").status == "open"

    def test_casa_azul_opens_at_eleven_on_wednesdays_only(self):
        assert at(CASA_AZUL, WED, "11:00").status == "open"
        # Ten o'clock is an opening time on other days, not on Wednesday.
        assert at(CASA_AZUL, WED, "10:00").status == "outside"

    def test_casa_azul_thursday_night_aside_is_not_its_schedule(self):
        """'(Thu Noche Azul 17:15-21:00)' is an exception, not the hours.
        Reading it as the hours would say the museum is open at eight."""
        assert at(CASA_AZUL, THU, "20:00").status == "outside"

    def test_an_aside_that_would_parse_is_still_an_aside(self):
        """The real Casa Azul note is safe by luck: the quoted name sits
        between the day and the time, so the aside never reads as hours.
        Written the other way round it would — and this is the case the
        parenthesis stripping exists for. Breaking it fails only this test."""
        text = "Tue & Thu-Sun 10:00-18:00; Wed 11:00-18:00 (Thu 17:15-21:00 Noche Azul) · Closed: Mon"
        assert at(text, THU, "20:00").status == "outside"

    def test_bijou_late_on_a_friday(self):
        assert at(BIJOU, FRI, "Late").status == "open"

    def test_handshake_wednesday_night(self):
        assert at(HANDSHAKE, WED, "Night").status == "open"

    def test_esquina_comun_sunday_dinner(self):
        assert at(ESQUINA, date(2026, 11, 1), "Dinner").status == "open"


class TestWhatItMustCatch:
    def test_a_named_closed_day(self):
        result = at(ROSETTA, SUN, "Dinner")
        assert result.status == "closed"
        assert "Sunday" in result.detail

    def test_full_day_names_in_the_closed_clause(self):
        assert at(TACO_ROOM, TUE, "Lunch").status == "closed"

    def test_a_list_of_closed_days(self):
        for day in (MON, TUE, WED):
            assert at(ESQUINA, day, "Dinner").status == "closed"

    def test_a_dinner_at_a_place_that_shuts_at_eight(self):
        """Contramar is a lunch place. 'Dinner' there is the mistake worth
        catching — it closes at 20:00, before Mexico City sits down to eat."""
        result = at(CONTRAMAR, TUE, "Dinner")
        assert result.status == "outside"
        assert "12:00–20:00" in result.detail

    def test_a_day_the_hours_simply_do_not_mention(self):
        """No 'Closed:' clause and no Saturday hours. Probably closed — but
        nothing says so, which is a different thing to report."""
        text = "Mon-Fri 12:00-20:00"
        assert at(text, SAT, "Lunch").status == "not-listed"

    def test_a_day_range_that_wraps_the_week(self):
        schedule = hours.parse(TACO_ROOM)
        assert sorted(schedule.intervals) == [0, 2, 3, 4, 5, 6]


class TestWhatItMustNotClaim:
    def test_sources_that_disagree_are_reported_as_disagreeing(self):
        assert at(TAVERNA, TUE, "Dinner").status == "conflict"

    def test_bar_mauros_conflicting_closed_day_is_not_taken_as_fact(self):
        result = at(BAR_MAURO, SAT, "~6:30pm")
        assert result.status == "conflict"

    def test_an_unknown_closed_clause_closes_nothing(self):
        schedule = hours.parse(TAVERNA)
        assert schedule.closed == set()

    def test_a_bookstores_hours_are_not_the_houses(self):
        """Barragán's only hours are the shop's; visits are by appointment."""
        result = at(BARRAGAN, date(2026, 11, 2), "Morning")
        assert result.status == "unknown"
        assert "appointment" in result.detail

    def test_hours_it_cannot_read(self):
        assert at(LINDY, SAT, "Lunch").status == "unknown"

    def test_nothing_recorded(self):
        assert at("", SAT, "Lunch").status == "unknown"
        assert at(None, SAT, "Lunch").status == "unknown"

    def test_a_weekday_closure_alone_is_not_a_schedule_for_sunday(self):
        """Arca Tierra closes Mon–Fri to the public and gives no Sunday hours.
        'Closed on weekdays' is not 'open on Sunday at dinner time'."""
        result = at(ARCA, date(2026, 11, 1), "Morning")
        assert result.status == "unknown"
        assert at(ARCA, MON, "Morning").status == "closed"

    def test_a_note_that_says_verify_says_so(self):
        result = at(MIRALTO, SAT, "Dinner")
        assert result.status == "open"
        assert "verify" in result.detail


class TestTheClock:
    @pytest.mark.parametrize("start,end,expected", [
        ("13:00", "17:30", (780, 1050)),
        ("18:00", "01:00", (1080, 1500)),        # past midnight
        ("13:30", "00:00", (810, 1440)),
        ("5", "11pm", (1020, 1380)),             # bare start borrows pm
        ("1:30", "9:45pm", (810, 1305)),
        ("11", "2pm", (660, 840)),               # ...unless that passes the end
        ("4pm", "midnight", (960, 1440)),
        ("11:30am", "2am", (690, 1560)),
        ("9am", "8pm", (540, 1200)),
    ])
    def test_ranges(self, start, end, expected):
        assert hours._interval(start, end) == expected

    def test_a_late_stop_reaches_yesterdays_spill(self):
        """King Cole's Saturday runs to 2am. A 01:00 drink early on Sunday
        morning is Saturday's hours, not Sunday's."""
        schedule = hours.parse(KING_COLE)
        assert hours.check(schedule, SUN, (60, 90), exact=True).status == "open"

    @pytest.mark.parametrize("text,window,exact", [
        # Every distinct value of the itinerary's Time column, 2026-10-13.
        ("Dinner (time TBD)", (1170, 1320), False),
        ("7–11pm", (1140, 1380), False),
        ("8–10am", (480, 600), False),
        ("~4:30am pickup", (270, 330), True),
        ("~2:30pm", (870, 930), True),
        ("Late afternoon", (960, 1140), False),
        ("Late morning", (630, 750), False),
        ("Early evening", (1020, 1140), False),
        ("Midday", (720, 900), False),
        ("Sunset", (1050, 1140), False),
        ("Dusk", (1080, 1170), False),
        ("12:00 → 2pm", (720, 780), True),
        ("8:30", (510, 570), True),
        ("En route", None, False),
        ("Drinks", None, False),
        ("All day", None, False),
        ("12:30", (750, 810), True),
        ("~6:30pm", (1110, 1170), True),
        ("~22:15", (1335, 1395), True),
        ("Dinner", (1170, 1320), False),
        ("Nightcap", (1320, 1500), False),
        ("Late", (1320, 1500), False),
        ("Alt.", None, False),
        ("After", None, False),
        ("", None, False),
    ])
    def test_stop_times(self, text, window, exact):
        assert hours.stop_window(text) == (window, exact)


@pytest.mark.parametrize("text", ["Open 24 hours (Google Maps, Oct 2026)", "24 hours", "Daily 24 hours", "Open 24/7"])
def test_open_all_day_is_open_at_three_in_the_morning(text):
    schedule = hours.parse(text)
    assert hours.check(schedule, date(2026, 10, 29), (180, 181), exact=True).status == "open"


def test_all_day_on_named_days_only():
    schedule = hours.parse("Fri-Sat 24 hours; Sun-Thu 09:00-23:00")
    assert hours.check(schedule, date(2026, 10, 31), (180, 181), exact=True).status == "open"
    assert hours.check(schedule, date(2026, 10, 27), (180, 181), exact=True).status == "outside"


def test_notions_house_format():
    """The format the Places rows were rewritten into on Oct 18."""
    schedule = hours.parse("Mon-Fri 08:00-12:00, 14:00-18:00; Sat 09:00-14:00 · Closed: Sun (Google Maps, Oct 2026)")
    assert hours.check(schedule, date(2026, 10, 27), (13 * 60, 13 * 60 + 1), exact=True).status == "outside"
    assert hours.check(schedule, date(2026, 10, 27), (15 * 60, 15 * 60 + 1), exact=True).status == "open"
    assert hours.check(schedule, date(2026, 11, 1), (15 * 60, 15 * 60 + 1), exact=True).status == "closed"


# The shape the Notion research settled on on 2026-10-22: Google Maps first,
# then the sources that disagree with it.
MASCOTA_2026 = ("Sources conflict. Google Maps: Mon-Wed 13:00-23:30; Thu 13:00-00:00; Fri-Sat "
                "13:00-02:00; Sun 13:00-23:00. Chilango (Apr 2025): Mon-Sun 09:00-23:00 (Google "
                "Maps, Oct 2026)")
MAURO_2026 = ("Sources conflict. Google Maps: Mon, Wed 17:00-23:00; Thu 17:00-00:00; Fri-Sat "
              "16:00-00:00; Sun 15:00-22:00 · Closed: Tue (Time Out México, Feb 2025, agrees on "
              "open days). World's 50 Best (2026): open Tue-Sun · Closed: Mon (Google Maps, Oct 2026)")
MIXQUIC_2026 = ("Sources conflict. Google Maps (parish): Mon-Tue 10:00-15:00; Thu-Fri 10:00-15:00; "
                "Sat-Sun 10:00-14:00 · Closed: Wed. Event: Día de Muertos events Oct 31–Nov 2, "
                "2026 (Google Maps, Oct 2026)")
BARRAGAN_2026 = ("Sources conflict. Google Maps: Mon 12:00-14:00; Tue 11:00-16:00 · Closed: Sun. "
                 "Venue site: guided visits by appointment only (slots shown in ticketing app); "
                 "bookstore Mon-Fri 11:00-17:00 (Google Maps, Oct 2026)")


class TestGoogleMapsFirst:
    def test_only_the_google_maps_hours_are_read(self):
        """Read whole, Chilango's 09:00 opening was merged in as a second Monday."""
        schedule = hours.parse(MASCOTA_2026)
        assert schedule.intervals[0] == [(780, 1410)]
        assert schedule.basis == "Google Maps"
        assert not schedule.conflict

    def test_the_answer_says_whose_hours_it_used(self):
        result = at(MASCOTA_2026, MON, "Dinner")
        assert result.status == "open"
        assert "per Google Maps" in result.detail

    def test_the_other_sources_closed_day_is_not_taken(self):
        """50 Best says closed Monday; Google Maps says Tuesday. Google Maps wins."""
        assert at(MAURO_2026, MON, "~6:30pm").status == "open"
        assert at(MAURO_2026, TUE, "~6:30pm").status == "closed"

    def test_a_labeled_google_maps_part_is_read(self):
        schedule = hours.parse(MIXQUIC_2026)
        assert schedule.closed == {2}
        assert schedule.intervals[5] == [(600, 840)]

    def test_by_appointment_from_any_source_still_decides(self):
        assert at(BARRAGAN_2026, MON, "~12:30").status == "unknown"

    def test_an_old_style_conflict_is_still_a_conflict(self):
        assert at(TAVERNA, TUE, "Dinner").status == "conflict"


class TestANamedClosedDay:
    """A place the note says is closed that day is closed, however the note spells it, and whatever range
    ("Daily", "Mon-Sun") the day also falls in (review 2026-12-24)."""

    @pytest.mark.parametrize("text", [
        "Daily 1pm-11pm · Closed Mondays", "Daily 1pm-11pm · Closed Monday", "Daily 1pm-11pm · Closed Mon",
        "Daily 1pm-11pm · Closed: Mon", "Daily 1pm-11pm except Monday", "Daily 1pm-11pm, closed Mondays",
        "Mon-Sun 13:00-23:00 (closed on Mondays)", "Closed Mondays; Tue-Sun 1-11pm", "Closed Mondays. Daily 1-11pm",
        "Tue-Sun 1pm-11pm · Closed Mondays"])
    def test_monday_is_closed_and_tuesday_is_open(self, text):
        assert at(text, MON, "19:00").status == "closed"
        assert at(text, TUE, "19:00").status == "open"
        assert hours.minutes_left(hours.parse(text), MON, 19 * 60) is None          # "nearby and open" reads this

    @pytest.mark.parametrize("text", [
        "Daily 1pm-11pm · Closed Mon Nov 2",               # one date, not every Monday
        "Daily 1pm-11pm · Closed Mon lunch",               # part of the day
        "Daily 1pm-11pm · Closed the last Monday of the month",
        "Daily 1pm-11pm; bookstore closed Mondays",        # the shop's day, not the house's
        "Mon 18:00-22:00; Tue-Sun 12:00-22:00 · Closed: Mon"])      # its own hours, by name: the hours stand
    def test_what_does_not_close_every_monday(self, text):
        assert at(text, MON, "19:00").status == "open"
