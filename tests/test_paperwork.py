"""附件 爭點整理: the requested amount is a floor, and the open facts are listed for the mediator."""

from datetime import date, timedelta
from itertools import pairwise

import pytest
from conftest import make, make_month, run

from labor_radar import paperwork, report
from labor_radar.i18n import CATALOGS
from labor_radar.rules.core import Verdict

WEEK = ("2026-10-12", "2026-10-18")
LONG_DAY = [("2026-10-12", "08:00", "20:00", 60)]


def _every_day(first, last, start="09:00", end="13:00", *rest, weekdays=range(7)):
    first, last = date.fromisoformat(first), date.fromisoformat(last)
    days = [first + timedelta(n) for n in range((last - first).days + 1)]
    return [(str(d), start, end, *rest) for d in days if d.weekday() in weekdays]


def _open_items(assessment):
    """The open facts of the 爭點整理, each as its rule, its kind and the lines printed for it."""
    lines = paperwork.disputes(assessment)
    lines = lines[lines.index("二、尚待確認、會影響判斷的事實") + 1:]
    starts = [i for i, line in enumerate(lines) if line.startswith("  ") and line[2].isdigit()]
    blocks = [lines[i:j] for i, j in pairwise([*starts, len(lines)])]
    found = assessment.findings(Verdict.NEEDS_HUMAN)
    return [(rule.id, f.variant, block) for (rule, f), block in zip(found, blocks, strict=True)]


# Records that between them give every kind of result the rules can put on the form.
QUARTER = ("2026-09-01", "2026-11-30")
QUARTER_SHIFTS = _every_day(*QUARTER, "09:00", "21:00", 60, weekdays=range(4))
RECORDS = [
    make(LONG_DAY, *WEEK, wage=180, relationship="contractor"),
    make_month(2026, 11, range(5), 28590, agreed_monthly_hours=174),
    make_month(2026, 11, range(5), 28590, agreed_monthly_hours=168),
    make_month(2026, 11, range(5), 28590),
    make_month(2026, 11, range(4), 18000, end="20:00", agreed_monthly_hours=120),
    make([("2028-01-03", "09:00", "13:00")], "2028-01-03", "2028-01-09"),
    make([], "2026-10-05", "2026-10-31", pay_basis="monthly", agreed_wage=28000),
    make([("2026-10-12", "08:00", "22:00", 60)], *WEEK),
    make_month(2026, 10, range(5), 36000, end="21:00"),
    make_month(2026, 10, range(4), 36000, end="21:00"),
    make(QUARTER_SHIFTS, *QUARTER, overtime_consent="yes"),
    make(QUARTER_SHIFTS, *QUARTER, overtime_consent="unknown"),
    *(make([("2026-10-12", "14:00", "23:00", 60), ("2026-10-13", start, "16:00", 60)], *WEEK, shift_system=system)
      for start in ("05:00", "08:00") for system in ("rotating", "unknown")),
    make([("2026-10-12", "08:00", "17:30", 30), ("2026-10-13", "08:00", "17:30")], *WEEK, shift_system="fixed"),
    make(_every_day(*WEEK), *WEEK),
    make(_every_day("2026-10-05", "2026-10-18"), "2026-10-05", "2026-10-18", week_starts_on="unknown"),
    make(_every_day("2026-10-05", "2026-10-11"), "2026-10-05", "2026-10-11"),
    make([("2026-10-10", "09:00", "13:00")], "2026-10-05", "2026-10-11"),
    make([("2026-10-09", "22:00", "06:00")], "2026-10-05", "2026-10-11"),
    make([("2026-11-27", "22:00", "06:00")], "2026-11-23", "2026-11-29"),
    make([("2026-10-05", "09:00", "13:00")], "2026-10-05", "2026-10-11"),
    make_month(2026, 10, (0, 1, 2, 3, 4, 6), 36000),
    make([("2026-11-28", "09:00", "13:00")], "2026-11-23", "2026-11-29"),
    make([("2026-11-23", "09:00", "13:00")], "2026-11-23", "2026-11-29"),
    make([("2015-01-05", "09:00", "13:00")], "2015-01-05", "2015-01-11"),
]
NEVER_ON_THE_FORM = {
    ("minimum_wage", "pending"), ("regular_hours", "over_8"),
    ("rest_day_pay", "week_start_varies"), ("rest_day_pay", "week_start_varies_owed"),  # notes, which the
    ("rest_day_pay", "partial_week"),  # form leaves out
    ("rest_break", "outside_effective"),  # in force since 1984; no record may start before 2000
}


def test_every_kind_of_result_is_told_to_the_mediator_as_a_fact_and_a_question():
    seen = set()
    for data in RECORDS:
        a = run(data)
        seen |= {(rule.id, f.variant) for verdict in Verdict for rule, f in a.findings(verdict)}
        for rule_id, variant, (heading, fact, *asks, effect) in _open_items(a):
            title = CATALOGS["zh-TW"][f"rule.{rule_id}.title"]
            text = "\n".join([fact, *asks])
            assert fact.startswith("     事實：") and not fact.startswith(f"     事實：{title}："), (rule_id, variant)
            assert asks and all(ask.startswith("     待確認：") for ask in asks), (rule_id, variant)
            assert "健檢報告" not in text and "你" not in text and "{" not in text, (rule_id, variant)
        assert "{" not in (paperwork.mediation_draft(a) or "")
    kinds = {tuple(key.split(".")[1:]) for key in CATALOGS["zh-TW"] if key.startswith("rule.")}
    assert {k for k in kinds if k[1] != "title"} - NEVER_ON_THE_FORM <= seen


@pytest.mark.parametrize(("data", "fact", "ask"), [
    (make(_every_day(*WEEK), *WEEK),
     "所在之週 7 日都有出勤，沒有例假", "是否因天災、事變或突發事件停止例假"),
    (make([("2026-09-27", "22:00", "06:00"), ("2026-09-28", "22:00", "06:00")], "2026-09-21", "2026-09-29"),
     "：有班次跨過午夜，碰到 2026-09-28（孔子誕辰紀念日／教師節）", "哪些時數算國定假日出勤"),
    (make([("2026-11-27", "22:00", "06:00")], "2026-11-23", "2026-11-29"),
     "碰到 2026-11-28（115年地方公職人員選舉投票日）。這一天是有投票權的勞工才放假的日子", "申請人有沒有投票權"),
    (make([("2026-10-19", "09:00", "13:00")], "2026-10-19", "2026-10-25"),
     "2026-10-25（臺灣光復暨金門古寧頭大捷紀念日）是國定假日，當天沒有上班", "當天原本有沒有排班"),
    (make_month(2026, 11, range(5), 28590, agreed_monthly_hours=168),
     "如果是全職，每月少給 910 元", "申請人是全職還是部分工時"),
], ids=["seven days in a row", "night shifts into and out of a holiday", "night shift into polling day", "holiday off", "full-time roster"])
def test_an_open_fact_says_what_happened_and_what_to_find_out(data, fact, ask):
    text = "\n".join(paperwork.disputes(run(data)))
    assert fact in text and ask in text


@pytest.mark.parametrize(("data", "box"), [
    (make(LONG_DAY, *WEEK), "■"),
    (make([("2026-10-12", "08:00", "22:00", 60)], *WEEK, wage=250, payslip=20000), "□"),
    (make([("2026-10-12", "08:00", "22:00", 60)], *WEEK, wage=250, payslip=3000), "■"),
    (make_month(2026, 11, range(5), 28590), "□"),
], ids=["a certain shortfall", "over 12 hours but paid in full", "over 12 hours and paid short",
        "only a possible shortfall"])
def test_wages_are_ticked_only_when_a_shortfall_was_worked_out(data, box):
    draft = paperwork.mediation_draft(run(data))
    assert f"  {box} 工資（例：加班費）" in draft


def test_the_day_taken_as_the_rest_day_is_not_called_the_shortest_when_another_day_was_shorter():
    shifts = [*_every_day("2026-11-02", "2026-11-06", "09:00", "18:00", 60),
              ("2026-11-07", "09:00", "13:00"), ("2026-11-08", "09:00", "15:00")]
    a = run(make(shifts, "2026-11-01", "2026-11-30", pay_basis="monthly", agreed_wage=36000))
    assert "2026-11-08 所在之週 7 日都有出勤，沒有例假。以該日（出勤 6 小時）" in paperwork.mediation_draft(a)
    for lang, shortest in {"zh-TW": "工時最短的一天（2026-11-08", "vi": "ít nhất trong tuần đó (2026-11-08",
                           "id": "paling sedikit di minggu itu (2026-11-08",
                           "th": "น้อยที่สุดในสัปดาห์นั้น (2026-11-08"}.items():
        text = "\n".join(card["explanation"] for card in report.render(a, lang)["violations"])
        assert "2026-11-08" in text and shortest not in text, lang


@pytest.mark.parametrize("period", [("2026-10-01", "2026-11-15"), ("2026-11-03", "2026-11-20")],
                         ids=["a whole month and a half", "no whole month"])
def test_a_period_that_is_not_whole_months_is_not_said_to_hold_none(period):
    a = run(make(_every_day(*period, "09:00", "18:00", 60, weekdays=range(5)), *period,
                 pay_basis="monthly", agreed_wage=36000))
    text = "\n".join(paperwork.disputes(a))
    assert "沒有包含完整的月份" not in text and "紀錄期間不是剛好幾個完整的月份" in text


def test_wages_asked_for_in_the_story_are_ticked_with_the_amount_left_blank():
    shifts = _every_day("2026-10-05", "2026-10-15", "09:00", "20:00", 60, weekdays=range(5))
    data = make(shifts, "2026-10-05", "2026-10-18", pay_basis="monthly", agreed_wage=36000)
    draft = paperwork.mediation_draft(run(data))
    assert "請求依第 24 條第 1 項給付延長工時工資" in draft
    assert f"  ■ 工資（例：加班費）　請求金額：{paperwork.BLANK} 元" in draft


def test_the_sample_draft_lists_the_rotating_shift_question_as_the_open_fact(sample):
    draft = paperwork.mediation_draft(run(sample))
    appendix = draft[draft.index("附件　爭點整理"):]
    assert "請求金額 1,856 元只計入依班表和法條可以直接算出的項目：最低工資、國定假日工資" in appendix
    assert "1. 換班休息 11 小時（勞動基準法第34條第2項）" in appendix
    assert "兩班之間僅休息 9 小時" in appendix and "更換班次" not in appendix
    assert "對造人是否實行輪班制" in appendix
    assert "不影響請求金額" in appendix
    assert draft.index("申請人簽章") < draft.index("附件　爭點整理") < draft.index("送件前請改用")


def test_an_open_employment_relationship_puts_each_amount_it_holds_back_in_the_appendix():
    lines = paperwork.disputes(run(make(LONG_DAY, *WEEK, wage=180, relationship="contractor")))
    text = "\n".join(lines)
    assert "雙方是否為勞動基準法上的僱傭關係" in text
    assert "如經認定成立：另可請求" in text
    assert "沒有薪資單，已領金額以約定工資推算。" in text


def test_an_unknown_cycle_start_is_called_the_lowest_of_seven(sample):
    data = sample | {"employment": sample["employment"] | {"week_starts_on": "unknown"}}
    assert any("7 種起算日分別計算，採金額最低的一種" in line for line in paperwork.disputes(run(data)))


def test_unpaid_agreed_wage_is_named_among_the_counted_items():
    a = run(make([("2026-10-10", "09:00", "17:00", 60)], "2026-10-05", "2026-10-11", wage=200, payslip=1000,
                 week_starts_on="unknown"))
    [line] = [x for x in paperwork.disputes(a) if "只計入" in x]
    assert "項目：約定工資未付足的部分、國定假日工資。" in line
    assert "尚待確認的事項沒有算進去" not in line


def test_a_full_time_roster_with_no_agreed_hours_is_written_as_a_question_not_a_breach():
    text = "\n".join(paperwork.disputes(run(make_month(2026, 11, range(5), 28590))))
    assert "如果是全職，每月少給 910 元" in text and "如經認定成立：另可請求 910 元" in text


def test_a_full_time_roster_with_fewer_agreed_hours_is_written_as_a_question_too():
    text = "\n".join(paperwork.disputes(run(make_month(2026, 11, range(5), 28590, agreed_monthly_hours=168))))
    assert "168 小時" in text and "如果是全職，每月少給 910 元" in text and "如經認定成立：另可請求 910 元" in text


def test_the_draft_says_how_the_hourly_rate_of_a_monthly_wage_was_worked_out():
    def rate_lines(weekdays, wage, hours):
        data = make_month(2026, 11, weekdays, wage, end="20:00", agreed_monthly_hours=hours)
        return [line for line in paperwork.mediation_draft(run(data)).splitlines() if "平日每小時工資額" in line]
    [full_time] = rate_lines(range(5), 36000, 174)
    assert "月薪 ÷ 30 ÷ 8" in full_time
    [read_as_full_time] = rate_lines(range(5), 36000, 168)
    assert "月薪 ÷ 30 ÷ 8" in read_as_full_time and "168 小時" in read_as_full_time
    [part_time] = rate_lines(range(4), 21000, 120)
    assert "月薪 ÷ 約定每月正常工作時數 120 小時" in part_time


def test_a_settled_record_with_nothing_open_has_no_appendix():
    a = run(make([("2026-10-12", "09:00", "17:00", 60)], *WEEK, wage=200, payslip=1400, week_starts_on="monday"))
    assert paperwork.disputes(a) == []
    assert "附件　爭點整理" not in paperwork.mediation_draft(a)


@pytest.mark.parametrize("typed, printed", [
    ("Đài Bắc", "臺北市（Đài Bắc）"), (" Taoyuan ", "桃園市（Taoyuan）"), ("台北市", "台北市"), ("高雄", "高雄"),
    ("Hsinchu", "Hsinchu"), ("", "＿＿＿＿"),
])
def test_a_workplace_typed_in_another_language_is_printed_in_chinese_too(typed, printed):
    form = paperwork.mediation_draft(run({**make(LONG_DAY, *WEEK), "city": typed}))
    assert f"勞務提供地：{printed}\n" in form
