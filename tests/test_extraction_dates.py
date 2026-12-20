"""Years for dates a photo prints without one: the model is told to assume today's year, code fixes the rest."""

from datetime import date

import pytest

from labor_radar.extraction import Draft, place_in_time


def draft(*days, period=None):
    shifts = [{"date": d, "start": "17:00", "end": "22:00"} for d in days]
    extra = {"pay_period_start": period[0], "pay_period_end": period[1]} if period else {}
    return Draft.model_validate({"document_type": "schedule", "shifts": shifts, "unreadable": [], **extra})


def dates(d):
    return [s.date.isoformat() for s in d.shifts]


def test_a_schedule_over_new_year_photographed_in_december_puts_january_in_the_next_year():
    placed = place_in_time(draft("2026-12-28", "2026-12-30", "2026-01-01", "2026-01-04"), date(2026, 12, 30))
    assert dates(placed) == ["2026-12-28", "2026-12-30", "2027-01-01", "2027-01-04"]
    assert placed.year_adjusted


def test_the_same_schedule_photographed_in_january_puts_december_in_the_year_before():
    placed = place_in_time(draft("2027-12-28", "2027-12-30", "2027-01-01", "2027-01-09",
                                 period=("2027-12-28", "2027-01-10")), date(2027, 1, 12))
    assert dates(placed) == ["2026-12-28", "2026-12-30", "2027-01-01", "2027-01-09"]
    assert (placed.pay_period_start, placed.pay_period_end) == (date(2026, 12, 28), date(2027, 1, 10))


def test_a_december_schedule_photographed_in_january_is_last_december():
    placed = place_in_time(draft("2027-12-14", "2027-12-27"), date(2027, 1, 5))
    assert dates(placed) == ["2026-12-14", "2026-12-27"]


@pytest.mark.parametrize(("days", "today"), [
    (("2026-10-05", "2026-10-18"), date(2026, 12, 20)),            # an ordinary past schedule
    (("2026-12-28", "2027-01-10"), date(2026, 12, 20)),            # the year was printed: already right
    (("2027-01-04", "2027-01-15"), date(2026, 12, 20)),            # next weeks' schedule
    (("9999-12-31", "2026-10-07"), date(2026, 12, 20)),            # nonsense is left for intake to refuse
])
def test_dates_that_already_make_sense_are_left_alone(days, today):
    original = draft(*days)
    placed = place_in_time(original, today)
    assert placed == original and not placed.year_adjusted


def test_february_29_that_cannot_move_is_left_for_the_worker():
    original = draft("2028-02-29", "2028-03-02")
    assert place_in_time(original, date(2027, 12, 20)) == original
