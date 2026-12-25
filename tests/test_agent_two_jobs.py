"""A worker with two jobs. A case holds one employer and one wage, so shifts from a second employer would be
paid at the wrong rate."""

import pytest

from labor_radar import extraction
from labor_radar.agent import questions, tools
from labor_radar.agent.case import Case, facts_state, get_path, put_path, with_turn
from labor_radar.agent.llm import ScriptedLLM, Step
from labor_radar.agent.loop import run_turn
from labor_radar.agent.tools import Attachment, Ctx
from labor_radar.i18n import CATALOGS, t

WEEK = [f"2026-10-{d}" for d in range(12, 17)]
NEXT_MONTH = [f"2026-11-{d:02}" for d in range(9, 14)]
PHOTO = Attachment(b"x", "image/png")
ANSWERS = {
    "employment.relationship": "employee", "employment.domestic_worker": False,
    "employment.shift_system": "rotating", "employment.special_hours_arrangement": "no",
    "employment.responsibility_system": "no", "employment.overtime_consent": "no",
    "employment.week_starts_on": "monday", "period.start": "2026-10-12", "period.end": "2026-10-18",
}


def schedule(employer, wage, start, end, days=WEEK):
    return extraction.Draft.model_validate({
        "document_type": "schedule", "employer_name": employer, "hourly_wage": wage, "unreadable": [],
        "shifts": [{"date": day, "start": start, "end": end} for day in days]})


def payslip(employer, gross_pay, start=None, end=None):
    return extraction.Draft.model_validate({
        "document_type": "payslip", "employer_name": employer, "gross_pay": gross_pay, "unreadable": [], "shifts": [],
        "pay_period_start": start, "pay_period_end": end})


def shifts(start, end, days=WEEK):
    return [{"date": day, "start": start, "end": end, "break_minutes": 0} for day in days]


BREAKFAST = schedule("晨光早餐店", 200, "06:00", "14:00")
STORE = schedule("夜貓超商", 230, "18:00", "23:00")
FIRST = "時薪 200 元，10/12 到 10/16 每天 06:00 到 14:00"
FIRST_FACTS = {"employment.pay_basis": "hourly", "employment.agreed_wage": 200, "shifts": shifts("06:00", "14:00")}
WAGE, SHIFTS = {"employment.agreed_wage": 230}, {"shifts": shifts("18:00", "23:00")}
SECOND = "夜貓超商時薪 230 元，10/12 到 10/16 每天 18:00 到 23:00"
SECOND_FACTS = {"employer.name": "夜貓超商", **WAGE, **SHIFTS}
ANOTHER = "我還有另一份工作，時薪 230，10/12 到 10/16 每天 18:00 到 23:00"
MORE, MORE_FACTS = "早餐店 10/17 也有上班，06:00 到 14:00", {"shifts": shifts("06:00", "14:00", ["2026-10-17"])}


def read(monkeypatch, case, photo, text="這是班表", lang="zh-TW", **args):
    monkeypatch.setattr(extraction, "extract", lambda data, mime, today: photo)
    return tools.call(with_turn(case, "user", text), "read_document", args, Ctx(lang=lang, attachment=PHOTO))


def turn(monkeypatch, case, photo, text, *steps, lang="zh-TW"):
    reads = []
    monkeypatch.setattr(extraction, "extract", lambda data, mime, today: reads.append(data) or photo)
    llm = ScriptedLLM(steps)
    return run_turn(case, text, llm, lang, PHOTO if photo else None), llm, reads


def facts(text, values):
    return [{"path": path, "value": value, "quote": text} for path, value in values.items()]


def say(case, text, *calls, quoted=None, **args):
    """One message, whose facts the model may send in more than one call."""
    case, ctx, result = with_turn(case, "user", text), Ctx(lang="zh-TW"), None
    for values in calls:
        case, result = tools.call(case, "set_facts", {"facts": facts(quoted or text, values), **args}, ctx)
    return case, result


def checked(case, answers=ANSWERS):
    case = case.model_copy(deep=True)
    for path, value in answers.items():
        put_path(case.draft, path, value)
    return tools.call(case.model_copy(update={"confirmed": True}), "run_check", {}, Ctx(lang="zh-TW"))[1]


def claim(case, answers=ANSWERS):
    return checked(case, answers)["claim"]


def assert_left_out(first, case, result):
    assert result["ask_worker"] and facts_state(case) == facts_state(first)
    owed = claim(case)
    assert (owed["required"], owed["shortfall"]) == ("8,000", "0") and len(case.draft["shifts"]) == 5


@pytest.fixture
def breakfast(monkeypatch):
    return read(monkeypatch, Case(), BREAKFAST)[0]


@pytest.fixture
def nameless():
    return say(Case(), FIRST, FIRST_FACTS)[0]


@pytest.fixture
def named():
    return say(Case(), f"晨光早餐店{FIRST}", {"employer.name": "晨光早餐店", **FIRST_FACTS})[0]


# ---------- photos from two employers ----------

def test_a_photo_from_a_second_employer_is_not_stored_and_the_model_is_told_why(monkeypatch, breakfast):
    result, llm, _ = turn(monkeypatch, breakfast, STORE, "這是我的班表",
                          Step.calling(("next_questions", {})), Step.saying("這張是另一家的，沒有存進來。"))
    told = llm.requests[0].contents[-1]["parts"][-1]["text"]
    assert facts_state(result.case) == facts_state(breakfast)
    assert result.trace[0]["ok"] is False
    assert "晨光早餐店" in told and "夜貓超商" in told and "已經讀進資料表" not in told


def test_a_photo_from_a_second_employer_does_not_change_what_the_first_one_owes(monkeypatch, breakfast):
    both, _ = read(monkeypatch, breakfast, STORE)
    assert (claim(breakfast)["required"], claim(breakfast)["shortfall"]) == ("8,000", "0")
    assert claim(both) == claim(breakfast)


@pytest.mark.parametrize("lang", CATALOGS)
def test_the_refusal_says_where_to_check_the_second_employer_with_the_words_on_the_screen(monkeypatch, breakfast, lang):
    _, result = read(monkeypatch, breakfast, STORE, lang=lang)
    assert CATALOGS[lang]["agent.new"] in result["error"] and CATALOGS[lang]["agent.tab.form"] in result["error"]


def test_a_wage_typed_with_the_second_employers_photo_is_not_stored(monkeypatch, breakfast):
    wage = {"path": "employment.agreed_wage", "value": 230, "quote": "時薪230"}
    result, _, _ = turn(monkeypatch, breakfast, STORE, "這是我另一份工作的班表，時薪230",
                        Step.calling(("set_facts", {"facts": [wage]})), Step.saying("這張是另一家的，沒有存進來。"))
    assert facts_state(result.case) == facts_state(breakfast)


def test_the_model_is_told_not_to_write_a_shop_name_whose_number_the_guard_stops(monkeypatch, breakfast):
    _, digits = read(monkeypatch, breakfast, schedule("7-ELEVEN 信義門市", 200, "18:00", "23:00"))
    _, plain = read(monkeypatch, breakfast, STORE)
    assert "Do not write 7-ELEVEN 信義門市" in digits["error"] and "Do not write" not in plain["error"]


# ---------- one employer under two names ----------

@pytest.mark.parametrize("first, second", [
    ("小明商行", "小明商行信義店"), ("小明商行信義店", "小明商行（信義店）"), ("ＡＢ小吃", "ab 小吃"), ("臺北茶行", "台北茶行"),
])
def test_two_spellings_of_one_employer_go_into_one_check(monkeypatch, first, second):
    case, _ = read(monkeypatch, Case(), schedule(first, 200, "06:00", "14:00"))
    case, result = read(monkeypatch, case, schedule(second, 200, "18:00", "23:00"))
    assert len(case.draft["shifts"]) == 10 and "ask_worker" not in result


def test_the_model_cannot_decide_by_itself_that_two_names_are_one_employer(monkeypatch, breakfast):
    case, result = read(monkeypatch, breakfast, STORE, same_employer_quote="這兩張是同一家")
    assert "error" in result and facts_state(case) == facts_state(breakfast)


# ---------- stored, but the worker has to be asked ----------

def test_another_wage_from_the_same_employer_is_stored_and_the_worker_is_asked_about_it(monkeypatch, breakfast):
    case, result = read(monkeypatch, breakfast, schedule("晨光早餐店", 210, "18:00", "23:00"))
    assert get_path(case.draft, "employment.agreed_wage") == 210 and "210" in result["ask_worker"][0]


# ---------- the worker types it ----------

def test_a_second_job_the_worker_types_does_not_change_the_first(breakfast):
    case, result = say(breakfast, "我還有另一份工作，在夜貓超商，時薪230",
                       {"employer.name": "夜貓超商", "employment.agreed_wage": 230})
    assert facts_state(case) == facts_state(breakfast)
    assert "晨光早餐店" in result["error"] and "夜貓超商" in result["error"]


def test_the_worker_can_correct_the_employers_name(breakfast):
    text = "店名錯了，是辰光早餐店"
    asked, _ = say(breakfast, text, {"employer.name": "辰光早餐店"}, same_employer_quote="店名錯了")
    corrected, _ = say(asked, "對，同一家，只是店名打錯", {"employer.name": "辰光早餐店"}, quoted=text,
                       same_employer_quote="同一家")
    longer, _ = say(breakfast, "全名是晨光早餐店信義店", {"employer.name": "晨光早餐店信義店"})
    assert [get_path(c.draft, "employer.name") for c in (asked, corrected, longer)] == [
        "晨光早餐店", "辰光早餐店", "晨光早餐店信義店"]
    assert corrected.draft["shifts"] == breakfast.draft["shifts"]


def test_the_employer_can_change_while_no_shift_or_wage_is_stored():
    case, _ = say(Case(), "我在晨光早餐店上班", {"employer.name": "晨光早餐店"})
    case, _ = say(case, "不對，是夜貓超商", {"employer.name": "夜貓超商"})
    assert get_path(case.draft, "employer.name") == "夜貓超商"


# ---------- data that names no employer ----------

def test_a_second_job_typed_with_its_name_does_not_join_a_first_one_typed_without(nameless):
    assert_left_out(nameless, *say(nameless, SECOND, SECOND_FACTS))


def test_a_photo_does_not_join_a_first_job_typed_without_a_name(monkeypatch, nameless):
    assert_left_out(nameless, *read(monkeypatch, nameless, STORE))


@pytest.mark.parametrize("first", ["breakfast", "nameless"])
@pytest.mark.parametrize("calls", [({**WAGE, **SHIFTS},), (WAGE, SHIFTS), (SHIFTS, WAGE)])
def test_a_second_job_typed_without_a_name_does_not_join_the_first(request, first, calls):
    first = request.getfixturevalue(first)
    assert_left_out(first, *say(first, ANOTHER, *calls))


def test_a_photo_that_names_no_employer_does_not_join_one_that_does(monkeypatch, breakfast):
    assert_left_out(breakfast, *read(monkeypatch, breakfast, schedule(None, None, "18:00", "23:00")))


def test_two_photos_that_name_no_employer_are_added_and_asked_about_unless_the_wages_differ(monkeypatch):
    first, _ = read(monkeypatch, Case(), schedule(None, 200, "06:00", "14:00"))
    added, asked = read(monkeypatch, first, schedule(None, 200, "18:00", "23:00"))
    assert len(added.draft["shifts"]) == 10 and asked["ask_worker"]
    assert_left_out(first, *read(monkeypatch, first, schedule(None, 230, "18:00", "23:00")))


def test_a_message_about_two_jobs_stores_only_the_first():
    text = f"晨光早餐店{FIRST}；{SECOND}"
    case, result = say(Case(), text, {"employer.name": "晨光早餐店", **FIRST_FACTS}, SECOND_FACTS)
    assert result["ask_worker"] and claim(case)["required"] == "8,000" and len(case.draft["shifts"]) == 5


def test_two_branches_do_not_join_through_a_name_that_fits_both(monkeypatch):
    case, _ = read(monkeypatch, Case(), schedule("小明商行信義店", 200, "06:00", "14:00"))
    case, _ = read(monkeypatch, case, schedule("小明商行", 200, "18:00", "23:00"))
    after, result = read(monkeypatch, case, schedule("小明商行大安店", 200, "06:00", "14:00", NEXT_MONTH))
    assert result["ask_worker"] and facts_state(after) == facts_state(case) and len(after.draft["shifts"]) == 10


# ---------- the worker says that it is another job ----------

@pytest.mark.parametrize("first", ["breakfast", "named", "nameless"])
@pytest.mark.parametrize("text, values", [
    ("我晚上還有另一份工作，時薪 230", WAGE),
    ("我還有一份工作，10/12 到 10/16 每天 18:00 到 23:00", SHIFTS),
    ("我另一份工作這個月領 5750 元", {"payslips.gross_pay": 5750}),
    ("我另外一份工作是月薪 30000", {"employment.pay_basis": "monthly", "employment.agreed_wage": 30000}),
    ("Tôi còn một công việc khác, lương 230", WAGE),
    ("Saya punya pekerjaan lain, upah 230", WAGE),
    ("ฉันมีงานอื่นด้วย ค่าจ้าง 230", WAGE),
])
def test_what_the_worker_types_about_another_job_does_not_change_the_first(request, first, text, values):
    first = request.getfixturevalue(first)
    case, result = say(first, text, values)
    assert_left_out(first, case, result)
    assert result["ask_worker"][0].count("晨光早餐店") < 2


@pytest.mark.parametrize("photo", [schedule(None, None, "18:00", "23:00"), payslip(None, 5750)])
def test_a_photo_the_worker_says_is_from_another_job_does_not_change_the_first(monkeypatch, nameless, photo):
    assert_left_out(nameless, *read(monkeypatch, nameless, photo, text="這是我另一份工作的"))


@pytest.mark.parametrize("first, second", [
    ({"employer.name": "晨光早餐店", **FIRST_FACTS}, SECOND_FACTS), (FIRST_FACTS, {**WAGE, **SHIFTS}),
    (FIRST_FACTS, {"employment.agreed_wage": "230", **SHIFTS}),
])
def test_two_jobs_sent_in_one_call_are_refused_until_the_model_sends_only_the_first(first, second):
    text = f"晨光早餐店{FIRST}。{SECOND}"
    case, ctx = with_turn(Case(), "user", text), Ctx(lang="zh-TW")
    case, result = tools.call(case, "set_facts", {"facts": facts(text, first) + facts(text, second)}, ctx)
    assert "first job" in result["error"] and facts_state(case) == facts_state(Case())
    case, result = tools.call(case, "set_facts", {"facts": facts(text, first)}, ctx)
    assert "error" not in result and claim(case)["required"] == "8,000"


def test_data_without_a_name_is_left_out_while_the_worker_has_not_answered(breakfast):
    asked, _ = say(breakfast, SECOND, SECOND_FACTS)
    assert_left_out(breakfast, *say(with_turn(asked, "user", "是另一家"), "那邊時薪 230", WAGE))
    wage = {"employer.name": "晨光早餐店", "employment.pay_basis": "hourly", "employment.agreed_wage": 200}
    first, _ = say(Case(), "晨光早餐店時薪 200 元", wage)
    asked, _ = say(first, "夜貓超商時薪 230 元", {"employer.name": "夜貓超商", **WAGE})
    case, result = say(asked, "那邊 10/12 到 10/16 每天 18:00 到 23:00", SHIFTS)
    assert result["ask_worker"] and facts_state(case) == facts_state(first)


def test_the_model_can_say_that_the_facts_are_from_another_job(nameless):
    case, result = say(nameless, "那邊時薪 230", WAGE, another_job=True)
    assert "stored" not in result and get_path(case.draft, "employment.agreed_wage") == 200
    case, _ = say(case, "是同一家", WAGE, quoted="那邊時薪 230", another_job=True)
    assert get_path(case.draft, "employment.agreed_wage") == 230


def test_the_first_job_is_stored_even_when_the_model_calls_it_another_job():
    case, _ = say(Case(), FIRST, FIRST_FACTS, another_job=True)
    assert len(case.draft["shifts"]) == 5


# ---------- a worker with one job ----------

@pytest.mark.parametrize("first", ["breakfast", "named", "nameless"])
@pytest.mark.parametrize("text", ["時薪打錯了，是 210", "老闆幫我加薪，現在時薪 210", "最近有特別的工作，時薪 210"])
def test_a_new_wage_for_the_same_job_is_stored_without_a_question(request, first, text):
    case, result = say(request.getfixturevalue(first), text, {"employment.agreed_wage": 210})
    assert "ask_worker" not in result and claim(case)["required"] == "8,400"


def test_more_work_at_the_first_employer_is_stored_without_a_question(monkeypatch, breakfast, nameless):
    case, result = say(nameless, MORE, MORE_FACTS)
    assert "ask_worker" not in result and len(case.draft["shifts"]) == 6
    photo = schedule("晨光早餐店", 200, "06:00", "14:00", NEXT_MONTH)
    case, result = read(monkeypatch, breakfast, photo, text="這是早餐店下個月的班表，我還有另一份工作")
    assert "error" not in result and len(case.draft["shifts"]) == 10


def test_a_corrected_wage_is_stored_and_the_reply_says_which_shifts_it_now_pays(monkeypatch, breakfast):
    text = "時薪打錯了，是 210"
    call = Step.calling(("set_facts", {"facts": facts(text, {"employment.agreed_wage": 210})}))
    result, _, _ = turn(monkeypatch, breakfast, None, text, call, Step.saying("好，記下來了。"))
    assert claim(result.case)["required"] == "8,400"
    assert result.reply.splitlines()[-1] == t("zh-TW", "agent.wage_changed", count=5, wage=210)


@pytest.mark.parametrize("text, told", [
    ("在超商打工，時薪 196", {"employment.pay_basis": "hourly", "employment.agreed_wage": 196}),
    ("在超商打工，時薪 196", {"employer.name": "超商", "employment.pay_basis": "hourly", "employment.agreed_wage": 196}),
    ("上個月領 7000 元", {"payslips.gross_pay": 7000}),
])
def test_the_first_schedule_is_stored_and_asked_about_and_the_next_one_is_not(monkeypatch, text, told):
    case, _ = say(Case(), text, told)
    case, result = read(monkeypatch, case, schedule("全家超商民權店", 196, "06:00", "14:00"))
    assert len(case.draft["shifts"]) == 5 and len(result["ask_worker"]) == 1
    case, result = read(monkeypatch, case, schedule("全家超商民權店", 196, "06:00", "14:00", NEXT_MONTH))
    assert len(case.draft["shifts"]) == 10 and "ask_worker" not in result


def test_what_the_worker_types_about_the_shifts_in_the_photo_is_stored(breakfast):
    case, paid = say(breakfast, "這個月領 7000 元", {"payslips.gross_pay": 7000})
    case, moved = say(case, "10/12 其實做到 15:00", {"shifts": shifts("06:00", "15:00", WEEK[:1])})
    assert "error" not in paid and "error" not in moved
    assert len(case.draft["shifts"]) == 5 and get_path(case.draft, "payslips.gross_pay") == 7000


def test_one_job_told_in_several_messages_is_stored_without_a_question(monkeypatch):
    case, _ = say(Case(), "我在晨光早餐店上班", {"employer.name": "晨光早餐店"})
    case, _ = say(case, FIRST, FIRST_FACTS)
    case, more = say(case, "10/19 也是 06:00 到 14:00", {"shifts": shifts("06:00", "14:00", ["2026-10-19"])})
    case, photo = read(monkeypatch, case, schedule("晨光早餐店", 200, "06:00", "14:00", NEXT_MONTH))
    assert "ask_worker" not in more and "ask_worker" not in photo and len(case.draft["shifts"]) == 11


def test_a_photo_from_a_shop_the_worker_did_not_name_is_stored_and_asked_about(monkeypatch):
    case, _ = say(Case(), "我在晨光早餐店上班", {"employer.name": "晨光早餐店"})
    case, result = read(monkeypatch, case, STORE)
    assert "晨光早餐店" in result["ask_worker"][0] and "夜貓超商" in result["ask_worker"][0]
    assert claim(case)["required"] == "5,750"
    after, result = read(monkeypatch, case, BREAKFAST)
    assert result["ask_worker"] and facts_state(after) == facts_state(case)


# ---------- one employer, a payslip for each month ----------

SEPTEMBER, OCTOBER, NOVEMBER = (
    ("2026-09-01", "2026-09-30"), ("2026-10-01", "2026-10-31"), ("2026-11-01", "2026-11-30"))


def paid(monkeypatch, case, *slips):
    """The case after these payslips. The page keeps the case between messages, so it goes through JSON each time."""
    result = None
    for gross_pay, *days in slips:
        case, result = read(monkeypatch, case, payslip("晨光早餐店", gross_pay, *days), text="這是薪資單")
        case = Case.model_validate_json(case.model_dump_json())
    return case, result


NO_PERIOD = {path: value for path, value in ANSWERS.items() if not path.startswith("period.")}


def claimed(case, answers=ANSWERS):
    owed = claim(case, answers)
    return owed["required"], owed["paid"], owed["shortfall"]


def settled(case, **period):
    """The amounts for the period the payslips gave, or for the one the worker gives."""
    return claimed(case, NO_PERIOD | {f"period.{edge}": day for edge, day in period.items()})


@pytest.fixture
def both_months(monkeypatch, breakfast):
    return read(monkeypatch, breakfast, schedule("晨光早餐店", 200, "06:00", "14:00", NEXT_MONTH))[0]


@pytest.mark.parametrize("slips", [
    [(8000, *OCTOBER), (8000, *NOVEMBER)], [(8000, *NOVEMBER), (8000, *OCTOBER)],
    [(8000, *OCTOBER), (8000, *NOVEMBER), (8000, *OCTOBER)], [(8000, *OCTOBER), (8000, *OCTOBER), (8000, *NOVEMBER)],
    [(7000, *OCTOBER), (8000, *OCTOBER), (8000, *NOVEMBER)], [(7000, *OCTOBER), (8000, *NOVEMBER), (8000, *OCTOBER)]])
def test_two_months_paid_in_full_are_not_short(monkeypatch, both_months, slips):
    case, result = paid(monkeypatch, both_months, *slips)
    assert settled(case) == ("16,000", "16,000", "0") and "ask_worker" not in result


def test_a_month_paid_short_still_shows(monkeypatch, both_months):
    case, _ = paid(monkeypatch, both_months, (7000, *OCTOBER), (8000, *NOVEMBER))
    assert settled(case) == ("16,000", "15,000", "1000")


def test_the_months_may_arrive_one_after_the_other(monkeypatch, breakfast):
    october, _ = paid(monkeypatch, breakfast, (8000, *OCTOBER))
    november, _ = read(monkeypatch, october, schedule("晨光早餐店", 200, "06:00", "14:00", NEXT_MONTH))
    case, _ = paid(monkeypatch, november, (8000, *NOVEMBER))
    assert settled(case) == ("16,000", "16,000", "0")


@pytest.mark.parametrize("slips", [[8000], [8000, 8000], [7000, 8000]])
def test_a_payslip_sent_again_or_corrected_counts_once(monkeypatch, breakfast, slips):
    case, result = paid(monkeypatch, breakfast, *((gross_pay, *OCTOBER) for gross_pay in slips))
    assert settled(case) == ("8,000", "8,000", "0") and "ask_worker" not in result


FIRST_HALF, SECOND_HALF = ("2026-10-01", "2026-10-14"), ("2026-10-14", "2026-10-31")


@pytest.mark.parametrize("slips", [
    [(4800, *FIRST_HALF), (3200, *SECOND_HALF)], [(3200, *SECOND_HALF), (4800, *FIRST_HALF)],
    [(4800, *FIRST_HALF), (3200, *SECOND_HALF), (3200, *SECOND_HALF)],
    [(4000, *FIRST_HALF), (3200, *SECOND_HALF), (4800, *FIRST_HALF)]])
def test_the_two_halves_of_a_month_may_both_print_the_day_between_them(monkeypatch, breakfast, slips):
    case, result = paid(monkeypatch, breakfast, *slips)
    assert settled(case) == ("8,000", "8,000", "0") and "ask_worker" not in result


@pytest.mark.parametrize("order", [1, -1])
@pytest.mark.parametrize("days, idle", [(WEEK[:3], SECOND_HALF), (WEEK[2:], FIRST_HALF)])
def test_a_shift_on_the_day_two_payslips_share_is_for_the_one_with_other_shifts(monkeypatch, days, idle, order):
    case, _ = read(monkeypatch, Case(), schedule("晨光早餐店", 200, "06:00", "14:00", days))
    case, result = paid(monkeypatch, case, *[(4000, *FIRST_HALF), (4000, *SECOND_HALF)][::order])
    assert settled(case) == ("4,800", "4,000", "800")
    for told in (result, checked(case, NO_PERIOD)):
        assert_names(told["payslips_not_counted"], (4000, *idle))
    assert_names(result["ask_worker"], idle)


def test_both_payslips_count_when_the_only_shift_is_on_the_day_they_share(monkeypatch):
    case, _ = read(monkeypatch, Case(), schedule("晨光早餐店", 200, "06:00", "14:00", WEEK[2:3]))
    case, result = paid(monkeypatch, case, (800, *FIRST_HALF), (800, *SECOND_HALF))
    assert settled(case) == ("1,600", "1,600", "0") and "payslips_not_counted" not in result


def test_payslips_without_dates_are_asked_about(monkeypatch, both_months):
    case, result = paid(monkeypatch, both_months, (8000,), (8000,))
    assert any("month" in ask for ask in result["ask_worker"])
    case, _ = say(case, "兩個月一共領 16000 元", {"payslips.gross_pay": 16000})
    assert settled(case, start="2026-10-12", end="2026-11-30") == ("16,000", "16,000", "0")


def test_a_pay_typed_after_a_payslip_is_asked_about(monkeypatch, both_months):
    october, _ = paid(monkeypatch, both_months, (8000, *OCTOBER))
    _, result = say(october, "十一月也領 8000 元", {"payslips.gross_pay": 8000})
    assert any("month" in ask for ask in result["ask_worker"])


def test_a_payslip_for_the_shifts_of_a_typed_pay_is_not_asked_about(monkeypatch, breakfast):
    typed, _ = say(breakfast, "這個月領 8000 元", {"payslips.gross_pay": 8000})
    case, result = paid(monkeypatch, typed, (8000, *OCTOBER))
    assert settled(case) == ("8,000", "8,000", "0") and "ask_worker" not in result


def assert_names(told, *slips):
    """One line for each payslip, with its dates and its amount."""
    assert len(told) == len(slips)
    assert all(str(part) in line for line, slip in zip(told, slips) for part in slip)


@pytest.mark.parametrize("slips", [[(7000, *OCTOBER), (8000, *NOVEMBER)], [(8000, *NOVEMBER), (7000, *OCTOBER)]])
def test_the_pay_of_a_month_without_shifts_cannot_hide_a_short_month(monkeypatch, breakfast, slips):
    case, result = paid(monkeypatch, breakfast, *slips)
    assert settled(case) == ("8,000", "7,000", "1000")
    assert any("2026-11-01" in ask for ask in result["ask_worker"])
    for told in (result, tools.call(case, "next_questions", {}, Ctx(lang="zh-TW"))[1], checked(case, NO_PERIOD)):
        assert_names(told["payslips_not_counted"], (8000, *NOVEMBER))


def test_a_payslip_counts_once_the_shifts_of_its_month_arrive(monkeypatch, breakfast):
    case, _ = paid(monkeypatch, breakfast, (7000, *OCTOBER), (8000, *NOVEMBER))
    case, result = read(monkeypatch, case, schedule("晨光早餐店", 200, "06:00", "14:00", NEXT_MONTH))
    assert settled(case) == ("16,000", "15,000", "1000") and "payslips_not_counted" not in result


def test_payslips_that_all_miss_the_shifts_are_asked_about_and_the_wage_is_not_called_unpaid(monkeypatch, breakfast):
    slips = [(3000, *SEPTEMBER), (3000, *NOVEMBER)]
    case, result = paid(monkeypatch, breakfast, *slips)
    assert_names(result["payslips_not_counted"], *slips)
    assert_names(result["ask_worker"], *(days for _, *days in slips))
    assert settled(case) == claimed(breakfast) == ("8,000", "8,000", "0")


def test_a_lone_payslip_for_other_days_is_asked_about_and_nothing_is_checked(monkeypatch, breakfast):
    case, result = paid(monkeypatch, breakfast, (3000, *NOVEMBER))
    assert_names(result["payslips_not_counted"], (3000, *NOVEMBER))
    assert_names(result["ask_worker"], NOVEMBER)
    assert result["gaps"] and "claim" not in checked(case, NO_PERIOD)


def test_a_monthly_wage_is_owed_without_shifts_so_every_payslip_counts(monkeypatch):
    case, _ = say(Case(), "晨光早餐店月薪 30000 元，10/12 到 10/16 每天 06:00 到 14:00", {
        "employer.name": "晨光早餐店", "employment.pay_basis": "monthly", "employment.agreed_wage": 30000,
        "shifts": shifts("06:00", "14:00")})
    case, result = paid(monkeypatch, case, (29000, *OCTOBER), (30000, *NOVEMBER))
    assert settled(case) == ("60,000", "59,000", "1000") and "payslips_not_counted" not in result


def test_the_assistant_may_name_the_payslip_that_is_not_counted_and_the_pay_that_is(monkeypatch, both_months):
    case, _ = paid(monkeypatch, both_months, (7000, *OCTOBER), (8500, *NOVEMBER))
    reply = "9/1 到 9/30 的薪資單 9,100 元還沒有算進去，算進去的是 15,500 元。那段時間有上班嗎？"
    result, _, _ = turn(monkeypatch, case, payslip("晨光早餐店", 9100, *SEPTEMBER), "這是薪資單",
                        Step.calling(("next_questions", {})), Step.saying(reply))
    assert result.reply == reply


def test_the_questions_do_not_depend_on_a_payslip_that_is_not_counted(monkeypatch):
    ten_hours, _ = read(monkeypatch, Case(), schedule("晨光早餐店", 200, "06:00", "16:00"))
    october, _ = paid(monkeypatch, ten_hours, (7000, *OCTOBER))
    both, _ = paid(monkeypatch, october, (8000, *NOVEMBER))
    assert questions.describe(both, "zh-TW") == questions.describe(october, "zh-TW")


# ---------- the worker's answer ----------

def test_typed_data_is_stored_once_the_worker_says_it_is_the_same_employer(nameless):
    asked, _ = say(nameless, SECOND, SECOND_FACTS)
    case, result = say(asked, "是同一家", SECOND_FACTS, quoted=SECOND)
    assert "error" not in result and len(case.draft["shifts"]) == 10


@pytest.mark.parametrize("before, now", [((), "是同一家"), (("是同一家",), "已附上：IMG_1234.png"),
                                         (("是同一家",), "這是十月的班表")])
def test_the_photo_is_stored_when_it_is_attached_again(monkeypatch, breakfast, before, now):
    asked, _ = read(monkeypatch, breakfast, STORE)
    for text in before:
        asked = with_turn(asked, "user", text)
    case, result = read(monkeypatch, asked, STORE, text=now)
    assert "error" not in result and len(case.draft["shifts"]) == 10
    assert get_path(case.draft, "employer.name") == "晨光早餐店"


def test_other_words_for_the_same_employer_count_once_the_model_quotes_them(monkeypatch, breakfast):
    asked, _, _ = turn(monkeypatch, breakfast, STORE, "這是班表",
                       Step.calling(("next_questions", {})), Step.saying("這兩家是同一家嗎？"))
    result, _, reads = turn(monkeypatch, asked.case, STORE, "對，是同一家公司",
                            Step.calling(("read_document", {"same_employer_quote": "是同一家公司"})),
                            Step.saying("好，都記下來了。"))
    assert len(result.case.draft["shifts"]) == 10 and len(reads) == 1 and "沒有存進來" not in result.reply


@pytest.mark.parametrize("no", ["不，{}", "Không, {}", "Tidak. {}", "ไม่, {}"])
def test_a_no_to_something_else_does_not_turn_the_answer_around(monkeypatch, breakfast, nameless, no):
    lang = {"不": "zh-TW", "K": "vi", "T": "id"}.get(no[0], "th")
    answer = no.format(t(lang, "agent.same_employer"))
    asked, _ = read(monkeypatch, breakfast, STORE)
    photo, _ = read(monkeypatch, asked, STORE, text=answer)
    asked, _ = say(nameless, SECOND, SECOND_FACTS)
    typed, _ = say(asked, answer, SECOND_FACTS, quoted=SECOND)
    assert len(photo.draft["shifts"]) == len(typed.draft["shifts"]) == 10


@pytest.mark.parametrize("args", [{}, {"same_employer_quote": "是同一家"}])
def test_an_answer_the_worker_takes_back_does_not_count(monkeypatch, breakfast, args):
    asked, _ = read(monkeypatch, breakfast, STORE)
    asked = with_turn(asked, "user", "是同一家")
    assert_left_out(breakfast, *read(monkeypatch, asked, STORE, text="不對，這是另一家", **args))


def test_a_yes_about_more_shifts_does_not_let_in_the_photo_asked_about_before(monkeypatch, breakfast):
    asked, _ = read(monkeypatch, breakfast, STORE)
    asked, _ = say(with_turn(asked, "user", "是另一家"), MORE, MORE_FACTS)
    case, _ = say(asked, "是同一家", MORE_FACTS, quoted=MORE)
    case, result = read(monkeypatch, case, STORE)
    assert result["ask_worker"] and len(case.draft["shifts"]) == 6 and claim(case)["required"] == "10,533.33"


@pytest.mark.parametrize("lang", CATALOGS)
def test_a_line_the_page_wrote_is_not_the_workers_answer(monkeypatch, breakfast, lang):
    same = t(lang, "agent.same_employer")
    line = t(lang, "agent.attached", name=f"{same}.png")
    asked, _ = read(monkeypatch, breakfast, STORE, text=line, lang=lang)
    case, result = read(monkeypatch, asked, STORE, text=line, lang=lang, same_employer_quote=same)
    assert "error" in result and facts_state(case) == facts_state(breakfast)


def test_the_words_that_first_mention_another_job_are_not_the_answer(monkeypatch, breakfast):
    text = "這是我另一份工作的班表"
    photo, _ = read(monkeypatch, breakfast, STORE, text=text, same_employer_quote="另一份工作")
    typed, _ = say(breakfast, ANOTHER, {**WAGE, **SHIFTS}, same_employer_quote="我還有另一份工作")
    assert facts_state(photo) == facts_state(typed) == facts_state(breakfast)


@pytest.mark.parametrize("answer, quote", [
    ("不是同一家", "是同一家"), ("Không phải cùng một công ty", "cùng một công ty"),
    ("Bukan perusahaan yang sama", "perusahaan yang sama"), ("ไม่ใช่บริษัทเดียวกัน", "บริษัทเดียวกัน"),
    ("是另一家，不是同一家", "是同一家"), ("是另一家，不是同一家", "是另一家"), ("這是另一家", "這是另一家"),
])
def test_a_no_cannot_be_quoted_as_a_yes(monkeypatch, breakfast, answer, quote):
    asked, _ = read(monkeypatch, breakfast, STORE)
    case, _ = read(monkeypatch, asked, STORE, text=answer, same_employer_quote=quote)
    assert facts_state(case) == facts_state(breakfast)


def test_a_yes_lets_in_only_what_was_asked_about(monkeypatch, breakfast, nameless):
    asked, _ = read(monkeypatch, breakfast, STORE)
    third, _ = read(monkeypatch, asked, schedule("老張便當", 210, "18:00", "23:00"), text="是同一家")
    assert facts_state(third) == facts_state(breakfast)
    asked, _ = say(nameless, SECOND, SECOND_FACTS)
    case, _ = say(asked, "是同一家", SECOND_FACTS, quoted=SECOND)
    later = {"employment.agreed_wage": 250, "shifts": shifts("08:00", "12:00", ["2026-10-19"])}
    after, result = say(case, "我還有另一份工作，時薪 250，10/19 08:00 到 12:00", later)
    assert result["ask_worker"] and facts_state(after) == facts_state(case)


def test_shifts_typed_after_a_photo_are_asked_about_once(breakfast):
    text = "10/19 也有上班，06:00 到 14:00"
    more = {"shifts": shifts("06:00", "14:00", ["2026-10-19"])}
    asked, result = say(breakfast, text, more)
    assert result["ask_worker"] and facts_state(asked) == facts_state(breakfast)
    case, _ = say(asked, "是同一家", more, quoted=text)
    case, result = say(case, "10/20 也有上班，06:00 到 14:00", {"shifts": shifts("06:00", "14:00", ["2026-10-20"])})
    assert "ask_worker" not in result and len(case.draft["shifts"]) == 7


# ---------- the line the page adds ----------

@pytest.mark.parametrize("lang, add", [
    ("zh-TW", "加一家公司"), ("vi", "Thêm một công ty"), ("id", "Tambah perusahaan"), ("th", "เพิ่มอีกหนึ่งบริษัท"),
])
def test_the_reply_itself_says_that_it_was_not_stored_and_how_to_go_on(monkeypatch, breakfast, lang, add):
    same, form = t(lang, "agent.same_employer"), t(lang, "agent.tab.form")
    said, store = Step.saying(f"{same}?"), Step.calling(("set_facts", {"facts": facts(SECOND, SECOND_FACTS)}))
    photo, _, _ = turn(monkeypatch, breakfast, STORE, t(lang, "agent.attached", name="IMG_1234.png"),
                       Step.calling(("next_questions", {})), said, lang=lang)
    typed, _, _ = turn(monkeypatch, breakfast, None, SECOND, store, said, lang=lang)
    for result, key in ((photo, "agent.left_out.photo"), (typed, "agent.left_out.typed")):
        line = result.reply.splitlines()[-1]
        assert line == t(lang, key, same=same, form=form)
        assert same in line and form in line and add in line and "夜貓超商" not in line
