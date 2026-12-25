"""Problems found when the whole tool was read once more before the finals (2026-12-23). Each test is one thing
a worker would have been told wrongly."""

import json
import re

import pytest
from conftest import agent_case, found, make, run

from labor_radar import paperwork, report
from labor_radar.agent.llm import ScriptedLLM, Step
from labor_radar.agent.loop import run_turn
from labor_radar.i18n import CATALOGS
from labor_radar.rules.core import Verdict

MONDAY, WEEK = "2026-10-12", ("2026-10-12", "2026-10-18")


# ---------- what the model may see before the worker confirms ----------

def test_before_the_worker_confirms_the_model_is_never_told_what_the_engine_found(sample):
    """The deck, the README and the video all say so. The question cards do show the worker the amount."""
    case = agent_case(sample, shift_system="unknown", relationship="unknown")
    llm = ScriptedLLM([Step.calling(("next_questions", {})), Step.saying("請點選下面的答案。")])
    result = run_turn(case, "請幫我看", llm, "zh-TW")
    shown = [q["what_changes"] for q in result.questions["questions"]]
    assert any(re.search(r"\d", text) for text in shown), "the card for the worker still names the amount"
    sent = json.dumps([[r.system, r.contents] for r in llm.requests], ensure_ascii=False, default=str)
    assert "what_changes" not in sent
    assert not [text for text in shown if text in sent]
    assert "1,856" not in sent and "1856" not in sent


# ---------- the amount ----------

def test_wages_rounded_down_to_the_dollar_are_paid_in_full():
    # 9.33 hours × 196 = 1,829.33
    record = make([(MONDAY, "08:00", "12:40"), ("2026-10-13", "08:00", "12:40")], *WEEK, wage=196, payslip=1829)
    assessment = run(record)
    assert assessment.claim.required > 1829
    assert assessment.claim.shortfall == 0
    assert "請求金額：0 元" not in paperwork.mediation_draft(assessment)


def test_a_whole_dollar_short_is_still_short():
    record = make([(MONDAY, "08:00", "12:00")], *WEEK, wage=200, payslip=799)
    assert run(record).claim.shortfall == 1


def test_without_a_payslip_the_result_does_not_say_the_worker_was_paid_enough():
    view = report.render(run(make([(MONDAY, "08:00", "12:00")], *WEEK)))
    assert view["claim"]["settled"]
    assert "你提供的薪資" not in view["claim"]["settled_message"]
    assert "約定" in view["claim"]["settled_message"] and "實際" in view["claim"]["settled_message"]


def test_amounts_waiting_for_a_person_are_named_where_the_result_says_nothing_is_owed():
    record = make([(MONDAY, "08:00", "20:00", 60)], *WEEK, wage=100, relationship="contractor")
    view = report.render(run(record))
    assert view["claim"]["settled"] and view["claim"]["possible_extra"]
    assert view["claim"]["possible_extra"] in view["claim"]["settled_message"]


@pytest.mark.parametrize("lang", sorted(CATALOGS))
@pytest.mark.parametrize("payslip", (800, None))
def test_dates_the_tool_has_no_data_for_are_never_called_paid_enough(lang, payslip):
    record = make([("2028-10-16", "08:00", "12:00")], "2028-10-16", "2028-10-22", payslip=payslip)
    message = report.render(run(record), lang)["claim"]["settled_message"]
    assert message not in (CATALOGS[lang]["claim.settled"], CATALOGS[lang]["claim.settled_assumed"])


def test_a_real_payslip_that_covers_everything_keeps_the_plain_answer():
    view = report.render(run(make([(MONDAY, "08:00", "12:00")], *WEEK, payslip=800)))
    assert view["claim"]["settled_message"] == CATALOGS["zh-TW"]["claim.settled"]


def test_pay_below_the_agreed_wage_is_named_in_the_report_and_in_the_draft():
    assessment = run(make([(MONDAY, "08:00", "12:00")], *WEEK, wage=196, payslip=100))
    view = report.render(assessment)
    assert view["claim"]["shortfall"] == "684" and not view["violations"]
    assert "第 22 條" in view["claim"]["agreed_unpaid"] and "784" in view["claim"]["agreed_unpaid"]
    draft = view["mediation_draft"]
    story = draft[draft.index("四、勞資爭議發生經過"):draft.index("五、請求調解事項")]
    assert "第 22 條第 2 項" in story and "784" in story and "＿" not in story


@pytest.mark.parametrize(("lang", "dormitory", "meals", "before_deductions"), [
    ("zh-TW", "宿舍費", "伙食費", "扣之前"),
    ("vi", "ký túc xá", "tiền ăn", "trước khi trừ"),
    ("id", "asrama", "makan", "sebelum dipotong"),
    ("th", "ค่าหอพัก", "ค่าอาหาร", "ก่อนหัก"),
], ids=["zh-TW", "vi", "id", "th"])
def test_take_home_pay_typed_as_gross_pay_is_pointed_out(lang, dormitory, meals, before_deductions):
    # 薪資單應發 800 元，扣完勞健保和宿舍費匯進戶頭 650 元
    note = report.render(run(make([(MONDAY, "08:00", "12:00")], *WEEK, payslip=650)), lang)["claim"]["agreed_unpaid"]
    assert dormitory in note and before_deductions in note
    label, hint = CATALOGS[lang]["ui.paid_total"], CATALOGS[lang]["ui.paid_hint"]
    assert dormitory in label and meals in label and dormitory in hint and meals in hint


def test_a_blank_gross_pay_counts_as_the_agreed_wage_as_the_field_says():
    blank, full, take_home = (
        report.render(run(make([(MONDAY, "08:00", "18:00")], *WEEK, payslip=pay)))["claim"]
        for pay in (None, 2000, 1650))
    assert blank["paid"] == full["paid"] and blank["shortfall"] == full["shortfall"]
    assert int(take_home["shortfall"]) == int(blank["shortfall"]) + 350


def test_pay_that_reaches_the_agreed_wage_says_nothing_about_it(sample):
    assert report.render(run(sample))["claim"]["agreed_unpaid"] is None


# ---------- the draft ----------

def test_a_holiday_wage_still_to_be_confirmed_is_not_given_up_in_the_draft():
    # 國慶日 2026-10-10 is a Saturday; nobody worked that day.
    text = "\n".join(paperwork.disputes(run(make([("2026-10-09", "08:00", "12:00")], "2026-10-05", "2026-10-11"))))
    holiday = text[text.index("國定假日工資"):]
    assert "不影響請求金額" not in holiday and "可能影響請求金額" in holiday


def test_the_draft_names_the_current_form_and_no_address_that_expires(sample):
    draft = paperwork.mediation_draft(run(sample))
    assert "115.10.29" in draft and "1150513" not in draft
    assert paperwork.FORM_PAGE in draft and ".pdf" not in draft.splitlines()[1]


# ---------- shifts written in two rows ----------

def test_one_night_shift_written_in_two_rows_is_not_a_zero_hour_rest():
    record = make([(MONDAY, "18:00", "00:00", 30), ("2026-10-13", "00:00", "03:00")], *WEEK)
    assert not found(run(record), "shift_rest")


def test_the_rest_after_a_shift_in_two_rows_is_counted_from_its_real_end():
    record = make([(MONDAY, "18:00", "00:00", 30), ("2026-10-13", "00:00", "03:00"), ("2026-10-13", "10:00", "14:00")], *WEEK)
    [finding] = found(run(record), "shift_rest", Verdict.VIOLATION)
    assert finding.params["rest"] == "7"


def test_the_same_two_parts_every_day_are_one_unchanged_shift():
    # §34 II is about a change of shift. 06:00-10:00 and 17:00-21:00 on both days is no change.
    split = [(d, a, b) for d in (MONDAY, "2026-10-13") for a, b in (("06:00", "10:00"), ("17:00", "21:00"))]
    assert not found(run(make(split, *WEEK, shift_system="rotating")), "shift_rest")
    moved = [*split[:2], ("2026-10-13", "05:00", "09:00")]
    [finding] = found(run(make(moved, *WEEK, shift_system="rotating")), "shift_rest", Verdict.VIOLATION)
    assert finding.params["rest"].startswith("8")


def test_two_rows_back_to_back_without_a_break_are_one_long_stretch():
    record = make([(MONDAY, "09:00", "13:00"), (MONDAY, "13:00", "17:00")], *WEEK, shift_system="fixed")
    [finding] = found(run(record), "rest_break", Verdict.VIOLATION)
    assert finding.params["longest"] == "8"


def test_a_gap_between_two_rows_is_a_break():
    assert not found(run(make([(MONDAY, "09:00", "13:00"), (MONDAY, "14:00", "18:00")], *WEEK)), "rest_break")


def test_two_long_shifts_on_one_day_are_one_day():
    record = make([(MONDAY, "06:00", "11:00"), (MONDAY, "12:00", "17:00")], *WEEK, shift_system="fixed")
    [finding] = found(run(record), "rest_break", Verdict.VIOLATION)
    assert finding.params["count"] == 1 and finding.params["dates"] == MONDAY


# ---------- the wording ----------

def test_every_language_explains_the_monthly_rate_and_the_time_off_option():
    for code, texts in CATALOGS.items():
        assert "÷ 30 ÷ 8" in texts["claim.rate_note"], code
        assert "32-1" in texts["claim.comp_leave"], code


def test_time_off_instead_of_pay_is_mentioned_only_when_overtime_is_part_of_the_amount():
    overtime = report.render(run(make([(MONDAY, "08:00", "20:00", 60)], *WEEK)))
    assert "補休" in overtime["claim"]["comp_leave"]
    assert report.render(run(make([(MONDAY, "08:00", "12:00")], *WEEK, wage=150)))["claim"]["comp_leave"] is None


def test_the_overtime_limits_name_the_disaster_exception_and_flexible_hours_are_not_called_overtime():
    texts = CATALOGS["zh-TW"]
    for key in ("rule.daily_hours_cap.over_12", "rule.monthly_overtime_cap.over_54"):
        assert "第 32 條第 4 項" in texts[key]
    assert "變形工時" in texts["rule.regular_hours.over_8"]


def test_the_responsibility_system_is_said_to_affect_public_holidays_not_annual_leave():
    # §84-1 sets aside §37 (國定假日), not §38 (特休).
    assert "lễ quốc gia" in CATALOGS["vi"]["gate.responsibility_system"]
    assert "hari libur nasional" in CATALOGS["id"]["gate.responsibility_system"]
    assert "นักขัตฤกษ์" in CATALOGS["th"]["gate.responsibility_system"]


def test_a_line_that_could_not_be_read_comes_with_what_the_page_needs_to_say_it_in_any_language():
    from datetime import date

    from labor_radar.draft import parse_draft

    draft = parse_draft(json.dumps({
        "document_type": "schedule", "unreadable": ["右下角被手指擋住"],
        "shifts": [{"date": "10-07", "start": "?", "end": "22:00"}, {"date": "10-08", "start": "09:00", "end": "18:00"}],
        "pay_period_start": "十月",
    }), date(2026, 10, 20))
    assert draft.missed == [{"key": "ui.missed.shift", "date": "10-07", "start": "?", "end": "22:00"},
                            {"key": "ui.missed.period", "text": "十月"}]
    assert len(draft.unreadable) == 3 and draft.unreadable[0] == "右下角被手指擋住"
    for code, texts in CATALOGS.items():
        assert {"date", "start", "end"} <= set(re.findall(r"{(\w+)}", texts["ui.missed.shift"])), code
        assert "{text}" in texts["ui.missed.period"], code

# ---------- found by the independent review of this branch ----------

def _days(first, last, start="09:00", end="18:00", rest=60):
    from datetime import date, timedelta
    day, stop = date.fromisoformat(first), date.fromisoformat(last)
    while day <= stop:
        yield str(day), start, end, rest
        day += timedelta(days=1)


def test_only_as_many_holidays_as_days_off_were_missing_can_have_been_a_day_off():
    # One day off in the week, so one worked day was the rest day. The other holidays are owed double for certain.
    a = run(make([*_days("2026-02-15", "2026-02-20")], "2026-02-15", "2026-02-21", week_starts_on="sunday"))
    certain, open_ = found(a, "holiday_pay", Verdict.VIOLATION), found(a, "holiday_pay", Verdict.NEEDS_HUMAN)
    assert (len(certain), len(open_)) == (4, 1)
    assert open_[0].variant == "worked_short_week"
    # rest day: 200 × (2 × 1/3 + 6 × 2/3) = 933.33; holidays: 4 × 8 × 200
    assert round(float(a.claim.shortfall), 2) == round(4 * 1600 + 200 * (2 / 3 + 4), 2)


def test_a_week_start_that_was_assumed_is_said_with_the_holiday_it_leaves_open():
    shifts = [*_days("2026-09-23", "2026-09-28"), *_days("2026-10-01", "2026-10-04")]
    a = run(make(shifts, "2026-09-21", "2026-10-04", week_starts_on="unknown"))
    open_ = [f for f in found(a, "holiday_pay", Verdict.NEEDS_HUMAN) if f.amount]
    assert open_ and all(f.variant == "worked_short_week_assumed" for f in open_)
    for lang in CATALOGS:
        texts = [v["explanation"] for v in report.render(a, lang)["needs_human"] if v["rule_id"] == "holiday_pay"]
        assert all("{" not in text for text in texts), lang
        assert "7" in CATALOGS[lang]["rule.holiday_pay.worked_short_week_assumed"], lang
    assert "7 日週期起日" in paperwork.mediation_draft(a)


def test_money_paid_beyond_what_is_certain_covers_the_open_items_first():
    week = ("2026-09-21", "2026-09-27")
    shifts = [*_days("2026-09-21", "2026-09-26")]
    paid = report.render(run(make(shifts, *week, payslip=12134)))
    assert paid["claim"]["settled_message"] == CATALOGS["zh-TW"]["claim.settled"]
    assert paid["claim"]["possible_extra"] is None
    assert "另可請求" not in paid["mediation_draft"]
    partly = report.render(run(make(shifts, *week, payslip=11134)))
    # 9,600 + 933.33 is certain, so 600.67 of the 1,600 is already paid
    assert "999.33" in partly["claim"]["settled_message"] and partly["claim"]["possible_extra"] == "999.33"
    assert "最多另可請求 999.33 元" in partly["mediation_draft"]


def test_a_domestic_worker_paid_too_little_is_not_told_the_labor_standards_act_says_so():
    record = make([*_days(MONDAY, "2026-10-13", "09:00", "17:00")], *WEEK, payslip=1000, domestic_worker=True)
    for lang in CATALOGS:
        view = report.render(run(record), lang)
        assert view["claim"] == {"complete": False, "message": CATALOGS[lang]["claim.domestic_worker"]}
        assert "2,800" not in report.to_markdown(view) and "22" not in view["claim"]["message"], lang
    assert paperwork.mediation_draft(run(record)) is None


def test_a_night_shift_written_as_two_rows_is_paid_like_one():
    whole = run(make([(MONDAY, "18:00", "06:00", 60)], *WEEK))
    halves = run(make([(MONDAY, "18:00", "00:00", 60), ("2026-10-13", "00:00", "06:00", 0)], *WEEK))
    assert halves.claim.shortfall == whole.claim.shortfall > 0
    nights = [d for d, *_ in _days(MONDAY, "2026-10-16")]
    split = [row for d in nights for row in ((d, "22:00", "00:00"), (f"2026-10-{int(d[-2:]) + 1}", "00:00", "06:00"))]
    assert not found(run(make(split, *WEEK)), "rest_day_pay")


def test_the_draft_does_not_promise_more_money_for_an_item_without_an_amount():
    week = run(make([*_days(MONDAY, "2026-10-18", "09:00", "13:00", 0)], *WEEK, responsibility_system="unknown"))
    draft = paperwork.mediation_draft(week)
    assert "請求金額會增加" not in draft and "目前沒有算進請求金額" in draft


def test_a_notice_without_a_date_is_written_out_in_the_draft():
    later = run(make([("2028-02-01", "09:00", "13:00")], "2028-02-01", "2028-02-07"))
    draft = paperwork.mediation_draft(later)
    assert "事實：國定假日工資：\n" not in draft
    assert "這些日子有沒有國定假日，沒有一起檢查。" in draft
