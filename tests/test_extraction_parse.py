"""Model output → draft: keep every line that reads, list the ones that don't, never drop the whole photo for one field."""

import json
from datetime import date, time

import pytest

from labor_radar.extraction import ExtractionError, parse_draft

TODAY = date(2026, 12, 20)


def reply(shifts, **extra):
    return json.dumps({"document_type": "schedule", "shifts": shifts, "unreadable": [], **extra}, ensure_ascii=False)


def shift(d="2026-10-05", start="17:00", end="22:00", **extra):
    return {"date": d, "start": start, "end": end, **extra}


def test_a_pay_period_copied_as_printed_without_a_year_gets_one():
    # gemini-3.5-flash-lite wrote this for samples/schedule_lin_xiaomei.jpg in 3 of 4 runs on 2026-12-20
    draft = parse_draft(reply([shift()], pay_period_start="10/5", pay_period_end="10/18"), TODAY)
    assert (draft.pay_period_start, draft.pay_period_end) == (date(2026, 10, 5), date(2026, 10, 18))
    assert draft.unreadable == []


@pytest.mark.parametrize("written, expected", [
    ("2026-10-05", date(2026, 10, 5)),
    ("2026/10/5", date(2026, 10, 5)),
    ("10/5", date(2026, 10, 5)),
    ("10-05", date(2026, 10, 5)),
    ("10月5日", date(2026, 10, 5)),
    ("10/5（一）", date(2026, 10, 5)),
    ("10/5 (Mon)", date(2026, 10, 5)),
    ("115/10/05", date(2026, 10, 5)),
    ("115年10月5日", date(2026, 10, 5)),
    ("民國115年10月5日", date(2026, 10, 5)),
    ("中華民國 115 年 10 月 5 日", date(2026, 10, 5)),
    ("26/10/05", date(2026, 10, 5)),
])
def test_shift_dates_written_the_ways_taiwanese_schedules_print_them(written, expected):
    assert parse_draft(reply([shift(d=written)]), TODAY).shifts[0].date == expected


@pytest.mark.parametrize("written, expected", [
    ("17:00", time(17, 0)),
    ("9:30", time(9, 30)),
    ("17：00", time(17, 0)),
    ("24:00", time(0, 0)),
])
def test_times_written_with_one_digit_a_full_width_colon_or_midnight_as_24(written, expected):
    assert parse_draft(reply([shift(end=written)]), TODAY).shifts[0].end == expected


def test_a_shift_with_a_field_the_model_could_not_read_is_listed_and_the_rest_are_kept():
    draft = parse_draft(reply([shift(d="2026-10-05"), shift(d="2026-10-06", start=""), shift(d="2026-10-07", end="25:00")],
                              unreadable=["10/6 上班時間被墨水蓋住"]), TODAY)
    assert [s.date for s in draft.shifts] == [date(2026, 10, 5)]
    assert draft.unreadable[0] == "10/6 上班時間被墨水蓋住"
    assert len(draft.unreadable) == 3
    assert "2026-10-06" in draft.unreadable[1] and "25:00" in draft.unreadable[2]


def test_a_pay_period_that_cannot_be_read_is_dropped_and_listed():
    draft = parse_draft(reply([shift()], pay_period_start="十月初", pay_period_end="2026-10-18"), TODAY)
    assert draft.pay_period_start is None and draft.pay_period_end == date(2026, 10, 18)
    assert any("十月初" in note for note in draft.unreadable)


def test_impossible_dates_are_listed_not_invented():
    draft = parse_draft(reply([shift(d="2/30"), shift(d="13/1")]), TODAY)
    assert draft.shifts == [] and len(draft.unreadable) == 2


@pytest.mark.parametrize("text", [
    "not json",
    json.dumps(["a list"]),
    json.dumps({"shifts": [], "unreadable": []}),
    json.dumps({"document_type": "schedule", "shifts": [], "unreadable": [], "hourly_wage": -5}),
])
def test_output_that_is_not_a_draft_at_all_is_refused(text):
    with pytest.raises(ExtractionError):
        parse_draft(text, TODAY)


def test_a_wage_the_model_wrote_as_zero_counts_as_not_printed():
    draft = parse_draft(reply([shift()], hourly_wage=0, monthly_wage=0), TODAY)
    assert draft.hourly_wage is None and draft.monthly_wage is None and len(draft.shifts) == 1
