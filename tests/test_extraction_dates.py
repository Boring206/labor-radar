"""Years for dates a photo prints without one. The model copies dates as printed; code picks the year:
a printed year is kept, and a date without one is placed by the printed dates near it, or else as
work already done (up to two months ahead of today)."""

import json
from datetime import date

import pytest

from labor_radar.extraction import parse_draft


def read(*days, today, period=None):
    reply = {"document_type": "schedule", "unreadable": [],
             "shifts": [{"date": d, "start": "17:00", "end": "22:00"} for d in days]}
    if period:
        reply |= {"pay_period_start": period[0], "pay_period_end": period[1]}
    return parse_draft(json.dumps(reply), today)


def dates(draft):
    return [s.date.isoformat() for s in draft.shifts]


def test_a_schedule_over_new_year_photographed_in_december_puts_january_in_the_next_year():
    draft = read("12-28", "12-30", "01-01", "01-04", today=date(2026, 12, 30))
    assert dates(draft) == ["2026-12-28", "2026-12-30", "2027-01-01", "2027-01-04"]
    assert draft.year_adjusted


def test_the_same_schedule_photographed_in_january_puts_december_in_the_year_before():
    draft = read("12-28", "01-04", today=date(2027, 1, 5), period=("12/28", "1/10"))
    assert dates(draft) == ["2026-12-28", "2027-01-04"]
    assert (draft.pay_period_start, draft.pay_period_end) == (date(2026, 12, 28), date(2027, 1, 10))
    assert draft.year_adjusted


def test_a_december_schedule_photographed_in_january_is_last_december():
    draft = read("12-01", "12-14", today=date(2027, 1, 5))
    assert dates(draft) == ["2026-12-01", "2026-12-14"]
    assert draft.year_adjusted


@pytest.mark.parametrize("days, today, expected", [
    (("10-05", "10-18"), date(2026, 12, 20), ["2026-10-05", "2026-10-18"]),
    (("05-10", "05-20"), date(2026, 12, 20), ["2026-05-10", "2026-05-20"]),
    (("12-28", "01-02"), date(2026, 12, 20), ["2026-12-28", "2027-01-02"]),
])
def test_dates_without_a_year_are_work_already_done_or_coming_within_two_months(days, today, expected):
    draft = read(*days, today=today)
    assert dates(draft) == expected


def test_a_year_printed_on_the_photo_is_kept_even_months_ahead():
    draft = read("2027-03-01", "03-02", today=date(2026, 12, 20))
    assert dates(draft) == ["2027-03-01", "2027-03-02"]


def test_dates_without_a_year_follow_the_printed_pay_period():
    draft = read("12-28", "01-02", today=date(2026, 12, 20), period=("2026-12-28", "2027-01-10"))
    assert dates(draft) == ["2026-12-28", "2027-01-02"]
    assert not draft.year_adjusted


def test_february_29_lands_in_a_leap_year_and_never_crashes():
    assert dates(read("02-29", "09-01", today=date(2028, 9, 20))) == ["2028-02-29", "2028-09-01"]
    assert dates(read("2028-02-29", "03-01", today=date(2026, 12, 20))) == ["2028-02-29", "2028-03-01"]


def test_a_printed_date_that_does_not_exist_is_listed_for_the_worker():
    draft = read("2026-02-29", "2026-03-01", today=date(2026, 12, 20))
    assert dates(draft) == ["2026-03-01"]
    assert "2026-02-29" in draft.unreadable[0]


def test_a_far_away_printed_year_is_left_for_the_intake_checks():
    assert dates(read("9999-12-31", today=date(2026, 12, 20))) == ["9999-12-31"]


def test_a_schedule_stays_one_stretch_when_its_dates_straddle_the_two_month_line():
    # On 2026-12-27 the line is 2027-02-27: 02-27 alone would go to 2027 and 02-28 alone to 2026.
    placed = dates(read("02-01", "02-15", "02-27", "02-28", today=date(2026, 12, 27)))
    assert len({d[:4] for d in placed}) == 1 and placed == sorted(placed)
