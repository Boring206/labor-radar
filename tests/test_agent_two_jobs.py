"""A worker with two jobs. A case holds one employer and one wage, so shifts from a second employer would be
paid at the wrong rate."""

import pytest

from labor_radar import extraction
from labor_radar.agent import tools
from labor_radar.agent.case import Case, facts_state, get_path, put_path, with_turn
from labor_radar.agent.llm import ScriptedLLM, Step
from labor_radar.agent.loop import run_turn
from labor_radar.agent.tools import Attachment, Ctx
from labor_radar.i18n import CATALOGS

WEEK = [f"2026-10-{d}" for d in range(12, 17)]
PHOTO = Attachment(b"x", "image/png")
ANSWERS = {
    "employment.relationship": "employee", "employment.domestic_worker": False,
    "employment.shift_system": "rotating", "employment.special_hours_arrangement": "no",
    "employment.responsibility_system": "no", "employment.overtime_consent": "no",
    "employment.week_starts_on": "monday", "period.start": "2026-10-12", "period.end": "2026-10-18",
}


def schedule(employer, wage, start, end):
    return extraction.Draft.model_validate({
        "document_type": "schedule", "employer_name": employer, "hourly_wage": wage, "unreadable": [],
        "shifts": [{"date": day, "start": start, "end": end} for day in WEEK]})


BREAKFAST = schedule("晨光早餐店", 200, "06:00", "14:00")
STORE = schedule("夜貓超商", 230, "18:00", "23:00")


def read(monkeypatch, case, photo, text="這是班表", lang="zh-TW", **args):
    monkeypatch.setattr(extraction, "extract", lambda data, mime, today: photo)
    return tools.call(with_turn(case, "user", text), "read_document", args, Ctx(lang=lang, attachment=PHOTO))


def turn(monkeypatch, case, photo, text, *steps):
    reads = []
    monkeypatch.setattr(extraction, "extract", lambda data, mime, today: reads.append(data) or photo)
    llm = ScriptedLLM(steps)
    return run_turn(case, text, llm, "zh-TW", PHOTO), llm, reads


def say(case, text, facts, **args):
    facts = [{"path": path, "value": value, "quote": text} for path, value in facts.items()]
    return tools.call(with_turn(case, "user", text), "set_facts", {"facts": facts, **args}, Ctx(lang="zh-TW"))


def claim(case):
    case = case.model_copy(deep=True)
    for path, value in ANSWERS.items():
        put_path(case.draft, path, value)
    _, view = tools.call(case.model_copy(update={"confirmed": True}), "run_check", {}, Ctx(lang="zh-TW"))
    return view["claim"]


@pytest.fixture
def breakfast(monkeypatch):
    return read(monkeypatch, Case(), BREAKFAST)[0]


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


def test_the_worker_can_say_that_two_names_are_one_employer(monkeypatch, breakfast):
    result, _, reads = turn(monkeypatch, breakfast, STORE, "這兩張是同一家，只是招牌名稱不同",
                            Step.calling(("read_document", {"same_employer_quote": "這兩張是同一家"})),
                            Step.saying("好，都記下來了。"))
    assert len(result.case.draft["shifts"]) == 10
    assert get_path(result.case.draft, "employer.name") == "晨光早餐店"
    assert len(reads) == 1


def test_the_model_cannot_decide_by_itself_that_two_names_are_one_employer(monkeypatch, breakfast):
    case, result = read(monkeypatch, breakfast, STORE, same_employer_quote="這兩張是同一家")
    assert "error" in result and facts_state(case) == facts_state(breakfast)


# ---------- stored, but the worker has to be asked ----------

def test_a_photo_that_names_no_employer_is_stored_and_the_worker_is_asked_about_it(monkeypatch, breakfast):
    nameless = schedule(None, None, "18:00", "23:00")
    case, result = read(monkeypatch, breakfast, nameless)
    assert len(case.draft["shifts"]) == 10 and "晨光早餐店" in result["ask_worker"][0]
    assert "ask_worker" not in read(monkeypatch, Case(), nameless)[1]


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
    refused, _ = say(breakfast, text, {"employer.name": "辰光早餐店"})
    corrected, _ = say(breakfast, text, {"employer.name": "辰光早餐店"}, same_employer_quote="店名錯了")
    longer, _ = say(breakfast, "全名是晨光早餐店信義店", {"employer.name": "晨光早餐店信義店"})
    assert [get_path(c.draft, "employer.name") for c in (refused, corrected, longer)] == [
        "晨光早餐店", "辰光早餐店", "晨光早餐店信義店"]
    assert corrected.draft["shifts"] == breakfast.draft["shifts"]


def test_the_employer_can_change_while_no_shift_or_wage_is_stored():
    case, _ = say(Case(), "我在晨光早餐店上班", {"employer.name": "晨光早餐店"})
    case, _ = say(case, "不對，是夜貓超商", {"employer.name": "夜貓超商"})
    assert get_path(case.draft, "employer.name") == "夜貓超商"
