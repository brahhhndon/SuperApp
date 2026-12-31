"""Dates around New Year (core/new_year.py), with made-up emails.

On Dec 30 2026 the mail model gave "Arriving Jan 5" the year of the email in 4
made-up emails of 5: a delivery almost a year in the past.
"""

from __future__ import annotations

from datetime import date

import pytest

from core import mail_extract as mx
from core import new_year


def read(kind, received, text, subject="Your order", **fields):
    """The email as the app reads it, when the model answers with these fields."""
    pairs = [{"key": k, "value": v} for k, v in fields.items()]
    source, found = mx.extract("hello@shop.example", subject, "", text, received,
                               lambda prompt: [{"kind": kind, "fields": pairs}])
    assert source == "model"
    return found[0][1]


class TestADelivery:
    @pytest.mark.parametrize("received, text, said, meant", [
        (date(2026, 12, 30), "Order 88123 from Kiln & Co. Arriving Jan 5.", "2026-01-05", "2027-01-05"),
        (date(2026, 12, 29), "Order 5520. Estimated delivery: Monday, January 11.", "2026-01-11", "2027-01-11"),
        (date(2026, 12, 31), "Order 7. Arriving tomorrow.", "2026-01-01", "2027-01-01"),
        (date(2026, 11, 28), "Order 7. Ships in time for February 3.", "2026-02-03", "2027-02-03"),
        # A year elsewhere in the email is not the delivery's.
        (date(2026, 12, 30), "Order 7 placed December 30, 2026. Arriving Jan 5. © 2026 Kiln & Co.",
         "2026-01-05", "2027-01-05"),
        (date(2026, 12, 30), "Arriving Jan 5 by 8pm, ordered Dec 30, 2026.", "2026-01-05", "2027-01-05"),
    ])
    def test_in_the_new_year_gets_the_new_year(self, received, text, said, meant):
        assert read("order", received, text, order_number="7", expected=said)["expected"] == meant

    @pytest.mark.parametrize("received, text, said", [
        (date(2026, 12, 30), "Arriving Jan 5.", "2027-01-05"),                 # read right the first time
        (date(2026, 12, 28), "Arriving Dec 31.", "2026-12-31"),
        (date(2027, 1, 2), "Late: it was due Dec 29.", "2026-12-29"),          # a late parcel is late
        (date(2027, 1, 2), "Arriving Jan 5.", "2027-01-05"),
        (date(2026, 6, 10), "Estimated delivery: June 15.", "2026-06-15"),
        (date(2026, 12, 30), "Delivered January 5, 2026.", "2026-01-05"),      # the email says the year
        (date(2026, 12, 30), "Delivered 1/5/26.", "2026-01-05"),
        (date(2026, 12, 30), "Arriving Jan 5.", "soon"),
        (None, "Arriving Jan 5.", "2026-01-05"),                               # nothing to go by
    ])
    def test_that_is_right_is_left_alone(self, received, text, said):
        assert read("order", received, text, order_number="7", expected=said)["expected"] == said

    def test_an_order_of_december_read_in_january_is_last_years(self):
        out = read("order", date(2027, 1, 2), "Ordered Dec 30. Arriving Jan 5.", order_number="7",
                   date="2027-12-30", expected="2027-01-05")
        assert (out["date"], out["expected"]) == ("2026-12-30", "2027-01-05")


class TestABooking:
    def test_a_table(self):
        assert read("reservation", date(2026, 12, 28), "Gullwing, table for 2, Sat Jan 2 at 6:30 PM.",
                    restaurant="Gullwing", date="2026-01-02")["date"] == "2027-01-02"

    def test_a_flight_keeps_its_times(self):
        out = read("flight", date(2026, 12, 28), "TS 482, Dec 31 11:40pm, lands Jan 1 4:05am.", flight_number="TS482",
                   departs="2026-12-31T23:40", arrives="2026-01-01T04:05")
        assert (out["departs"], out["arrives"]) == ("2026-12-31T23:40", "2027-01-01T04:05")

    def test_a_stay_over_new_year(self):
        out = read("lodging", date(2026, 12, 20), "Dec 30 to Jan 3", name="The Marrow Inn",
                   check_in="2026-12-30", check_out="2026-01-03")
        assert (out["check_in"], out["check_out"]) == ("2026-12-30", "2027-01-03")

    def test_the_receipt_of_a_stay_that_ended_stays_in_the_past(self):
        assert read("lodging", date(2027, 1, 20), "Thank you for staying Dec 12", name="The Marrow Inn",
                    check_in="2026-12-12")["check_in"] == "2026-12-12"


@pytest.mark.parametrize("text", [
    "January 5, 2026", "Jan. 5th 2026", "Mon 5 January 2026", "5th of Jan, 2026", "2026-01-05", "01/05/2026", "5.1.26",
    "Jan 5 - 8, 2026", "Jan 5 to Sun, Feb 1, 2026", "5 - 8 Jan 2026"])
def test_a_year_the_words_give_is_kept(text):
    assert new_year.ahead("2026-01-05", date(2026, 12, 30), "Your visit: " + text) == "2026-01-05"


@pytest.mark.parametrize("text", ["", "Jan 5", "Jan 15, 2026", "Jan 5, 2025", "Order 12026-01-05", "11/5/26", "Jan 5 2026123"])
def test_any_other_year_is_not_that_dates(text):
    assert new_year.ahead("2026-01-05", date(2026, 12, 30), text) == "2027-01-05"


def test_a_date_that_is_wrong_some_other_way_is_not_touched():
    assert new_year.ahead("2019-01-05", date(2026, 12, 30), "Jan 5") == "2019-01-05"
    assert new_year.ahead("2028-02-29", date(2028, 12, 30), "Feb 29") == "2028-02-29"
    assert new_year.behind("2031-12-30", date(2027, 1, 2), "Dec 30") == "2031-12-30"


def test_a_long_message_is_searched_quickly():
    import time

    began = time.process_time()
    for unit in ("Jan 5 - ", "5 ", "Jan 5 to ", "1/5/", " ", "5 to abc "):
        new_year.ahead("2026-01-05", date(2026, 12, 30), unit * (1_000_000 // len(unit)))
    assert time.process_time() - began < 5
