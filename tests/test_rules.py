"""One behavior test (or a small group) per rule. Expected amounts are worked out by
hand from the article text, never read back from the engine."""

from datetime import date
from fractions import Fraction

import pytest
from conftest import found, make, make_month, run

from labor_radar import report
from labor_radar.i18n import t
from labor_radar.rules.core import Verdict

MON, TUE, WED, THU, FRI, SAT, SUN = (f"2026-10-{d:02d}" for d in range(5, 12))
NEXT_WEEK = tuple(f"2026-10-{d:02d}" for d in range(12, 19))
OCTOBER_WEEKDAYS = tuple(
    f"2026-10-{d:02d}" for d in (1, 2, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16, 19, 20, 21, 22, 23, 26, 27, 28, 29, 30)
)


# 最低工資法第5條、勞動基準法第21條第1項
def test_hourly_wage_below_minimum_owes_the_gap_for_every_hour():
    a = run(make([(MON, "09:00", "13:00"), (TUE, "09:00", "13:00")], MON, SUN, wage=180))
    [f] = found(a, "minimum_wage", Verdict.VIOLATION)
    assert f.amount == 8 * (196 - 180)


def test_hourly_wage_at_minimum_is_lawful():
    a = run(make([(MON, "09:00", "13:00")], MON, SUN, wage=196))
    assert found(a, "minimum_wage") == []


def test_announced_2027_minimum_applies_from_new_year():
    shifts = [("2026-12-28", "09:00", "13:00"), ("2027-01-04", "09:00", "13:00")]
    a = run(make(shifts, "2026-12-28", "2027-01-10", wage=200))
    [f] = found(a, "minimum_wage", Verdict.VIOLATION)
    assert [d.isoformat() for d in f.dates] == ["2027-01-04"]
    assert f.amount == 4 * (205 - 200)


def test_dates_past_the_wage_table_need_a_human():
    a = run(make([("2028-01-03", "09:00", "13:00")], "2028-01-03", "2028-01-09", wage=200))
    assert [(f.verdict, f.variant) for f in found(a, "minimum_wage")] == [(Verdict.NEEDS_HUMAN, "out_of_range")]


def test_monthly_months_past_the_wage_table_need_a_human():
    a = run(make([], "2028-01-01", "2028-01-31", pay_basis="monthly", agreed_wage=20000))
    assert [(f.verdict, f.variant) for f in found(a, "minimum_wage")] == [(Verdict.NEEDS_HUMAN, "out_of_range")]


def test_2024_basic_wage_and_2025_minimum_wage_are_dated():
    shifts = [("2024-12-30", "09:00", "13:00"), ("2025-01-02", "09:00", "13:00")]
    a = run(make(shifts, "2024-12-30", "2025-01-05", wage=185))
    [f] = found(a, "minimum_wage", Verdict.VIOLATION)
    assert f.params["name"] == "最低工資" and f.amount == 4 * (190 - 185)


def test_pending_proposal_is_shown_but_never_counted(monkeypatch):
    from labor_radar.rules import minimum_wage as mw
    proposal = mw._row(date(2026, 11, 1), "最低工資", 31000, 210, mw.Status.PENDING_APPROVAL, "test")
    monkeypatch.setattr(mw, "TABLE", (*mw.TABLE, proposal))
    a = run(make([("2026-11-02", "09:00", "13:00")], "2026-11-02", "2026-11-08", wage=200))
    assert found(a, "minimum_wage", Verdict.VIOLATION) == []
    [note] = found(a, "minimum_wage", Verdict.NOTE)
    assert (note.variant, note.params["extra"]) == ("pending", "40")
    assert a.claim.shortfall == 0


def test_monthly_wage_below_minimum_owes_the_monthly_gap():
    full_time = [(d, "09:00", "18:00", 60) for d in OCTOBER_WEEKDAYS]
    data = make(full_time, "2026-10-01", "2026-10-31", pay_basis="monthly", agreed_wage=28000)
    [f] = found(run(data), "minimum_wage", Verdict.VIOLATION)
    assert f.amount == 29500 - 28000


# 僱用部分時間工作勞工應行注意事項 陸、二(一)；勞動部常見問答：每月正常工時 174 小時
PART_TIME_OCTOBER = [(d, "09:00", "13:00") for d in OCTOBER_WEEKDAYS]


def test_monthly_part_timer_is_not_held_to_the_full_time_floor():
    a = run(make(PART_TIME_OCTOBER, "2026-10-01", "2026-10-31", pay_basis="monthly", agreed_wage=20000))
    assert found(a, "minimum_wage", Verdict.VIOLATION) == []
    [f] = found(a, "minimum_wage", Verdict.NEEDS_HUMAN)
    assert (f.variant, f.params["hours"], f.params["floor"]) == ("part_time_hours_unknown", "88", "14,919.54")
    assert a.claim.shortfall == 0


def test_monthly_part_timer_below_the_prorated_floor_needs_a_human_with_the_gap():
    a = run(make(PART_TIME_OCTOBER, "2026-10-01", "2026-10-31", pay_basis="monthly", agreed_wage=12000,
                 agreed_monthly_hours=88))
    assert found(a, "minimum_wage", Verdict.VIOLATION) == []
    [f] = found(a, "minimum_wage", Verdict.NEEDS_HUMAN)
    assert f.variant == "part_time" and f.amount == 29500 * Fraction(88, 174) - 12000
    assert a.claim.possible_extra == f.amount


def test_monthly_part_timer_at_the_prorated_floor_is_lawful():
    a = run(make(PART_TIME_OCTOBER, "2026-10-01", "2026-10-31", pay_basis="monthly", agreed_wage=20000,
                 agreed_monthly_hours=88))
    assert found(a, "minimum_wage") == []


def test_monthly_part_timer_premiums_use_the_wage_over_agreed_hours():
    shifts = [("2026-10-05", "08:00", "19:00", 60), ("2026-10-10", "09:00", "13:00")] + PART_TIME_OCTOBER[4:]
    a = run(make(shifts, "2026-10-01", "2026-10-31", pay_basis="monthly", agreed_wage=20000,
                 agreed_monthly_hours=88))
    [overtime] = found(a, "overtime_pay", Verdict.VIOLATION)
    [holiday] = found(a, "holiday_pay", Verdict.VIOLATION)
    assert overtime.amount == 2 * Fraction(20000, 88) * Fraction(4, 3)
    assert holiday.amount == Fraction(20000, 30)


# 勞動部常見問答 7160：174 小時是每週 40 小時算出來的每月平均，21 個工作日的月份只有 168 小時
MONDAY_TO_FRIDAY, TUESDAY_TO_SATURDAY = range(5), range(1, 6)
UNDER_174_HOURS = pytest.mark.parametrize(
    "hours", [{}, {"agreed_monthly_hours": 168}, {"agreed_monthly_hours": 160}], ids=["blank", "168", "160"])


@UNDER_174_HOURS
@pytest.mark.parametrize("week_starts_on", ["monday", "unknown"])
@pytest.mark.parametrize(("month", "weekdays"), [(11, MONDAY_TO_FRIDAY), (3, TUESDAY_TO_SATURDAY)],
                         ids=["mon-fri", "tue-sat"])
def test_forty_hour_weeks_with_under_174_hours_show_the_full_time_gap(month, weekdays, week_starts_on, hours):
    a = run(make_month(2026, month, weekdays, 28590, week_starts_on=week_starts_on, **hours))
    assert found(a, "minimum_wage", Verdict.VIOLATION) == []
    [f] = found(a, "minimum_wage", Verdict.NEEDS_HUMAN)
    assert f.amount == a.claim.possible_extra == 29500 - 28590
    message = report.render(a)["claim"]["settled_message"]
    assert "910" in message and "沒有算出短少" not in message


@UNDER_174_HOURS
@pytest.mark.parametrize("lang", ["zh-TW", "vi", "id", "th"])
def test_the_full_time_gap_is_explained_in_every_language(lang, hours):
    view = report.render(run(make_month(2026, 11, MONDAY_TO_FRIDAY, 28590, **hours)), lang)
    [item] = [i for i in view["needs_human"] if i["rule_id"] == "minimum_wage"]
    assert all(number in item["explanation"] for number in ("28,590", "29,500", "910", "40", "174"))
    [calc] = item["calcs"]
    assert "29,500" in calc["text"] and "28,590" in calc["text"] and calc["amount"] == "910"


def test_the_full_time_gap_says_whether_the_hours_were_left_blank():
    def explanation(**hours):
        [f] = report.render(run(make_month(2026, 11, MONDAY_TO_FRIDAY, 28590, **hours)))["needs_human"]
        return f["explanation"], f["calcs"][0]["text"]
    blank, calc = explanation()
    assert "你沒有填約定工時" in blank and "如果你是全職" in calc
    filled, calc = explanation(agreed_monthly_hours=168)
    assert "你填的是 168 小時" in filled and "如果你是全職" in calc and "沒有填" not in filled


def test_the_same_month_with_174_hours_is_a_violation():
    a = run(make_month(2026, 11, MONDAY_TO_FRIDAY, 28590, agreed_monthly_hours=174))
    [f] = found(a, "minimum_wage")
    assert f.verdict is Verdict.VIOLATION and f.amount == a.claim.shortfall == 910


@pytest.mark.parametrize(("weekdays", "hours", "wage"), [(range(4), 120, 21000), (range(2), 80, 14000)])
def test_a_part_timer_with_no_forty_hour_week_gets_no_full_time_reminder(weekdays, hours, wage):
    a = run(make_month(2026, 11, weekdays, wage, agreed_monthly_hours=hours))
    assert found(a, "minimum_wage") == [] and a.claim.possible_extra == 0


def test_blank_hours_with_no_forty_hour_week_are_prorated_from_the_roster():
    a = run(make_month(2026, 11, range(4), 20000))
    [f] = found(a, "minimum_wage", Verdict.NEEDS_HUMAN)
    assert f.amount == a.claim.possible_extra == 29500 * Fraction(17 * 8, 174) - 20000


@pytest.mark.parametrize(("wage", "gap"), [(28000, 1500), (28400, 1100), (28500, 1000), (28590, 910), (29400, 100)])
def test_a_forty_hour_roster_with_168_hours_shows_the_whole_gap_at_every_wage(wage, gap):
    a = run(make_month(2026, 11, MONDAY_TO_FRIDAY, wage, agreed_monthly_hours=168))
    [f] = found(a, "minimum_wage")
    assert (f.verdict, f.variant) == (Verdict.NEEDS_HUMAN, "full_time_roster")
    assert f.amount == a.claim.possible_shortfall == gap and a.claim.shortfall == 0


def test_the_monthly_minimum_itself_has_no_gap_with_168_hours():
    a = run(make_month(2026, 11, MONDAY_TO_FRIDAY, 29500, agreed_monthly_hours=168))
    assert found(a, "minimum_wage") == []


def test_a_part_timer_with_one_forty_hour_week_keeps_the_prorated_gap():
    data = make_month(2026, 11, range(3), 18000, agreed_monthly_hours=120)
    data["shifts"] += [{"date": d, "start": "09:00", "end": "18:00", "break_minutes": 60}
                       for d in ("2026-11-05", "2026-11-06")]
    [f] = found(run(data), "minimum_wage")
    assert (f.verdict, f.variant) == (Verdict.NEEDS_HUMAN, "part_time")
    assert f.amount == 29500 * Fraction(120, 174) - 18000


@pytest.mark.parametrize(("lang", "not_below"), [("zh-TW", "沒有比它低"), ("vi", "không thấp hơn"),
                                                 ("id", "tidak lebih rendah"), ("th", "ไม่ต่ำกว่า")])
def test_a_wage_below_the_prorated_floor_is_never_said_to_reach_it(lang, not_below):
    view = report.render(run(make_month(2026, 11, MONDAY_TO_FRIDAY, 28000, agreed_monthly_hours=168)), lang)
    [item] = view["needs_human"]
    assert "28,482.76" in item["explanation"] and not_below not in item["explanation"]


@pytest.mark.parametrize("week_starts_on", ["monday", "unknown"])
@pytest.mark.parametrize("hours", [{}, *({"agreed_monthly_hours": h} for h in (174, 168, 160))],
                         ids=["blank", "174", "168", "160"])
def test_full_time_overtime_is_the_same_whichever_monthly_hours_were_typed(hours, week_starts_on):
    a = run(make_month(2026, 11, MONDAY_TO_FRIDAY, 36000, end="20:00", week_starts_on=week_starts_on, **hours))
    assert a.claim.shortfall == 21 * 2 * Fraction(36000, 30 * 8) * Fraction(4, 3) == 8400


@pytest.mark.parametrize(("hours", "wage"), [(120, 21000), (168, 33600)])
def test_without_a_forty_hour_week_overtime_uses_the_wage_over_the_agreed_hours(hours, wage):
    a = run(make_month(2026, 11, range(4), wage, end="20:00", agreed_monthly_hours=hours))
    assert a.claim.shortfall == 17 * 2 * Fraction(wage, hours) * Fraction(4, 3)


@pytest.mark.parametrize("lang", ["zh-TW", "vi", "id", "th"])
def test_the_rate_note_says_when_168_hours_were_read_as_full_time(lang):
    def note(weekdays):
        data = make_month(2026, 11, weekdays, 36000, end="20:00", agreed_monthly_hours=168)
        return report.render(run(data), lang)["claim"]["rate_note"]
    assert "168" in note(MONDAY_TO_FRIDAY) and note(MONDAY_TO_FRIDAY).count("÷") == 2
    assert "168" not in note(range(4)) and note(range(4)).count("÷") == 3


def test_monthly_wage_needs_whole_months():
    data = make([], "2026-10-05", "2026-10-31", pay_basis="monthly", agreed_wage=28000)
    [f] = found(run(data), "minimum_wage")
    assert f.verdict is Verdict.NEEDS_HUMAN and f.variant == "partial_month"


# 勞動基準法第30條第1項、施行細則第20-1條
def test_hours_past_eight_on_a_normal_day_are_overtime():
    a = run(make([(MON, "08:00", "19:00", 60)], MON, SUN))
    [note] = found(a, "regular_hours")
    assert note.verdict is Verdict.NOTE
    assert note.params["overtime"] == "2"


def test_long_days_on_a_holiday_or_a_worked_regular_leave_day_are_counted_too():
    shifts = [(d, "08:00", "19:00", 60) for d in NEXT_WEEK] + [("2026-10-10", "08:00", "20:00", 60)]
    [note] = found(run(make(shifts, MON, NEXT_WEEK[-1])), "regular_hours")
    # 7 天裡有 1 天是休息日，整天另外算；其餘 6 天各 2 小時，加上國慶日 3 小時
    assert (note.params["days"], note.params["overtime"]) == (7, "15")


# 勞動基準法第24條第1項
def test_overtime_crossing_the_two_hour_tier():
    a = run(make([(MON, "08:00", "20:00", 60)], MON, SUN))
    [f] = found(a, "overtime_pay", Verdict.VIOLATION)
    assert f.amount == 2 * 200 * Fraction(1, 3) + 1 * 200 * Fraction(2, 3)


def test_overtime_of_exactly_two_hours_stays_in_the_first_tier():
    a = run(make([(MON, "08:00", "19:00", 60)], MON, SUN))
    [f] = found(a, "overtime_pay", Verdict.VIOLATION)
    assert [c.template for c in f.calcs] == ["calc.overtime_pay.tier1"]
    assert f.amount == 2 * 200 * Fraction(1, 3)


def test_overtime_premium_uses_the_minimum_wage_when_agreed_rate_is_lower():
    a = run(make([(MON, "08:00", "18:00", 60)], MON, SUN, wage=180))
    [f] = found(a, "overtime_pay", Verdict.VIOLATION)
    assert f.amount == 1 * 196 * Fraction(1, 3)


def test_monthly_paid_overtime_includes_the_hour_itself():
    data = make([("2026-10-05", "08:00", "19:00", 60)], "2026-10-01", "2026-10-31",
                pay_basis="monthly", agreed_wage=36000)
    [f] = found(run(data), "overtime_pay", Verdict.VIOLATION)
    assert f.amount == 2 * Fraction(36000, 240) * Fraction(4, 3)


# 勞動基準法第32條第2項（每日12小時）
def test_more_than_twelve_hours_in_a_day_is_a_violation():
    a = run(make([(MON, "07:00", "21:00", 60)], MON, SUN))
    [f] = found(a, "daily_hours_cap")
    assert f.verdict is Verdict.VIOLATION and f.params["hours"] == "13"


def test_exactly_twelve_hours_is_within_the_daily_cap():
    a = run(make([(MON, "07:00", "20:00", 60)], MON, SUN))
    assert found(a, "daily_hours_cap") == []


# 勞動基準法第32條第2項（每月46/54小時）、第36條第3項
def _october(extra_on_last_day: str, consent: str):
    weekdays = [f"2026-10-{d:02d}" for d in (1, 2, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16, 19, 20, 21, 22, 23, 26, 27, 28, 29, 30)]
    shifts = [(d, "08:00", "19:00", 60) for d in weekdays[:-2]]
    shifts += [(weekdays[-2], "08:00", "20:00", 60), (weekdays[-1], "08:00", extra_on_last_day, 60)]
    return run(make(shifts, "2026-10-01", "2026-10-31", overtime_consent=consent))


def test_exactly_46_overtime_hours_in_a_month_is_lawful():
    assert found(_october("20:00", "no"), "monthly_overtime_cap") == []


def test_over_46_without_consent_is_a_violation():
    [f] = found(_october("20:30", "no"), "monthly_overtime_cap")
    assert f.verdict is Verdict.VIOLATION and f.params["overtime"] == "46.5"


def test_over_46_with_unknown_consent_needs_a_human():
    [f] = found(_october("20:30", "unknown"), "monthly_overtime_cap")
    assert f.verdict is Verdict.NEEDS_HUMAN


def test_rest_day_hours_count_toward_the_monthly_cap():
    weekdays = [f"2026-10-{d:02d}" for d in (1, 2, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16, 19, 20, 21, 22, 23, 26, 27, 28, 29, 30)]
    shifts = [(d, "08:00", "19:00", 60) for d in weekdays] + [("2026-10-17", "08:00", "11:00")]
    a = run(make(shifts, "2026-10-01", "2026-10-31"))
    [f] = found(a, "monthly_overtime_cap")
    assert f.params["overtime"] == "47"


# 勞動基準法第34條第2項
def test_exactly_eleven_hours_between_shifts_is_lawful():
    a = run(make([(MON, "13:00", "22:00"), (TUE, "09:00", "17:00")], MON, SUN))
    assert found(a, "shift_rest") == []


def test_ten_and_a_half_hours_between_shifts_is_a_violation():
    a = run(make([(MON, "13:00", "22:00"), (TUE, "08:30", "17:00")], MON, SUN))
    [f] = found(a, "shift_rest")
    assert (f.verdict, f.variant, f.params["rest"]) == (Verdict.VIOLATION, "under_11", "10.5")


def test_shift_crossing_midnight_counts_rest_from_the_next_morning():
    a = run(make([(MON, "18:00", "02:00"), (TUE, "10:00", "18:00")], MON, SUN))
    [f] = found(a, "shift_rest")
    assert f.params["end"] == "2026-10-06 02:00"
    assert f.params["rest"] == "8"


def test_less_than_eight_hours_rest_has_no_exception():
    a = run(make([(MON, "16:00", "00:00"), (TUE, "07:00", "12:00")], MON, SUN))
    [f] = found(a, "shift_rest")
    assert f.variant == "under_8"


def test_split_shift_on_one_day_is_not_a_shift_change():
    a = run(make([(MON, "10:00", "14:00"), (MON, "17:00", "21:00")], MON, SUN))
    assert found(a, "shift_rest") == []


def test_unknown_shift_system_turns_short_rest_into_needs_human():
    a = run(make([(MON, "13:00", "22:00"), (TUE, "08:00", "17:00")], MON, SUN, shift_system="unknown"))
    [f] = found(a, "shift_rest")
    assert f.verdict is Verdict.NEEDS_HUMAN and [g.value for g in f.uncertain_gates] == ["shift_system"]


def test_fixed_schedule_skips_the_shift_change_rule():
    a = run(make([(MON, "13:00", "22:00"), (TUE, "08:00", "17:00")], MON, SUN, shift_system="fixed"))
    assert found(a, "shift_rest") == []


# 勞動基準法第36條第1項、施行細則第22-3條
def test_seven_consecutive_work_days_violate_the_regular_leave():
    a = run(make([(d, "09:00", "13:00") for d in (MON, TUE, WED, THU, FRI, SAT, SUN)], MON, SUN))
    [f] = found(a, "regular_leave", Verdict.VIOLATION)
    assert f.verdict is Verdict.VIOLATION and f.params["days"] == 7


def test_six_consecutive_work_days_are_allowed():
    a = run(make([(d, "09:00", "13:00") for d in (MON, TUE, WED, THU, FRI, SAT)], MON, SUN))
    assert found(a, "regular_leave") == []


def test_consecutive_days_span_two_calendar_weeks():
    days = [f"2026-10-{d:02d}" for d in range(8, 15)]
    a = run(make([(d, "09:00", "13:00") for d in days], "2026-10-05", "2026-10-18"))
    [f] = found(a, "regular_leave")
    assert f.params["first"] == "2026-10-08" and f.params["last"] == "2026-10-14"


# 勞動基準法第24條第2項、第36條第1項
def test_sixth_work_day_in_a_week_is_paid_as_rest_day_using_the_shortest_day():
    *weekdays, sat, sun = NEXT_WEEK
    shifts = [(d, "09:00", "18:00", 60) for d in weekdays] + [(sat, "10:00", "15:00")]
    a = run(make(shifts, NEXT_WEEK[0], sun))
    [f] = found(a, "rest_day_pay", Verdict.VIOLATION)
    assert f.dates[0].isoformat() == sat
    # 當天應給 2 小時 × 4/3 ＋ 3 小時 × 5/3，雇主已照時薪付了 5 小時
    assert f.amount == 200 * (2 * Fraction(4, 3) + 3 * Fraction(5, 3)) - 5 * 200


# 施行細則第23-1條：國定假日遇到休息日或例假，另外補假；勞動部常見問答 7239：補假那天才是國定假日。
# 115 年 10 月 10 日是星期六。週一到週五上班、這天也上班的人，這天可能本來就是他的休息日。
OCTOBER_10_WEEK = [(d, "09:00", "18:00", 60) for d in (MON, TUE, WED, THU, FRI, SAT)]


def test_a_holiday_worked_in_a_week_without_two_days_off_may_have_been_the_rest_day():
    a = run(make(OCTOBER_10_WEEK, "2026-10-01", "2026-10-31", pay_basis="monthly", agreed_wage=36000))
    # 是休息日：150 × (2 × 4/3 ＋ 6 × 5/3) ＝ 1,900，另外補假。本來就是上班日：再多一日工資 1,200。
    assert a.claim.shortfall == 1900
    [holiday] = found(a, "holiday_pay")
    assert (holiday.verdict, holiday.dates[0].isoformat(), holiday.amount) == (Verdict.NEEDS_HUMAN, SAT, 1200)
    assert a.claim.possible_extra == 1200


def test_an_employer_who_paid_the_rest_day_and_moved_the_holiday_is_not_accused():
    a = run(make(OCTOBER_10_WEEK, "2026-10-01", "2026-10-31", pay_basis="monthly", agreed_wage=36000,
                 payslip=36000 + 1900))
    assert a.claim.shortfall == 0
    assert found(a, "holiday_pay", Verdict.VIOLATION) == []


def test_a_short_holiday_shift_can_be_the_shortest_day_of_the_week():
    shifts = [(d, "09:00", "18:00", 60) for d in (MON, TUE, WED, THU, FRI)] + [(SAT, "10:00", "15:00")]
    a = run(make(shifts, MON, SUN))
    [rest] = found(a, "rest_day_pay", Verdict.VIOLATION)
    assert rest.dates[0].isoformat() == SAT
    assert rest.amount == 200 * (2 * Fraction(4, 3) + 3 * Fraction(5, 3)) - 5 * 200
    [holiday] = found(a, "holiday_pay")
    assert (holiday.verdict, holiday.amount) == (Verdict.NEEDS_HUMAN, 5 * 200)


def test_a_holiday_worked_in_a_week_with_two_days_off_is_paid_double():
    a = run(make([(d, "09:00", "18:00", 60) for d in (MON, TUE, WED, SAT)], MON, SUN))
    [holiday] = found(a, "holiday_pay")
    assert (holiday.verdict, holiday.amount) == (Verdict.VIOLATION, 8 * 200)


def test_two_days_off_in_the_week_means_no_rest_day_work():
    shifts = [(d, "09:00", "18:00", 60) for d in (MON, TUE, WED, THU, FRI)]
    assert found(run(make(shifts, MON, SUN)), "rest_day_pay") == []


def test_partial_week_at_the_edge_of_the_record_is_not_guessed():
    shifts = [(d, "09:00", "18:00", 60) for d in (WED, THU, FRI, SAT, SUN)]
    assert found(run(make(shifts, WED, SUN)), "rest_day_pay") == []


# 勞動基準法第37條第1項、第39條、紀念日及節日實施條例第4條
def test_national_holiday_worked_is_paid_double():
    a = run(make([("2026-09-28", "10:00", "16:00")], "2026-09-28", "2026-10-04"))
    [f] = found(a, "holiday_pay", Verdict.VIOLATION)
    assert f.params["holiday"] == "孔子誕辰紀念日／教師節"
    assert f.amount == 6 * 200


# 最低工資法第14條：自次年一月一日實施。12月31日晚班過了午夜的時數，要用新的每小時最低工資。
def test_new_minimum_wage_applies_from_midnight_inside_an_overnight_shift():
    a = run(make([("2026-12-31", "22:00", "06:00")], "2026-12-28", "2027-01-03", wage=196))
    [f] = found(a, "minimum_wage", Verdict.VIOLATION)
    assert [d.isoformat() for d in f.dates] == ["2027-01-01"]
    assert f.amount == 6 * (205 - 196)


def test_a_break_in_the_new_year_shift_is_taken_off_the_hours_after_midnight():
    # 紀錄沒寫休息落在哪個時段，全部算在午夜以後，金額最低
    a = run(make([("2026-12-31", "22:00", "06:00", 60)], "2026-12-28", "2027-01-03", wage=190))
    old, new = found(a, "minimum_wage", Verdict.VIOLATION)
    assert (old.amount, new.amount) == (2 * (196 - 190), 5 * (205 - 190))


# 勞動部107年11月8日勞動條3字第1070131460號公告；中選會115年8月20日中選務字第1153150253號公告
def test_voting_day_worked_needs_a_human_with_double_pay_as_possible():
    a = run(make([("2026-11-28", "10:00", "16:00")], "2026-11-23", "2026-11-29"))
    assert [(f.verdict, f.variant, f.amount) for f in found(a, "holiday_pay")] == [
        (Verdict.NEEDS_HUMAN, "voting_day", 6 * 200)]
    assert a.claim.shortfall == 0


def test_ordinary_day_is_not_a_holiday():
    a = run(make([(NEXT_WEEK[0], "10:00", "16:00")], NEXT_WEEK[0], NEXT_WEEK[-1]))
    assert found(a, "holiday_pay") == []


def test_shift_crossing_midnight_into_a_holiday_needs_a_human():
    a = run(make([(FRI, "22:00", "06:00")], MON, SUN))
    [f] = found(a, "holiday_pay")
    assert f.verdict is Verdict.NEEDS_HUMAN and f.variant == "crosses_midnight"


# 勞動部107年11月8日勞動條3字第1070131460號公告：具有投票權且該日原屬工作日的勞工才放假
@pytest.mark.parametrize("start", ["2026-11-27", "2026-11-28"])
def test_a_night_shift_touching_polling_day_says_that_only_voters_get_the_day_off(start):
    [f] = found(run(make([(start, "22:00", "06:00")], "2026-11-23", "2026-11-29")), "holiday_pay")
    assert f.verdict is Verdict.NEEDS_HUMAN
    voters = {"zh-TW": "有投票權", "vi": "quyền bỏ phiếu", "id": "hak pilih", "th": "สิทธิเลือกตั้ง"}
    assert all(word in t(lang, f"rule.holiday_pay.{f.variant}", **f.params) for lang, word in voters.items())


# 紀念日及節日實施條例第10條「自公布日施行」，114年5月28日公布；中央法規標準法第13條：起算至第三日
def test_holiday_act_is_in_effect_from_the_third_day_after_promulgation():
    def variants(day):
        return [f.variant for f in found(run(make([(day, "10:00", "16:00")], day, day)), "holiday_pay")]
    assert "outside_effective" in variants("2025-05-29")
    assert "outside_effective" not in variants("2025-05-30")


def test_dates_beyond_the_holiday_table_need_a_human():
    a = run(make([("2027-02-01", "10:00", "16:00")], "2027-02-01", "2027-02-07"))
    [f] = found(a, "holiday_pay")
    assert f.variant == "out_of_range"


def test_monthly_paid_holiday_work_earns_one_more_days_wage_even_under_eight_hours():
    data = make([("2026-10-10", "10:00", "13:00")], "2026-10-01", "2026-10-31",
                pay_basis="monthly", agreed_wage=36000)
    [f] = found(run(data), "holiday_pay", Verdict.VIOLATION)
    assert f.amount == 36000 / 30


def test_holiday_hours_past_eight_add_overtime_on_top_of_double_pay():
    a = run(make([("2026-09-28", "08:00", "19:00", 60)], "2026-09-28", "2026-10-04"))
    [holiday] = found(a, "holiday_pay", Verdict.VIOLATION)
    [overtime] = found(a, "overtime_pay", Verdict.VIOLATION)
    assert holiday.amount == 8 * 200
    assert overtime.amount == 2 * 200 * Fraction(1, 3)


# 臺中市政府勞工局《勞動基準法修正案常見問答集》114年11月13日版，時薪 198 元、第 6 天是休息日的例題，
# 以及勞動部加班費試算「時薪制」（https://calcr2.mol.gov.tw/Daily）：休息日當天的工資就是 4/3、5/3、8/3 倍，
# 不是照付時薪以外再加這麼多。雇主已照時薪付的那 1 倍要扣掉。
@pytest.mark.parametrize("end, hours, days_pay", [("10:00", 1, 264), ("15:00", 6, 1848), ("19:00", 10, 3564)])
def test_hourly_rest_day_owes_the_official_days_pay_less_the_hourly_wage_already_paid(end, hours, days_pay):
    *weekdays, sat, sun = (f"2026-11-{d:02d}" for d in range(9, 16))
    shifts = [(d, "08:00", "20:00", 60) for d in weekdays] + [(sat, "09:00", end)]
    a = run(make(shifts, weekdays[0], sun, wage=198))
    [rest] = found(a, "rest_day_pay", Verdict.VIOLATION)
    assert rest.dates[0].isoformat() == sat
    assert rest.amount == days_pay - hours * 198
    assert a.claim.possible_extra == 0


# 同一份問答集：早餐店時薪 198 元、每週 6 天、每天 3 小時，第 6 天「當日應給付之工資為 858 元」
def test_hourly_worker_paid_the_right_rest_day_wage_is_owed_nothing():
    days = [f"2026-11-{d:02d}" for d in range(9, 15)]
    data = make([(d, "06:00", "09:00") for d in days], days[0], "2026-11-15", wage=198, payslip=5 * 3 * 198 + 858)
    a = run(data)
    assert a.claim.shortfall == 0
    assert found(a, "rest_day_pay", Verdict.VIOLATION) == []


def test_monthly_rest_day_hours_past_eight_add_the_hours_own_wage():
    shifts = [(d, "07:00", "20:00", 60) for d in NEXT_WEEK[:6]]
    a = run(make(shifts, "2026-10-01", "2026-10-31", pay_basis="monthly", agreed_wage=36000))
    [rest] = found(a, "rest_day_pay", Verdict.VIOLATION)
    assert rest.amount == 150 * Fraction(4, 3) * 2 + 150 * Fraction(5, 3) * 6 + 150 * Fraction(8, 3) * 4
    assert a.claim.possible_extra == 0


def test_worked_regular_leave_pay_needs_a_human():
    shifts = [(d, "09:00", "13:00") for d in NEXT_WEEK]
    a = run(make(shifts, NEXT_WEEK[0], NEXT_WEEK[-1]))
    [pay] = found(a, "regular_leave", Verdict.NEEDS_HUMAN)
    assert pay.variant == "worked_pay" and pay.amount == 4 * 200
    assert a.claim.possible_extra == 4 * 200


# 勞動2字第1010090930號函：例假「工作時間超過 8 小時部分…仍應依同法第 24 條第 1 款及第 2 款規定計給延時工資」。
# 那天不是例假的話，超過 8 小時也是加班，所以兩種情形都欠這筆錢。
@pytest.mark.parametrize("pay, per_day", [
    ({"wage": 200}, 2 * 200 * Fraction(1, 3)),
    ({"pay_basis": "monthly", "agreed_wage": 36000}, 2 * 150 * Fraction(4, 3)),
])
def test_hours_past_eight_on_a_worked_regular_leave_day_are_still_overtime(pay, per_day):
    shifts = [(d, "08:00", "19:00", 60) for d in NEXT_WEEK]
    a = run(make(shifts, "2026-10-01", "2026-10-31", **pay))
    overtime = found(a, "overtime_pay", Verdict.VIOLATION)
    [leave] = found(a, "regular_leave", Verdict.NEEDS_HUMAN)
    assert leave.dates[0] in [f.dates[0] for f in overtime]
    assert sum(f.amount for f in overtime) == 6 * per_day


# 勞動基準法第35條：繼續工作四小時，至少應有三十分鐘之休息
def test_more_than_four_hours_without_a_break_is_a_violation():
    a = run(make([(MON, "17:00", "22:00"), (WED, "17:00", "23:00")], MON, SUN, shift_system="flexible"))
    [f] = found(a, "rest_break")
    assert (f.verdict, f.variant, f.params["count"], f.params["longest"]) == (Verdict.VIOLATION, "no_break", 2, "6")
    assert a.claim.shortfall == 0


def test_exactly_four_hours_needs_no_break():
    assert found(run(make([(MON, "09:00", "13:00")], MON, SUN, shift_system="fixed")), "rest_break") == []


def test_a_half_hour_break_in_an_eight_hour_day_is_not_second_guessed():
    a = run(make([(MON, "09:00", "17:30", 30)], MON, SUN, shift_system="fixed"))
    assert found(a, "rest_break") == []


def test_one_half_hour_break_in_nine_hours_of_work_needs_a_human():
    a = run(make([(MON, "08:00", "17:30", 30)], MON, SUN, shift_system="fixed"))
    [f] = found(a, "rest_break")
    assert (f.verdict, f.variant) == (Verdict.NEEDS_HUMAN, "short_break")


def test_rotating_shifts_may_arrange_the_break_inside_working_time():
    a = run(make([(MON, "17:00", "22:00")], MON, SUN, shift_system="rotating"))
    [f] = found(a, "rest_break")
    assert f.verdict is Verdict.NEEDS_HUMAN and [g.value for g in f.uncertain_gates] == ["break_exception"]


def test_responsibility_system_does_not_lift_the_break_rule():
    # 第84-1條只排除第30、32、36、37、49條
    a = run(make([(MON, "17:00", "22:00")], MON, SUN, shift_system="fixed", responsibility_system="unknown"))
    [f] = found(a, "rest_break")
    assert f.verdict is Verdict.VIOLATION


# 勞動基準法第34條第2項：彈性排班是否為輪班制有爭議
def test_flexible_roster_short_rest_between_shifts_needs_a_human():
    from labor_radar import report
    a = run(make([(MON, "17:00", "23:00"), (TUE, "08:00", "13:00")], MON, SUN, shift_system="flexible"))
    [f] = found(a, "shift_rest")
    assert (f.verdict, f.variant) == (Verdict.NEEDS_HUMAN, "under_11_if_rotating")
    assert [g.value for g in f.uncertain_gates] == ["shift_system"]
    [item] = [i for i in report.render(a)["needs_human"] if i["rule_id"] == "shift_rest"]
    assert "彈性排班" in item["why_human"][0]


# 勞動基準法第32條第2項但書、施行細則第22條第1項（每三個月138小時）
def _quarter(overtime_by_month, consent):
    """Mon/Wed/Fri days of Jul–Sep 2026, 12 h days (4 h overtime) until each month's total is met."""
    shifts = []
    for month, overtime in zip((7, 8, 9), overtime_by_month, strict=True):
        days = [date(2026, month, d) for d in range(1, 29) if date(2026, month, d).weekday() in (0, 2, 4)]
        for day in days:
            extra = min(Fraction(4), overtime)
            if extra <= 0:
                break
            end = f"{9 + 8 + int(extra):02d}:{int(extra % 1 * 60):02d}"
            shifts.append((day.isoformat(), "08:00", end, 60))
            overtime -= extra
    return run(make(shifts, "2026-07-01", "2026-09-30", overtime_consent=consent))


def test_over_138_in_three_months_with_consent_needs_a_human():
    a = _quarter((48, 48, 44), "yes")
    [f] = found(a, "quarterly_overtime_cap")
    assert (f.verdict, f.variant, f.params["overtime"]) == (Verdict.NEEDS_HUMAN, "over_138", "140")
    assert [m.variant for m in found(a, "monthly_overtime_cap")] == ["over_46_with_consent"] * 2


def test_exactly_138_in_three_months_is_within_the_cap():
    assert found(_quarter((48, 48, 42), "yes"), "quarterly_overtime_cap") == []


def test_over_138_with_unknown_consent_needs_a_human():
    [f] = found(_quarter((48, 48, 44), "unknown"), "quarterly_overtime_cap")
    assert f.variant == "over_138_consent_unknown"


def test_without_consent_the_46_hour_monthly_cap_already_binds():
    a = _quarter((48, 48, 44), "no")
    assert found(a, "quarterly_overtime_cap") == []
    assert [m.verdict for m in found(a, "monthly_overtime_cap")] == [Verdict.VIOLATION] * 2


# 勞動基準法第39條；勞動部「時薪制勞工的權益」問2；勞委會96年11月1日新聞稿
def test_hourly_worker_off_on_a_national_holiday_is_told_it_may_be_owed():
    a = run(make([(MON, "10:00", "14:00")], MON, SUN))
    [f] = found(a, "holiday_pay")
    assert (f.verdict, f.variant, f.params["holidays"]) == (Verdict.NEEDS_HUMAN, "off_day", "國慶日")
    assert f.amount == 0 and a.claim.shortfall == 0


def test_monthly_wage_already_pays_the_holiday_off():
    data = make([("2026-10-05", "09:00", "13:00")], "2026-10-01", "2026-10-31",
                pay_basis="monthly", agreed_wage=36000)
    assert [f for f in found(run(data), "holiday_pay") if f.variant.startswith("off")] == []


def test_voting_day_off_asks_about_the_vote_and_the_schedule():
    a = run(make([("2026-11-23", "10:00", "14:00")], "2026-11-23", "2026-11-29"))
    assert [(f.verdict, f.variant) for f in found(a, "holiday_pay")] == [(Verdict.NEEDS_HUMAN, "off_voting_day")]


# 施行細則第22-3條：7日週期依曆計算，起訖由勞雇約定
def test_unknown_cycle_start_that_finds_no_rest_day_work_somewhere_says_so():
    shifts = [(f"2026-10-{d:02d}", "09:00", "13:00") for d in range(12, 18)]
    known = run(make(shifts, "2026-10-12", "2026-10-24", week_starts_on="monday"))
    unknown = run(make(shifts, "2026-10-12", "2026-10-24", week_starts_on="unknown"))
    assert len(found(known, "rest_day_pay", Verdict.VIOLATION)) == 1
    assert found(unknown, "rest_day_pay", Verdict.VIOLATION) == []
    assert [f.variant for f in found(unknown, "rest_day_pay", Verdict.NOTE)] == ["week_start_varies_owed"]


@pytest.mark.parametrize("lang", ["zh-TW", "vi", "id", "th"])
@pytest.mark.parametrize("payslip, owed, most", [(None, "0", "392"), (4704, "0", "392"), (4604, "100", "492"),
                                                 (6000, "0", None)])
def test_unknown_cycle_start_says_how_much_another_start_would_find(lang, payslip, owed, most):
    from labor_radar import fmt, report
    from labor_radar.model import WEEKDAYS

    def record(week_starts_on):
        shifts = [(f"2026-10-{d}", "09:00", "13:00") for d in range(12, 18)]
        return run(make(shifts, "2026-10-12", "2026-10-24", wage=196, payslip=payslip, week_starts_on=week_starts_on))

    assert fmt.money(max(record(day).claim.shortfall for day in WEEKDAYS)) == (most or "0")
    view = report.render(record("unknown"), lang)
    [note] = [n["explanation"] for n in view["notes"] if n["rule_id"] == "rest_day_pay"]
    headline = view["claim"]["settled_message"]
    assert view["claim"]["shortfall"] == owed
    assert ("392" in note, "492" in note) == (most == "392", most == "492")
    assert (headline is None) == (owed != "0")
    assert ("392" in (headline or "")) == (most == "392")


def test_the_most_another_start_would_find_is_rounded_like_the_shortfall():
    def record(week_starts_on):
        shifts = [(f"2026-10-{d}", "09:00", "14:00") for d in range(12, 18)]
        return run(make(shifts, "2026-10-12", "2026-10-24", wage=196, week_starts_on=week_starts_on))

    [note] = found(record("unknown"), "rest_day_pay", Verdict.NOTE)
    # 196 × (2 × 4/3 + 3 × 5/3 − 5) = 522.67
    assert note.params["most"] == report.render(record("monday"))["claim"]["shortfall"] == "523"


NOVEMBER_WEEKDAYS = [d for d in range(1, 31) if date(2026, 11, d).weekday() < 5]


@pytest.mark.parametrize("hours, days, wage, agreed_hours, owed, most", [
    # One 休息日 of 8 hours, or two when the cycle starts on Sunday: 36000 ÷ 240 × (2 × 4/3 + 6 × 5/3) = 1900 each.
    ({}, sorted([*NOVEMBER_WEEKDAYS, 7, 8]), 36000, None, "1900", "3,800"),
    # Only a cycle from Thursday to Wednesday holds 40 hours, which makes the hourly rate 29500 ÷ 240, not ÷ 165.
    # No start finds 休息日 work; the 2 hours of overtime are 2 × 4/3 × the rate.
    ({11: "20:00"}, [5, 6, 9, 10, 11], 29500, 165, "328", "477"),
], ids=["the start used finds 休息日 work too", "no start finds any, only the hourly rate changes"])
def test_unknown_cycle_start_says_the_most_whenever_another_start_owes_more(hours, days, wage, agreed_hours, owed, most):
    from labor_radar.model import WEEKDAYS

    def claim(week_starts_on):
        shifts = [(f"2026-11-{d:02d}", "09:00", hours.get(d, "18:00"), 60) for d in days]
        employment = {"agreed_monthly_hours": agreed_hours} if agreed_hours else {}
        a = run(make(shifts, "2026-11-01", "2026-11-30", wage=wage, pay_basis="monthly",
                     week_starts_on=week_starts_on, **employment))
        return report.render(a)["claim"]["shortfall"], [f.params["most"] for f in found(a, "rest_day_pay", Verdict.NOTE)
                                                        if f.variant == "week_start_varies_owed"]

    each = [int(claim(day)[0]) for day in WEEKDAYS]
    assert (f"{min(each)}", f"{max(each):,}") == (owed, most)
    assert claim("unknown") == (owed, [most])


def test_the_most_another_start_would_find_says_it_leaves_out_what_needs_a_person():
    shifts = [(f"2026-11-{d:02d}", "09:00", "18:00", 60) for d in (*range(4, 9), *range(9, 14))]
    a = run(make(shifts, "2026-11-01", "2026-11-30", wage=25000, pay_basis="monthly", week_starts_on="unknown"))
    [most] = [f.params["most"] for f in found(a, "rest_day_pay", Verdict.NOTE) if f.variant == "week_start_varies_owed"]
    assert int(most.replace(",", "")) < a.claim.possible_shortfall == 29500 - 25000
    headline = report.render(a)["claim"]["settled_message"]
    assert "可能短少 4,500 元" in headline
    assert f"最多會算出短少 {most} 元，需要專人判斷的項目還沒算進去" in headline


def test_unknown_cycle_start_owes_the_least_of_the_seven_starts():
    from labor_radar import report
    shifts = [(f"2026-10-{d:02d}", "09:00", "13:00") for d in range(5, 19)]
    known = run(make(shifts, "2026-10-05", "2026-10-18", week_starts_on="monday"))
    unknown = run(make(shifts, "2026-10-05", "2026-10-18", week_starts_on="unknown"))
    assert len(found(known, "rest_day_pay", Verdict.VIOLATION)) == 2
    [f] = found(unknown, "rest_day_pay", Verdict.VIOLATION)
    assert f.variant == "inferred_assumed"
    assert f.amount == 200 * (2 * Fraction(4, 3) + 2 * Fraction(5, 3)) - 4 * 200
    # 星期一、二起算各有 2 個休息日出勤；星期三是第一個只有 1 個的起算日
    [item] = [i for i in report.render(unknown)["violations"] if i["rule_id"] == "rest_day_pay"]
    assert "星期三" in item["explanation"]


def test_a_form_without_the_cycle_start_is_treated_as_unknown():
    data = make([(MON, "09:00", "13:00")], MON, SUN)
    del data["employment"]["week_starts_on"]
    assert run(data).ledger.week_start_known is False


# 勞動基準法第40條與勞委會102年1月9日勞動2字第1010090930號函
def test_worked_regular_leave_explains_article_40_apart_from_the_ruling():
    from labor_radar import report
    a = run(make([(d, "09:00", "13:00") for d in NEXT_WEEK], NEXT_WEEK[0], NEXT_WEEK[-1]))
    [item] = [i for i in report.render(a)["needs_human"] if i["rule_id"] == "regular_leave"]
    assert "第 40 條" in item["explanation"] and "函釋" in item["explanation"]
    assert "勞動基準法第40條" in [c["label"] for c in item["citations"]]


# 勞動部加班費試算系統（https://calcr2.mol.gov.tw/Index）頁面例題：月薪30,000元，平日加班3小時、
# 休息日加班6小時、國定假日出勤8小時，加給工資 2,708.33 元。
# 國慶日那週休了 2 天，休息日出勤排在下一週，所以兩天不會混在一起。
def test_premiums_match_the_ministry_calculator_worked_example():
    *weekdays, sat, _ = NEXT_WEEK
    shifts = [("2026-10-05", "08:00", "20:00", 60), ("2026-10-10", "09:00", "18:00", 60),
              *((d, "09:00", "18:00", 60) for d in weekdays), (sat, "09:00", "15:00")]
    a = run(make(shifts, "2026-10-01", "2026-10-31", pay_basis="monthly", agreed_wage=30000))
    premiums = [f for rule in ("overtime_pay", "rest_day_pay", "holiday_pay") for f in found(a, rule, Verdict.VIOLATION)]
    assert [f.rule_id for f in premiums] == ["overtime_pay", "rest_day_pay", "holiday_pay"]
    total = sum((f.amount for f in premiums), Fraction(0))
    assert total == Fraction(30000, 240) * (2 * Fraction(4, 3) + Fraction(5, 3)) \
        + Fraction(30000, 240) * (2 * Fraction(4, 3) + 4 * Fraction(5, 3)) + Fraction(30000, 30)
    assert round(total, 2) == Fraction(270833, 100)
