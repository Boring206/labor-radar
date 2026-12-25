"""Problems found when six made-up workers used the whole tool before the finals (2026-12-25). Each test is one
result a worker would have read wrongly."""

import json
import re
from datetime import date

import pytest
from conftest import agent_case, make, run
from fastapi.testclient import TestClient

from labor_radar import paperwork, report
from labor_radar.agent.llm import ScriptedLLM, Step
from labor_radar.agent.loop import run_turn
from labor_radar.i18n import CATALOGS
from labor_radar.web import app

MONTH = [f"2026-10-{d:02}" for d in range(1, 32)]
CAREGIVER = make([(d, "07:00", "21:00", 60) for d in MONTH], MONTH[0], MONTH[-1],
                 pay_basis="monthly", wage=20000, payslip=20000, domestic_worker=True)


# ---------- a family caregiver is outside the Labor Standards Act: nothing was checked ----------

@pytest.mark.parametrize("lang", CATALOGS)
def test_a_family_caregiver_is_told_nothing_was_checked_instead_of_paid_enough(lang):
    view = report.render(run(CAREGIVER), lang)
    page = report.to_markdown(view)
    message = CATALOGS[lang]["claim.domestic_worker"]
    assert CATALOGS[lang]["claim.settled"] not in page and "20,000" not in page
    assert "1955" in message and message in page
    assert view["claim"] == {"complete": False, "message": message} and view["summary"] == [message]


def test_no_mediation_petition_is_written_for_a_family_caregiver():
    assessment = run(CAREGIVER)
    assert paperwork.mediation_draft(assessment) is None
    view = report.render(assessment)
    assert view["mediation_draft"] is None and "調解申請書" not in report.to_markdown(view)


def test_the_assistant_tells_a_family_caregiver_the_same():
    llm = ScriptedLLM([Step.calling(("run_check", {})), Step.calling(("draft_mediation", {})), Step.saying("請打 1955。")])
    case = agent_case(CAREGIVER).model_copy(update={"confirmed": True})
    result = run_turn(case, "幫我檢查，再幫我寫申請書", llm, "zh-TW")
    sent = json.dumps([r.contents for r in llm.requests], ensure_ascii=False)
    assert result.report_view["claim"]["message"] == CATALOGS["zh-TW"]["claim.domestic_worker"]
    assert CATALOGS["zh-TW"]["claim.domestic_worker"] in sent and "調解申請書（草稿）" not in sent


# ---------- shifts of two employers in one form make a shortfall that does not exist ----------

@pytest.mark.parametrize("lang, words", [("zh-TW", "只填這一家的班"), ("vi", "của công ty này"),
                                         ("id", "di perusahaan ini"), ("th", "ของบริษัทนี้")])
def test_the_shift_step_asks_for_one_company_at_a_time(lang, words):
    page = TestClient(app).get("/").text
    step = page[page.index('id="shifts-card"'):page.index('id="check"')]
    hints = " ".join(CATALOGS[lang][key] for key in re.findall(r'class="hint" data-i18n="([^"]+)"', step))
    assert words in hints
    # The hint sends a worker with a second job to a button. It must be on the page under that name.
    assert 'data-i18n="ui.jobs.add"' in page
    assert CATALOGS[lang]["ui.jobs.add"] in hints


# ---------- a monthly wage pays for a holiday not worked, but one that fell on a day off is owed another day off ----------

def monthly(days, start, end):
    return make([(day, "08:00", "17:00", 60) for day in days], start, end,
                pay_basis="monthly", agreed_wage=30000, shift_system="fixed")


def make_up_day_questions(data, lang="zh-TW"):
    items = [i for i in report.render(run(data), lang)["needs_human"] if i["rule_id"] == "holiday_pay"]
    assert all(i["amount"] is None for i in items)
    return [re.findall(r"\d{4}-\d\d-\d\d", i["explanation"]) for i in items]


@pytest.mark.parametrize("lang", CATALOGS)
def test_a_monthly_worker_is_asked_about_the_make_up_day_when_a_holiday_used_up_a_day_off(lang):
    data = monthly([
        "2026-10-05", "2026-10-06", "2026-10-07", "2026-10-08", "2026-10-09",                # 10/10 holiday, 10/11 off
        "2026-10-19", "2026-10-20", "2026-10-21", "2026-10-22", "2026-10-23", "2026-10-24",  # 10/25 holiday
        "2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27",                # 11/28 election day, 11/29 off
        "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24",                              # 12/25 holiday, 12/26 and 12/27 off
    ], "2026-10-05", "2026-12-27")
    assert make_up_day_questions(data, lang) == [["2026-10-10", "2026-10-25"]]


def test_days_outside_the_schedule_count_as_days_off_before_asking_about_a_make_up_day():
    data = monthly(["2026-10-07", "2026-10-08", "2026-10-09",
                    "2026-10-19", "2026-10-20", "2026-10-21", "2026-10-22", "2026-10-23", "2026-10-24"],
                   "2026-10-07", "2026-10-25")
    assert make_up_day_questions(data) == [["2026-10-25"]]


def october(days, start, end, **employment):
    return make([(f"2026-10-{d:02}", "09:00", "13:00") for d in days], f"2026-10-{start:02}", f"2026-10-{end:02}",
                **employment)


def rest_day_notes(data, lang="zh-TW"):
    notes = report.render(run(data), lang)["notes"]
    return [(n["dates"], n["explanation"]) for n in notes if n["rule_id"] == "rest_day_pay"]


# 10/1 is a Thursday: with a Monday start, 9/28 to 9/30 are outside the schedule.
@pytest.mark.parametrize("lang, words", [
    ("zh-TW", "班表只看得到 4 天，所以沒有算這一週的休息日加班費"), ("vi", "lịch làm việc chỉ cho thấy 4 ngày"),
    ("id", "jadwal hanya menunjukkan 4 hari"), ("th", "ตารางงานเห็นเพียง 4 วัน"),
])
def test_a_week_the_schedule_cuts_short_says_its_rest_day_pay_was_not_counted(lang, words):
    rests_on_sundays_only = october([1, 2, 3, *range(5, 11)], 1, 11)
    notes = rest_day_notes(rests_on_sundays_only, lang)
    assert [dates for dates, _ in notes] == [["2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04"]]
    assert words in notes[0][1]
    view = report.render(run(rests_on_sundays_only), lang)
    assert not any(day in f["dates"] for f in view["violations"] + view["needs_human"] for day in notes[0][0])

    both_days_off_seen = october([1, 2, *range(5, 11)], 1, 11)
    assert rest_day_notes(both_days_off_seen, lang) == []
    only_a_day_off_seen = october(range(5, 11), 4, 11)
    assert rest_day_notes(only_a_day_off_seen, lang) == []
    assert rest_day_notes(october(range(5, 11), 5, 11), lang) == []
    six_days_seen_and_one_already_paid_as_rest_day = october([26, 27, 28, 29, 30, 31], 26, 31)
    assert rest_day_notes(six_days_seen_and_one_already_paid_as_rest_day, lang) == []


# Each of these months ends partway through a week.
@pytest.mark.parametrize("month, last", [(9, 30), (10, 31), (11, 30), (12, 31)])
def test_a_monday_to_friday_worker_is_not_told_the_last_week_was_cut_short(month, last):
    days = [date(2026, month, d) for d in range(1, last + 1)]
    data = make([(d.isoformat(), "09:00", "18:00", 60) for d in days if d.weekday() < 5],
                days[0].isoformat(), days[-1].isoformat())
    assert rest_day_notes(data) == []


# 12 hours on one day at 200 an hour: 2 × 200 × 1/3 + 2 × 200 × 2/3 = 400 of overtime pay.
@pytest.mark.parametrize("lang, sentence", [
    ("zh-TW", "有 2 班沒有寫休息時間，先當成沒有休息來算"), ("vi", "Có 2 ca không ghi giờ nghỉ"),
    ("id", "Ada 2 shift yang waktu istirahatnya tidak ditulis"), ("th", "มี 2 กะที่ไม่ได้เขียนเวลาพัก"),
])
def test_the_amount_says_when_it_counts_shifts_as_worked_without_a_break(lang, sentence):
    def result(*shifts):
        return report.render(run(make(shifts, "2026-10-05", "2026-10-11")), lang)

    early, late = ("2026-10-05", "00:00", "06:00"), ("2026-10-05", "12:00", "18:00")
    view = result(early, late)
    lines = report.to_markdown(view).splitlines()
    assert sentence in lines[next(i for i, line in enumerate(lines) if "400" in line) + 1]
    assert sentence in view["claim"]["break_note"]

    assert result((*early, 30), (*late, 30))["claim"]["break_note"] is None
    nothing_owed = result(("2026-10-05", "09:00", "17:00"))
    assert nothing_owed["claim"]["break_note"] is None


def sums(data, rule_id, lang):
    view = report.render(run(data), lang)
    items = view["violations"] + view["needs_human"]
    return [calc["text"] for item in items if item["rule_id"] == rule_id for calc in item["calcs"]]


@pytest.mark.parametrize("lang, leave, holiday", [
    ("zh-TW", "例假加", "國定假日加"),
    ("vi", "ngày nghỉ định kỳ (例假), trả", "ngày lễ quốc gia, trả"),
    ("id", "hari libur wajib (例假)", "hari libur nasional"),
    ("th", "วันหยุดประจำสัปดาห์ (例假) จ่าย", "วันหยุดนักขัตฤกษ์"),
])
def test_the_sum_for_a_worked_regular_leave_is_not_called_a_public_holiday(lang, leave, holiday):
    no_holiday_in_it = [f"2026-10-{d}" for d in range(12, 19)]
    for data in (october(range(12, 19), 12, 18), monthly(no_holiday_in_it, "2026-10-12", "2026-10-18")):
        [text] = sums(data, "regular_leave", lang)
        assert leave in text and holiday not in text

    for data in (october([10], 5, 11), monthly(["2026-10-10"], "2026-10-05", "2026-10-11")):
        [text] = sums(data, "holiday_pay", lang)
        assert holiday in text and leave not in text
