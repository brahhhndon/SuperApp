"""Booking windows, against the trip's real "How to book" sentences.

Copied from the Mexico City Places database on 2026-10-13, which is also the
`TODAY` these tests run on — the answers below are the ones that mattered that
day, ten days before the trip.
"""

from datetime import date

import pytest

from apps.trip import booking

TODAY = date(2026, 10, 13)

CONTRAMAR = ("OpenTable; 30-day window, so every trip date is open now. Weekends go fast — "
             "or walk in at opening.")
ROSETTA = "OpenTable (Rosetta Mexico). Weekend dinners fill 4–6 weeks out; weekday lunch is easier."
PUJOL = ("Reservar button on pujol.com.mx (guides disagree on OpenTable vs SevenRooms). Prime "
         "slots go ~3 months out; ~2 months out often only 9:30pm is left. Check daily for "
         "cancellations.")
BAR_MAURO = ("Reservations strongly advised (tiny seated bar, now #10 World's 50 Best 2026); "
             "book 1–2+ weeks ahead for weekends via Instagram @barmauromx.")
ESQUINA = ("Very hard to get: Michelin says reservations only by Instagram DM (@esquinacomun); "
           "Michelin page also shows an OpenTable button. Request 2–4+ weeks ahead.")
CASA_AZUL = ("Official timed tickets only: boletos.museofridakahlo.org.mx (no box office). "
             "Sells out — Tiqets/GetYourGuide/Viator resell as backup.")
ARENA_HOURS = ("Shows: Fri 20:00 (Viernes Espectacular), Sun 17:00 (Domingo Familiar), usually "
               "also Tue ~19:30. The card is posted about a week ahead; no Oct 23-Nov 2 events "
               "were posted as of Oct 10. · Closed: No shows on other days")
PLONK = "OpenTable (opentable.com.mx/r/plonk-ciudad-de-mexico); a few days ahead."
JOWONG = ("Tock (exploretock.com/jowong-ciudad-de-mxico) or +52 56 2544 9746; book ~1 week "
          "ahead, more for the prime-rib group feast.")
LUCKY = ("OpenTable or +52 55 5069 9326 / Instagram @luckycdmx; same-day usually OK except "
         "sunset weekends.")
TAVERNA = "OpenTable (Taverna, General Prim 34) or call +52 55 1701 7901."
FOMA = ("OpenTable via fomabar.com; parties of 7+ email info@fomabar.com. Book several days "
        "ahead for weekends.")
TEOTIHUACAN = ("Balloon: Viator/GetYourGuide (Volare, Flying Pictures…), ~US$180–230 with CDMX "
               "pickup ~4:30–5:30am, back ~1:30pm. Confirm site entry is included; skip ~$11 "
               "'experiences'.")


class TestReadingTheWindow:
    @pytest.mark.parametrize("text,kind,days", [
        (CONTRAMAR, "release", 30),
        (ROSETTA, "lead", 42),          # the cautious end of 4–6 weeks
        (PUJOL, "lead", 90),            # 3 months, not the 2 that follows it
        (BAR_MAURO, "lead", 14),
        (ESQUINA, "lead", 28),
        (PLONK, "lead", 3),
        (JOWONG, "lead", 7),
        (LUCKY, "lead", 0),
        (FOMA, "lead", 4),
        (TAVERNA, None, None),
        (TEOTIHUACAN, None, None),      # prices and pickup times are not windows
    ])
    def test_windows(self, text, kind, days):
        window = booking.read_window(text)
        assert (window.kind, window.days) == (kind, days)

    def test_a_shows_release_window_lives_in_its_hours_note(self):
        window = booking.read_window("Ticketmaster MX (search \"lucha libre CMLL\")", ARENA_HOURS)
        assert (window.kind, window.days) == ("release", 7)

    def test_sells_out_is_noticed_without_a_number(self):
        window = booking.read_window(CASA_AZUL)
        assert window.kind is None and window.sells_out


def check(text, on, state="To book"):
    return booking.check(state, on, booking.read_window(text), TODAY)


class TestTheTripOnTheThirteenth:
    """What the list said on 2026-10-13, ten days out."""

    def test_pujol_is_already_past_its_window(self):
        result = check(PUJOL, date(2026, 10, 28))
        assert result.status == "late"
        assert "3 months" in result.detail

    def test_rosetta_thursday_is_late_too(self):
        assert check(ROSETTA, date(2026, 10, 29)).status == "late"

    def test_bar_mauro_saturday_is_late_by_two_days(self):
        result = check(BAR_MAURO, date(2026, 10, 24))
        assert result.status == "late"
        assert result.by == date(2026, 10, 10)

    def test_esquina_comun_sunday_is_late(self):
        assert check(ESQUINA, date(2026, 11, 1)).status == "late"

    def test_contramar_is_bookable_now_not_late(self):
        """The release-window case. A 30-day window opened on Sept 27; reading
        it as 'fills 30 days out' would call it late on the day it opened."""
        result = check(CONTRAMAR, date(2026, 10, 27))
        assert result.status == "open"
        assert result.by == date(2026, 9, 27)

    def test_lucha_libre_cannot_be_booked_until_the_card_is_posted(self):
        result = booking.check("To book", date(2026, 10, 30),
                               booking.read_window("", ARENA_HOURS), TODAY)
        assert result.status == "opens"
        assert result.by == date(2026, 10, 23)

    def test_casa_azul_sells_out_so_it_is_book_now(self):
        assert check(CASA_AZUL, date(2026, 10, 28)).status == "open"

    def test_a_few_days_ahead_is_not_urgent_yet(self):
        result = check(PLONK, date(2026, 10, 31))
        assert result.status == "upcoming"
        assert result.by == date(2026, 10, 28)

    def test_due_inside_three_days(self):
        result = check(JOWONG, date(2026, 10, 22))
        assert result.status == "due"
        assert "Thu Oct 15" in result.detail

    def test_no_window_is_unknown_not_fine(self):
        assert check(TAVERNA, date(2026, 10, 27)).status == "unknown"


class TestTheBookingColumnWins:
    def test_booked_is_booked_whatever_the_window(self):
        assert check(PUJOL, date(2026, 10, 28), state="Booked").status == "booked"

    def test_no_booking_needed(self):
        assert check(PUJOL, date(2026, 10, 28), state="No booking needed").status == "none-needed"

    def test_an_undated_stop(self):
        assert booking.check("To book", None, booking.read_window(PUJOL), TODAY).status == "unknown"


def test_most_urgent_orders_by_rank_then_date():
    a = booking.BookingCheck("upcoming", "", date(2026, 10, 20))
    b = booking.BookingCheck("late", "", date(2026, 10, 1))
    c = booking.BookingCheck("open", "", None)
    assert booking.most_urgent([a, c, b]) is b
    assert booking.most_urgent([]) is None


class TestIsBooked:
    """Reservation status wins where it is set; the Booking column alone only
    when there is no status (a copy saved before there was one)."""

    def test_the_status_decides(self):
        assert booking.is_booked({"booking": {"status": "booked"}, "booking_state": "To book"}) is True
        assert booking.is_booked({"booking": {"status": "cancelled"}, "booking_state": "Booked"}) is False

    def test_the_column_only_without_a_status(self):
        assert booking.is_booked({"booking_state": "Booked"}) is True
        assert booking.is_booked({}) is False



@pytest.mark.parametrize("text", [
    "Free cancellation up to 7 days before arrival", "Free cancellation 7 days before",
    "Cancel 2 days ahead for a full refund", "Pay the balance 3 weeks before your stay",
])
def test_a_cancellation_term_is_not_a_time_to_book(text):
    assert booking.read_window(text).kind is None


@pytest.mark.parametrize("text, days", [
    ("Book 3 weeks ahead, free cancellation up to 7 days before arrival", 21),
    ("Free cancellation up to 7 days before arrival. Fills 4-6 weeks out", 42),
    ("Book 2 weeks before your visit", 14),
])
def test_the_booking_window_beside_one_is_still_read(text, days):
    found = booking.read_window(text)
    assert (found.kind, found.days) == ("lead", days)
