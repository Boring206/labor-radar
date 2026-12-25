"""附件 爭點整理: the requested amount is a floor, and the open facts are listed for the mediator."""

from conftest import make, make_month, run

from labor_radar import paperwork

WEEK = ("2026-10-12", "2026-10-18")
LONG_DAY = [("2026-10-12", "08:00", "20:00", 60)]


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
