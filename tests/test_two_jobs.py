"""One record is one employer, so a worker with two jobs gets one record per company. The form's side of that is
static/jobs.js: which company a photo belongs to, and what each company's part of the form says. This test runs
the script in Node, takes its photos from /api/draft and sends the records to /api/check, as the page does."""

import json
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from labor_radar import web
from labor_radar.web import app

client = TestClient(app)
SCRIPT = Path(web.__file__).parent / "static" / "jobs.js"
SAMPLES = Path(__file__).resolve().parents[1] / "samples"
HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const { code, given } = JSON.parse(fs.readFileSync(0, "utf8"));
const page = vm.createContext({ given });
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), page);
console.log(JSON.stringify(vm.runInContext(code, page)));
"""
DAYS = [f"2026-10-{day:02}" for day in (5, 6, 7, 8, 9, 12, 13, 14, 15, 16)]
NOVEMBER_DAYS = [f"2026-11-{day:02}" for day in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13)]
DECEMBER_DAYS = [f"2026-12-{day:02}" for day in (1, 2, 3, 4, 7, 8, 9)]


def js(code, **given):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    done = subprocess.run([node, "-e", HARNESS, str(SCRIPT)], input=json.dumps({"code": code, "given": given}),
                          capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def photo(employer, start="17:00", end="22:00", wage=185, days=DAYS, **more):
    """The draft of one photo. By default 10 shifts of 5 hours."""
    read = {"document_type": "schedule", "worker_name": "阮氏模擬", "employer_name": employer, "hourly_wage": wage,
            "shifts": [{"date": day, "start": start, "end": end, "break_minutes": 0} for day in days]} | more
    response = client.post("/api/draft?today=2026-10-20", content=json.dumps(read))
    assert response.status_code == 200, response.text
    return response.json()


def tea(**more):
    return photo("模擬手搖飲店", **more)


def breakfast(**more):
    return photo("模擬早餐店", "07:00", "12:00", 190, **more)


def place(draft, form, current=0, **options):
    """Read a draft on a form that holds these records, showing the one at `current`."""
    return js("""
      const after = placeDraft(given.form.map((record) => recordJob(record)), given.current, given.draft, given.options);
      ({ ...after, form: after.jobs.map(jobRecord) })""", form=form, current=current, draft=draft, options=options)


def read(*drafts):
    """The records on the form after these photos, read one after another on an empty form."""
    return js("""
      given.drafts.reduce((form, draft) => placeDraft(form.jobs, form.current, draft),
                          { jobs: [recordJob(BLANK_RECORD)], current: 0 }).jobs.map(jobRecord)""", drafts=drafts)


def names(form):
    return [record["employer"]["name"] for record in form]


def shifts(form):
    return [len(record["shifts"]) for record in form]


def check(record):
    response = client.post("/api/check?lang=zh-TW&count=false", json=record)
    assert response.status_code == 200, response.text
    return response.json()


# ---------- the bug: both companies in one record, at the wage of the photo read last ----------

@pytest.mark.parametrize("order", [(tea, breakfast), (breakfast, tea)])
def test_each_company_is_checked_as_if_its_photo_were_the_only_one(order):
    form = read(*(company() for company in order))
    assert len(form) == 2
    together = {record["employer"]["name"]: check(record) for record in form}
    # 50 hours at each company, against the minimum wage of 196.
    assert {name: int(view["claim"]["shortfall"]) for name, view in together.items()} == {
        "模擬手搖飲店": 50 * (196 - 185), "模擬早餐店": 50 * (196 - 190)}
    for company in order:
        [alone] = read(company())
        assert together[alone["employer"]["name"]] == check(alone)


def test_a_company_added_by_hand_starts_with_the_worker_and_the_period_only(sample):
    [added] = js("[nextJob(recordJob(given.sample))].map(jobRecord)", sample=sample)
    assert added["worker"] == sample["worker"] and added["city"] == sample["city"]
    assert added["period"] == sample["period"]
    assert added["employer"] == {"name": "—"} and added["employment"]["agreed_wage"] == 0
    assert added["shifts"] == added["payslips"] == []
    assert js("isBlank(nextJob(recordJob(given.sample)))", sample=sample)


@pytest.mark.parametrize("typed", [{"employer_name": "模擬早餐店"}, {"agreed_wage": "190"}, {"gross_pay": "9000"},
                                   {"rows": [{"date": "2026-10-05", "start": "", "end": "", "break_minutes": "0"}]}])
def test_a_company_with_anything_of_its_own_is_not_blank(typed):
    assert js("isBlank({ ...recordJob(BLANK_RECORD), ...given.typed })", typed=typed) is False


# ---------- which company a photo belongs to ----------

def test_a_photo_goes_to_its_own_company_whichever_one_is_shown():
    more = tea(days=["2026-10-19", "2026-10-20"])
    after = place(more, read(tea(), breakfast()), current=1)
    assert (after["current"], shifts(after["form"])) == (0, [12, 10])
    assert after["form"][0]["period"] == {"start": "2026-10-05", "end": "2026-10-20"}


def test_the_same_photo_twice_lists_its_shifts_once():
    assert shifts(read(tea(), tea())) == [10]
    assert shifts(read(tea(), breakfast(), tea(), breakfast())) == [10, 10]


def test_the_same_photo_without_a_company_is_found_again_after_another_company_was_added():
    first, second = photo(None), photo(None, "07:00", "12:00", 190)
    form = read(first, second)
    assert shifts(form) == [10, 10]
    again = place(first, form, current=1)
    assert (again["form"], again["current"]) == (form, 0)
    opened = place(first, [form[0], js("BLANK_RECORD")], current=1)
    assert (shifts(opened["form"]), opened["current"]) == ([10, 0], 0)


@pytest.mark.parametrize("on_form, on_photo, companies", [
    ("模擬手搖飲店", "模擬 手搖飲店", 1), ("模擬手搖飲店", "模擬手搖飲店（信義店）", 1),
    ("模擬手搖飲信義店", "模擬手搖飲", 1), ("Mock Tea", "ＭＯＣＫ　ＴＥＡ", 1),
    ("Trà Sữa Mô Phỏng", "TRA SUA MO PHONG", 1), ("模擬手搖飲店", "模擬早餐店", 2),
    ("ร้านกิน", "ร้านกัน", 2), ("茶", "模擬茶店", 2),
])
def test_company_names_match_however_they_are_written(on_form, on_photo, companies):
    first, second = photo(on_form), photo(on_photo, days=["2026-10-19"])
    assert len(read(first, second)) == companies


@pytest.mark.parametrize("worker, companies", [
    ("NGUYEN THI MO", 1), (None, 1), ("TRAN VAN HAI", 2),
    ("阮氏模", 1),  # a schedule may give the same worker's name in Chinese
])
def test_another_workers_photo_is_not_added_to_the_same_company(worker, companies):
    first, second = tea(worker_name="Nguyễn Thị Mô"), tea(worker_name=worker, days=["2026-10-19"])
    assert len(read(first, second)) == companies


def test_a_photo_fills_the_blank_company_on_the_form(sample):
    added = "[recordJob(given.first), nextJob(recordJob(given.first))].map(jobRecord)"
    form = js(added, first=sample | {"worker": sample["worker"] | {"name": "阮氏模擬"}})
    after = place(breakfast(days=["2026-11-02"]), form, current=1)
    assert names(after["form"]) == ["好喝手搖飲三民店（虛構）", "模擬早餐店"]
    assert after["form"][0] == form[0]
    assert after["form"][1]["worker"] == form[0]["worker"]
    # The period came from the other company. The photo has dates of its own.
    assert after["form"][1]["period"] == {"start": "2026-11-02", "end": "2026-11-02"}


def test_a_blank_company_that_is_not_shown_takes_the_other_companys_photo():
    form = js("[given.first, jobRecord(nextJob(recordJob(given.first)))]", first=read(tea())[0])
    after = place(breakfast(), form, current=0)
    assert (after["current"], names(after["form"])) == (1, ["模擬手搖飲店", "模擬早餐店"])


def test_a_photo_replaces_the_example_but_not_an_example_the_worker_changed(sample):
    after = place(breakfast(), [sample], samples=[sample])
    assert after["form"] == read(breakfast())
    changed = sample | {"employment": sample["employment"] | {"agreed_wage": 186}}
    after = place(breakfast(), [changed], samples=[sample])
    assert names(after["form"]) == ["好喝手搖飲三民店（虛構）", "模擬早餐店"]
    assert after["form"][0]["employment"]["agreed_wage"] == 186


def test_the_photo_of_the_example_adds_nothing_to_the_example(sample):
    draft = json.loads((SAMPLES / "schedule_lin_xiaomei.extracted.json").read_text(encoding="utf-8"))
    assert len(draft["shifts"]) == len(sample["shifts"])
    after = place(draft, [sample], samples=[sample])
    assert shifts(after["form"]) == [len(sample["shifts"])]
    assert after["form"][0]["worker"] == sample["worker"] and after["form"][0]["employer"] == sample["employer"]


def test_a_photo_without_a_company_replaces_the_example_only_when_it_lists_something_else(sample):
    listed = sample["shifts"][0]
    again = place(photo(None, listed["start"], listed["end"], days=[listed["date"]]), [sample], samples=[sample])
    assert names(again["form"]) == [sample["employer"]["name"]] and shifts(again["form"]) == [len(sample["shifts"])]
    assert place(photo(None), [sample], samples=[sample])["form"] == read(photo(None))


def test_a_new_company_has_the_pay_period_on_its_own_photo():
    # A monthly wage is only checked over whole months.
    monthly = breakfast(hourly_wage=None, monthly_wage=27000, pay_period_start="2026-10-01", pay_period_end="2026-10-31")
    after = place(monthly, read(tea(days=["2026-09-15", "2026-10-05"])))
    assert after["form"][1]["period"] == {"start": "2026-10-01", "end": "2026-10-31"}


# ---------- a company without a name: shifts at another wage are not added to the ones already listed ----------

@pytest.mark.parametrize("on_form, on_photo, pay", [
    (None, "模擬超商", {"wage": 230}), ("模擬早餐店", None, {"wage": 230}), (None, None, {"wage": 230}),
    ("模擬早餐店", None, {"wage": None, "monthly_wage": 30000})])
def test_shifts_at_another_wage_open_another_company_when_a_name_is_missing(on_form, on_photo, pay):
    first, second = photo(on_form, wage=200, days=DAYS[:5]), photo(on_photo, days=DAYS[5:], **pay)
    form = read(first)
    after = place(second, form)
    assert after["form"] == [form[0], read(second)[0]]
    assert (after["rule"], after["near"], after["current"]) == ("wage", 0, 1)


def test_a_company_opened_for_its_wage_is_joined_when_the_worker_says_it_is_the_same():
    joined = place(photo(None, wage=230, days=DAYS[5:]), read(photo("模擬早餐店", wage=200, days=DAYS[:5])), choice="here")
    assert (names(joined["form"]), shifts(joined["form"])) == (["模擬早餐店"], [10])
    assert joined["changes"] == [{"box": "agreed_wage", "from": "200", "to": "230"}]


def test_a_wage_typed_before_any_shift_gives_way_to_the_photo():
    after = place(photo("模擬超商", wage=230), read(photo(None, wage=200, days=[])))
    assert (after["rule"], shifts(after["form"])) == ("here", [10])
    assert after["changes"] == [{"box": "agreed_wage", "from": "200", "to": "230"}]


@pytest.mark.parametrize("days", [[], DAYS[:5]])
def test_a_photo_without_a_new_shift_stays_with_the_company_shown_whatever_its_wage(days):
    # The wage on a payslip is often not the one agreed on.
    payslip = photo(None, wage=230, days=days, document_type="payslip", gross_pay=11500)
    after = place(payslip, read(photo("模擬早餐店", wage=200)))
    assert (after["rule"], shifts(after["form"])) == ("here", [10])
    assert after["changes"] == [{"box": "agreed_wage", "from": "200", "to": "230"}]


# ---------- when the page cannot tell, the worker can: the photo is placed again from where it was ----------

@pytest.mark.parametrize("first, second", [
    (tea(), breakfast(employer_name=None, hourly_wage=185, days=NOVEMBER_DAYS)),
    (tea(employer_name=None), breakfast(hourly_wage=185, days=NOVEMBER_DAYS)),
    (tea(), breakfast(employer_name=None, hourly_wage=None, days=NOVEMBER_DAYS))])
def test_a_photo_that_could_be_either_joins_the_company_shown_until_the_worker_splits_it(first, second):
    form = read(first)
    joined = place(second, form)
    assert (joined["rule"], shifts(joined["form"])) == ("here", [20])
    split = place(second, form, choice="new")
    assert split["form"] == [form[0], read(second)[0]]
    assert split["current"] == 1


def test_a_photo_of_another_company_can_be_joined_when_the_worker_says_it_is_the_same():
    form = read(tea())
    assert place(breakfast(), form)["rule"] == "new"
    joined = place(breakfast(), form, choice="here")
    assert (names(joined["form"]), shifts(joined["form"])) == (["模擬手搖飲店"], [20])


def test_placing_a_photo_leaves_the_form_it_started_from_alone():
    unchanged = """
      const jobs = given.form.map((record) => recordJob(record)), before = JSON.stringify(jobs);
      for (const choice of [undefined, "here", "new"]) placeDraft(jobs, 0, given.draft, { choice });
      JSON.stringify(jobs) === before"""
    assert js(unchanged, form=read(tea()), draft=breakfast())


@pytest.mark.parametrize("wage", [185, 190])
@pytest.mark.parametrize("named_first", [True, False])
def test_other_hours_on_the_same_days_are_another_company_even_at_the_same_wage(wage, named_first):
    named, unnamed = tea(wage=wage), breakfast(employer_name=None, hourly_wage=wage)
    first, second = (named, unnamed) if named_first else (unnamed, named)
    after = place(second, read(first))
    # The wage is the same, so the page must not name it as the reason.
    assert (after["rule"], after["near"], after["current"]) == ("day", 0, 1)
    assert [short(record) for record in after["form"]] == [50 * (196 - wage)] * 2
    assert shifts(place(second, read(first), choice="here")["form"]) == [20]


def test_a_shift_on_both_sides_makes_them_one_company():
    # Nobody works in two places at once, so one more shift on such a day is a further shift of the same company.
    both = tea(days=[])["shifts"] + tea()["shifts"] + breakfast(days=DAYS[:1])["shifts"]
    after = place(tea(employer_name=None) | {"shifts": both}, read(tea()))
    assert (after["rule"], shifts(after["form"])) == ("here", [11])


@pytest.mark.parametrize(("typed", "printed"), [(("09:00", "18:00"), ("09:00", "18:30")),
                                                (("22:00", "06:00"), ("23:00", "07:00"))])
def test_hours_that_overlap_count_once_when_the_worker_says_it_is_one_company(typed, printed):
    form = read(photo(None, *typed, days=DAYS[:5]))
    after = place(tea(start=printed[0], end=printed[1], days=DAYS[:5]), form)
    assert after["rule"] == "day" and shifts(after["form"]) == [5, 5]
    joined = place(tea(start=printed[0], end=printed[1], days=DAYS[:5]), form, choice="here")
    assert [(shift["date"], shift["start"], shift["end"]) for shift in joined["form"][0]["shifts"]] == [
        (day, *printed) for day in DAYS[:5]]
    assert joined["changes"] == [{"box": "shifts", "count": 5}]


def added(record):
    """The form after the worker pressed the button for one more company."""
    return [record, js("jobRecord(nextJob(recordJob(given.record)))", record=record)]


def test_a_branch_at_another_wage_goes_to_the_company_that_was_just_opened():
    [shop] = read(tea())
    branch = tea(start="07:00", end="12:00", hourly_wage=190)
    after = place(branch, added(shop), current=1)
    assert (after["rule"], after["near"], after["current"]) == ("wage", 0, 1)
    assert [short(record) for record in after["form"]] == [550, 300]
    joined = place(branch, added(shop), current=1, choice="here")
    assert (joined["current"], shifts(joined["form"])) == (0, [20, 0])


def test_a_branch_with_other_hours_goes_to_the_company_that_was_just_opened():
    [shop] = read(tea())
    after = place(tea(start="07:00", end="12:00"), added(shop), current=1)
    assert (after["rule"], after["current"]) == ("day", 1)
    assert [short(record) for record in after["form"]] == [550, 550]


@pytest.mark.parametrize("wage, owed", [(190, [550, 300]), (185, [550, 550])])
def test_a_namesake_that_does_not_fit_joins_until_the_worker_splits_it(wage, owed):
    form, other = read(tea()), tea(start="07:00", end="12:00", hourly_wage=wage)
    joined = place(other, form)
    # With one company on the form, the page offers "another company" for "alike" and nothing for "same".
    assert (joined["rule"], shifts(joined["form"])) == ("alike", [20])
    assert [short(record) for record in place(other, form, choice="new")["form"]] == owed


def test_a_raise_leaves_the_same_company_on_the_form():
    raised = place(tea(days=NOVEMBER_DAYS, hourly_wage=190), read(tea()))
    assert [short(record) for record in raised["form"]] == [2 * 50 * (196 - 190)]


def test_a_photo_that_went_to_its_namesake_can_go_to_the_company_that_was_just_opened():
    [shop] = read(tea())
    later = tea(days=NOVEMBER_DAYS)
    assert (place(later, added(shop), current=1)["rule"], shifts(place(later, added(shop), current=1)["form"])) == (
        "same", [20, 0])
    split = place(later, added(shop), current=1, choice="new")
    assert (split["current"], shifts(split["form"])) == (1, [10, 10])


def test_a_payslip_without_a_company_name_moves_to_the_company_that_the_worker_picks():
    form = read(tea(hourly_wage=200, **OCTOBER), breakfast(hourly_wage=200, gross_pay=10000, **OCTOBER))
    slip = paid(OCTOBER, 9000, employer_name=None, hourly_wage=None)
    first = place(slip, form, current=1)
    assert (first["rule"], first["current"], first["form"][0]) == ("here", 1, form[0])
    moved = place(slip, form, current=1, choice=0)
    assert (moved["rule"], moved["near"], moved["current"]) == ("here", 0, 0)
    # The company that was shown has its own payslip back.
    assert moved["form"][1] == form[1]
    assert [short(record) for record in moved["form"]] == [1000, 0]


def test_a_company_named_by_hand_takes_the_dates_of_its_first_photo():
    [tea_shop] = read(tea(**OCTOBER))
    opened = js("jobRecord({ ...nextJob(recordJob(given.record)), employer_name: '模擬早餐店' })", record=tea_shop)
    monthly = breakfast(hourly_wage=None, monthly_wage=30000, gross_pay=30000, days=NOVEMBER_DAYS, **NOVEMBER)
    after = place(monthly, [tea_shop, opened], current=1)
    assert (after["rule"], after["current"], after["form"][0]) == ("same", 1, tea_shop)
    # With October in the record as well, a month that was never worked would be owed too.
    assert after["form"][1]["period"] == {"start": "2026-11-01", "end": "2026-11-30"}
    assert short(after["form"][1]) == 0


def test_a_company_with_its_own_shifts_keeps_the_dates_it_shares_with_another():
    form = read(tea(**OCTOBER), breakfast(**OCTOBER))
    after = place(breakfast(days=["2026-11-02"]), form, current=1)
    assert after["form"][1]["period"] == {"start": "2026-10-01", "end": "2026-11-02"}


# ---------- a second photo of the same company ----------

def test_a_figure_a_photo_replaces_is_named_with_both_values():
    after = place(tea(wage=200, gross_pay=10000, days=["2026-10-19"], **OCTOBER), read(tea(gross_pay=9250, **OCTOBER)))
    assert after["changes"] == [{"box": "agreed_wage", "from": "185", "to": "200"},
                                {"box": "gross_pay", "from": "9250", "to": "10000"}]
    assert after["form"][0]["employment"]["agreed_wage"] == 200
    assert place(tea(days=["2026-10-19"]), read(tea()))["changes"] == []
    monthly = tea(hourly_wage=None, monthly_wage=27000, days=["2026-10-19"])
    assert place(monthly, read(tea()))["changes"] == [{"box": "pay_basis", "from": "hourly", "to": "monthly"},
                                                      {"box": "agreed_wage", "from": "185", "to": "27000"}]


def test_a_photo_keeps_what_the_form_knows_about_the_company(sample):
    form = [sample | {"employer": sample["employer"] | {"name": "模擬手搖飲店"},
                      "worker": sample["worker"] | {"name": "阮氏模擬"}}]
    after = place(tea(days=["2026-10-19"]), form)
    assert after["form"][0]["employer"] == form[0]["employer"] and after["form"][0]["worker"] == form[0]["worker"]


def test_a_photo_keeps_a_row_the_worker_has_not_finished():
    half = {"date": "2026-10-20", "start": "17:00", "end": "", "break_minutes": ""}
    rows = js("""
      const job = recordJob(given.record);
      placeDraft([{ ...job, rows: [...job.rows, given.half] }], 0, given.draft).jobs[0].rows""",
              record=read(tea())[0], half=half, draft=tea(days=["2026-10-19"]))
    assert half in rows and len(rows) == 12


# ---------- several payslips of one company ----------

OCTOBER = {"pay_period_start": "2026-10-01", "pay_period_end": "2026-10-31"}
NOVEMBER = {"pay_period_start": "2026-11-01", "pay_period_end": "2026-11-30"}
DECEMBER = {"pay_period_start": "2026-12-01", "pay_period_end": "2026-12-31"}


def payslip(dates, gross_pay=10000):
    """A payslip prints the pay and the dates it is for, and seldom the shifts."""
    return tea(wage=200, days=[], document_type="payslip", gross_pay=gross_pay, **dates)


def received(record):
    [slip] = record["payslips"]
    return slip["gross_pay"]


@pytest.mark.parametrize("order", ["work10 pay10 work11 pay11", "work10 work11 pay10 pay11", "pay11 pay10 work11 work10"])
def test_two_months_that_were_paid_in_full_leave_nothing_owed(order):
    photos = {"work10": tea(wage=200), "pay10": payslip(OCTOBER), "pay11": payslip(NOVEMBER),
              "work11": tea(wage=200, days=[f"2026-11-{day:02}" for day in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13)])}
    [record] = read(*(photos[name] for name in order.split()))
    # 50 hours at 200 in each month.
    assert (len(record["shifts"]), received(record)) == (20, 20000)
    assert int(check(record)["claim"]["shortfall"]) == 0


def test_a_payslip_takes_the_place_of_the_one_for_the_same_dates_only():
    [record] = read(payslip(OCTOBER), payslip(NOVEMBER), payslip(NOVEMBER, 9500), payslip(NOVEMBER, 9500))
    assert received(record) == 19500


def test_a_further_payslip_is_named_with_its_own_figure_and_the_sum():
    after = place(payslip(NOVEMBER, 9500), read(payslip(OCTOBER)))
    assert after["changes"] == [{"box": "gross_pay", "from": "10000", "to": "19500", "read": "9500"}]


def test_a_total_takes_a_later_month_on_top_but_not_a_month_that_it_covers():
    period = {"start": "2026-10-01", "end": "2026-11-30"}
    typed = read(tea(wage=200))[0] | {"period": period,
                                      "payslips": [{"period": period, "gross_pay": 19000, "self_reported": True}]}
    later = place(payslip(DECEMBER), [typed])["form"][0]
    assert received(later) == 29000 and later["payslips"][0]["self_reported"] is True
    # November may be in that total already, so the photo's figure is used and both are named.
    within = place(payslip(NOVEMBER), [typed])
    assert within["changes"] == [{"box": "gross_pay", "from": "19000", "to": "10000"}]


@pytest.mark.parametrize(("typed", "total"), [("19000", 29000), ("", 10000)])
def test_what_is_typed_over_the_payslips_replaces_them_all(typed, total):
    [record] = js("""
      const read = (jobs, draft) => placeDraft(jobs, 0, draft).jobs;
      const [job] = given.photos.reduce(read, [recordJob(BLANK_RECORD)]);
      given.later.reduce(read, [{ ...job, gross_pay: given.typed }]).map(jobRecord)""",
                  photos=[payslip(OCTOBER), payslip(NOVEMBER)], typed=typed,
                  later=[tea(wage=200, days=["2026-12-01"]), payslip(DECEMBER)])
    assert received(record) == total


@pytest.mark.parametrize(("first", "second"), [(OCTOBER, {}), ({}, NOVEMBER), ({}, {})])
def test_a_payslip_that_prints_no_dates_never_replaces_another_in_silence(first, second):
    # Many print only the month. Two months often pay the same, so equal figures do not make them one payslip.
    changes = js("""
      let jobs = [recordJob(BLANK_RECORD)], changes;
      for (const photo of given.photos) ({ jobs, changes } = placeDraft(jobs, 0, photo));
      changes""", photos=[tea(wage=200), payslip(first), payslip(second)])
    assert changes == [{"box": "gross_pay", "from": "10000", "to": "10000", "undated": True}]


# ---------- a payslip for dates without a shift ----------

def sent(*drafts, typed=(), later=()):
    """What a check sends for each company after these photos, what is typed over them and the photos read `later`, and
    which payslips stay out of it."""
    return js("""
      const read = (form, draft) => placeDraft(form.jobs, form.current, draft);
      const { jobs, current } = given.drafts.reduce(read, { jobs: [recordJob(BLANK_RECORD)], current: 0 });
      given.later.reduce(read, { jobs: jobs.map((job) => ({ ...job, ...given.typed })), current }).jobs
        .map((job) => checkRecord(job))""", drafts=drafts, typed=dict(typed), later=later)


def paid(dates, gross_pay=9250, **more):
    return tea(days=[], document_type="payslip", gross_pay=gross_pay, **dates, **more)


def short(record):
    return int(check(record)["claim"]["shortfall"])


@pytest.mark.parametrize("order", ["work10 pay10 pay11", "work10 pay11 pay10", "pay11 pay10 work10",
                                   "work10 pay10 pay10 pay11"])
def test_a_payslip_for_dates_without_a_shift_does_not_pay_for_the_other_month(order):
    photos = {"work10": tea(), "pay10": paid(OCTOBER), "pay11": paid(NOVEMBER)}
    [job] = sent(*(photos[name] for name in order.split()))
    assert [slip["period"] for slip in job["left"]] == [{"start": "2026-11-01", "end": "2026-11-30"}]
    assert (received(job["record"]), short(job["record"])) == (9250, 50 * (196 - 185))


def test_a_payslip_that_stayed_out_counts_once_its_shifts_are_there():
    [job] = sent(tea(), paid(OCTOBER), paid(NOVEMBER), tea(days=NOVEMBER_DAYS))
    assert (job["left"], received(job["record"]), short(job["record"])) == ([], 18500, 2 * 50 * (196 - 185))


def test_without_a_payslip_for_the_shifts_the_pay_is_not_known():
    [job] = sent(tea(), paid(NOVEMBER))
    assert len(job["left"]) == 1 and job["record"]["payslips"] == []
    assert short(job["record"]) == short(sent(tea())[0]["record"]) == 50 * (196 - 185)


def test_an_amount_that_the_worker_typed_is_sent_as_it_is():
    [job] = sent(tea(), paid(OCTOBER), paid(NOVEMBER), typed={"gross_pay": "18000"})
    assert (job["left"], received(job["record"])) == ([], 18000)


def test_a_monthly_wage_is_owed_without_shifts_so_every_payslip_counts():
    month = {"hourly_wage": None, "monthly_wage": 30000}
    [job] = sent(tea(**month), paid(OCTOBER, 30000, **month), paid(NOVEMBER, 30000, **month))
    assert (job["left"], received(job["record"]), short(job["record"])) == ([], 60000, 0)


# ---------- shifts for dates without a payslip ----------

@pytest.mark.parametrize("photos, unpaid, shortfall", [
    ([tea(wage=196), tea(wage=196, start="18:00", days=DECEMBER_DAYS), paid(OCTOBER, 9800)],
     [{"start": "2026-12-01", "end": "2026-12-09"}], 28 * 196),
    ([tea(), tea(days=NOVEMBER_DAYS), paid(OCTOBER)],
     [{"start": "2026-11-02", "end": "2026-11-13"}], 50 * (196 - 185) + 50 * 196),
    # The payslip in the middle parts the two ranges.
    ([tea(), tea(days=NOVEMBER_DAYS), tea(start="18:00", days=DECEMBER_DAYS), paid(NOVEMBER)],
     [{"start": "2026-10-05", "end": "2026-10-16"}, {"start": "2026-12-01", "end": "2026-12-09"}],
     50 * 196 + 50 * (196 - 185) + 28 * 196),
])
def test_the_dates_that_have_shifts_but_no_payslip_are_named(photos, unpaid, shortfall):
    [job] = sent(*photos)
    assert (job["unpaid"], short(job["record"])) == (unpaid, shortfall)


def test_the_payslip_for_those_dates_ends_the_note():
    [job] = sent(tea(), tea(days=NOVEMBER_DAYS), paid(OCTOBER), paid(NOVEMBER))
    assert (job["unpaid"], short(job["record"])) == ([], 2 * 50 * (196 - 185))


@pytest.mark.parametrize("photos, typed", [
    ([tea(), tea(days=NOVEMBER_DAYS), paid(OCTOBER)], {"gross_pay": "18000"}),
    ([tea(), tea(days=NOVEMBER_DAYS), paid({})], {}),
    # Without a payslip that counts, the pay is taken to be the agreed wage.
    ([tea(), tea(days=NOVEMBER_DAYS)], {}),
    ([tea(), paid(NOVEMBER)], {}),
])
def test_no_date_is_named_as_unpaid_when_the_payslips_do_not_tell(photos, typed):
    [job] = sent(*photos, typed=typed)
    assert job["unpaid"] == []


def test_a_month_without_a_payslip_is_named_for_a_monthly_wage_too():
    month = {"hourly_wage": None, "monthly_wage": 30000}
    [job] = sent(tea(days=NOVEMBER_DAYS, **month), tea(days=DECEMBER_DAYS, **month, **DECEMBER),
                 paid(NOVEMBER, 30000, **month))
    assert (job["left"], received(job["record"]), short(job["record"])) == ([], 30000, 30000)
    assert job["unpaid"] == [{"start": "2026-12-01", "end": "2026-12-09"}]


def test_neither_example_comes_with_a_note_on_its_payslip():
    samples = [json.loads((SAMPLES / name).read_text(encoding="utf-8"))
               for name in ("lin_xiaomei.json", "lin_xiaomei_new_year.json")]
    jobs = js("given.samples.map((record) => checkRecord(recordJob(record)))", samples=samples)
    assert [short(job.pop("record")) for job in jobs] == [1856, 1678]
    assert jobs == [{"left": [], "unpaid": [], "moved": [], "gaps": []}] * 2


# ---------- the dates on the form moved by hand ----------

LAST_YEAR = {"pay_period_start": "2025-10-01", "pay_period_end": "2025-10-31"}


def dates_typed(dates):
    return {"period_start": dates["pay_period_start"], "period_end": dates["pay_period_end"]}


@pytest.mark.parametrize("pay, shortfall", [("8000", 1800), ("8001", 1799)])
def test_a_payslip_read_with_the_wrong_year_counts_once_the_dates_are_right(pay, shortfall):
    [job] = sent(tea(), paid(LAST_YEAR, 8000), typed=dates_typed(OCTOBER) | {"gross_pay": pay})
    # 50 hours at 196, less what the payslip says.
    assert (job["left"], job["unpaid"], short(job["record"])) == ([], [], shortfall)


def test_a_payslip_with_its_dates_put_right_still_counts_beside_the_next_month():
    [job] = sent(tea(), paid(LAST_YEAR, 8000), typed=dates_typed(OCTOBER),
                 later=[tea(days=NOVEMBER_DAYS), paid(NOVEMBER)])
    assert (job["left"], job["unpaid"], received(job["record"])) == ([], [], 17250)
    assert short(job["record"]) == 1800 + 50 * (196 - 185)


def test_the_dates_printed_on_a_payslip_that_was_moved_are_named():
    # It may as well be the payslip of another month: the shifts of October, the payslip of November alone.
    [job] = sent(tea(), paid(NOVEMBER, 9800), typed=dates_typed(OCTOBER))
    assert job["moved"] == [{"start": "2026-11-01", "end": "2026-11-30"}]
    assert (job["left"], job["unpaid"], short(job["record"])) == ([], [], 0)
    [misread] = sent(tea(), paid(LAST_YEAR, 8000), typed=dates_typed(OCTOBER) | {"gross_pay": "8000"})
    assert (misread["moved"], short(misread["record"])) == ([{"start": "2025-10-01", "end": "2025-10-31"}], 1800)


@pytest.mark.parametrize("photos, typed, shortfall", [
    ([tea(), paid(NOVEMBER, 9800)], {}, 550),
    ([tea(), paid(NOVEMBER, 9800)], dates_typed(OCTOBER) | {"gross_pay": "9250"}, 550),
    ([tea(), paid(LAST_YEAR, 8000)], dates_typed(OCTOBER) | {"gross_pay": "8001"}, 1799),
    ([tea(), paid(OCTOBER), paid(NOVEMBER)], dates_typed(OCTOBER), 550),
    ([tea(), paid(OCTOBER)], {}, 550),
    ([tea(), paid({})], {}, 550),
    ([tea()], {}, 550),
])
def test_a_payslip_that_counts_for_its_own_dates_is_not_named_as_moved(photos, typed, shortfall):
    [job] = sent(*photos, typed=typed)
    assert (job["moved"], short(job["record"])) == ([], shortfall)


FIRST_HALF = {"pay_period_start": "2026-11-01", "pay_period_end": "2026-11-15"}
SECOND_HALF = {"pay_period_start": "2026-11-15", "pay_period_end": "2026-11-30"}


@pytest.mark.parametrize("slips", [
    [(FIRST_HALF, 3200), (SECOND_HALF, 3200)],
    [(SECOND_HALF, 3200), (FIRST_HALF, 3200)],
    [(FIRST_HALF, 3200), (SECOND_HALF, 3200), (FIRST_HALF, 3200)],
    [(FIRST_HALF, 3200), (SECOND_HALF, 3000), (SECOND_HALF, 3200)],
])
def test_two_payslips_that_share_the_day_between_them_both_count(slips):
    days = ["2026-11-02", "2026-11-03", "2026-11-16", "2026-11-17"]
    [job] = sent(tea(wage=200, start="09:00", end="17:00", days=days), *(payslip(*slip) for slip in slips))
    assert (float(received(job["record"])), short(job["record"])) == (6400, 0)


def half_months(split):
    """The dates on two payslips in a row that both print the day `split`."""
    return ({"pay_period_start": "2026-10-01", "pay_period_end": split},
            {"pay_period_start": split, "pay_period_end": "2026-12-01" if split > "2026-10-31" else "2026-10-31"})


@pytest.mark.parametrize("days, left, shortfall", [
    ((2, 5, 6, 7, 8, 9, 12, 13, 14, 15), ["2026-10-15"], 550),
    ((15, 16, 19, 20, 21, 22, 23, 24, 27, 28), ["2026-10-01"], 550),
    ((1, 2, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16, 19, 20, 21, 22, 23, 24, 27, 28), [], 1100),
    ((15,), [], 0),
])
def test_a_shift_on_the_day_two_payslips_share_is_for_the_one_with_other_shifts(days, left, shortfall):
    [job] = sent(tea(days=[f"2026-10-{day:02}" for day in days]), *map(paid, half_months("2026-10-15")))
    assert ([slip["period"]["start"] for slip in job["left"]], short(job["record"])) == (left, shortfall)
    assert float(received(job["record"])) == 9250 * (2 - len(left))


def test_a_shift_on_a_shared_day_keeps_its_pay_when_only_the_payslips_further_away_have_others():
    weeks = [{"pay_period_start": f"2026-10-{day:02}", "pay_period_end": f"2026-10-{day + 7:02}"} for day in (1, 8, 15, 22)]
    [job] = sent(tea(days=["2026-10-05", "2026-10-15", "2026-10-27"]), *(paid(week, 980) for week in weeks))
    assert (job["left"], short(job["record"])) == ([], 0)


def test_a_monthly_payslip_that_shares_only_its_last_day_with_the_form_stays_out():
    month = {"hourly_wage": None, "monthly_wage": 30000}
    october, november = half_months("2026-11-01")
    photos = tea(days=NOVEMBER_DAYS, **month), paid(october, 29000, **month), paid(november, 29000, **month)
    [job] = sent(*photos, typed=dates_typed(NOVEMBER))
    assert [(slip["period"]["start"], slip["outside"]) for slip in job["left"]] == [("2026-10-01", True)]
    assert short(job["record"]) == 1000
    [job] = sent(*photos, typed=dates_typed(october))
    assert ([slip["period"]["start"] for slip in job["left"]], float(received(job["record"]))) == (["2026-11-01"], 29000)


def long_days(days, **more):
    return tea(shifts=[{"date": day, "start": "09:00", "end": "20:00", "break_minutes": 60} for day in days], **more)


THREE_DAYS = ["2026-11-02", "2026-11-03", "2026-11-04"]
REST_OF_NOVEMBER = {"from": "2026-11-01", "to": "2026-11-30", "start": "2026-11-05", "end": "2026-11-30"}


@pytest.mark.parametrize("wage, gross_pay, shortfall", [
    ({"wage": 196}, 31360, 0), ({"wage": 196}, 5000, 1272), ({"wage": None, "monthly_wage": 30000}, 30000, 1000)])
def test_the_dates_that_the_pay_is_for_without_a_shift_are_named(wage, gross_pay, shortfall):
    [job] = sent(long_days(THREE_DAYS, **wage), paid(NOVEMBER, gross_pay, **wage))
    assert (job["gaps"], short(job["record"])) == ([REST_OF_NOVEMBER], shortfall)
    [by_hand] = sent(long_days(THREE_DAYS, **wage), typed=dates_typed(NOVEMBER) | {"gross_pay": str(gross_pay)})
    assert (by_hand["gaps"], short(by_hand["record"])) == ([REST_OF_NOVEMBER], shortfall)


@pytest.mark.parametrize("days, gaps", [
    ((7, 14, 21, 28), []),
    ((1, 8, 15, 22, 29), []),
    ((2, 10, 17, 24), [("2026-11-03", "2026-11-09")]),
])
def test_one_shift_a_week_leaves_no_dates_to_ask_about(days, gaps):
    [job] = sent(long_days([f"2026-11-{day:02}" for day in days], wage=196), paid(NOVEMBER, 31360, wage=196))
    assert [(gap["start"], gap["end"]) for gap in job["gaps"]] == gaps


def test_dates_without_a_shift_are_only_named_where_the_pay_counts():
    rest_of_october = {"from": "2026-10-01", "to": "2026-10-31", "start": "2026-10-17", "end": "2026-10-31"}
    [left_out] = sent(tea(), paid(OCTOBER), paid(NOVEMBER))
    assert ([slip["period"]["start"] for slip in left_out["left"]], left_out["gaps"]) == (["2026-11-01"], [rest_of_october])
    [not_paid] = sent(tea(), tea(days=NOVEMBER_DAYS), paid(OCTOBER))
    assert (not_paid["unpaid"], not_paid["gaps"]) == ([{"start": "2026-11-02", "end": "2026-11-13"}], [rest_of_october])
    [no_payslip] = sent(tea())
    assert no_payslip["gaps"] == []


def test_the_example_moved_to_later_weeks_keeps_its_payslip(sample):
    later = lambda day: str(date.fromisoformat(day) + timedelta(weeks=4))
    moved = sample | {"period": {edge: later(day) for edge, day in sample["period"].items()},
                      "shifts": [shift | {"date": later(shift["date"])} for shift in sample["shifts"]]}
    job = js("checkRecord(recordJob(given.moved))", moved=moved)
    assert (job["left"], job["unpaid"], short(job["record"])) == ([], [], 484)


ACROSS_THE_MONTHS = {"pay_period_start": "2026-10-16", "pay_period_end": "2026-11-15"}


@pytest.mark.parametrize("payslips, typed, left, shortfall", [
    ([(OCTOBER, 29000), (NOVEMBER, 30000)], dates_typed(OCTOBER), ["2026-11-01"], 1000),
    ([(NOVEMBER, 30000), (OCTOBER, 29000)], dates_typed(OCTOBER), ["2026-11-01"], 1000),
    ([(OCTOBER, 29000), (NOVEMBER, 30000), (DECEMBER, 30000)], dates_typed(OCTOBER), ["2026-12-01", "2026-11-01"], 1000),
    # Both months are on the form, or only one of them has a payslip.
    ([(OCTOBER, 30000), (NOVEMBER, 30000)], {}, [], 0),
    ([(OCTOBER, 29000)], {}, [], 1000),
    # A payslip for some of the dates counts, and so does one that prints none.
    ([(ACROSS_THE_MONTHS, 29000)], dates_typed(OCTOBER), [], 1000),
    ([({}, 29000)], dates_typed(OCTOBER), [], 1000),
    ([(OCTOBER, 29000), (NOVEMBER, 30000)], dates_typed(OCTOBER) | {"gross_pay": "29500"}, [], 500),
])
def test_a_monthly_wage_is_compared_with_the_payslips_for_the_dates_on_the_form(payslips, typed, left, shortfall):
    month = {"hourly_wage": None, "monthly_wage": 30000}
    [job] = sent(tea(**month), *(paid(*slip, **month) for slip in payslips), typed=typed)
    assert ([slip["period"]["start"] for slip in job["left"]], job["moved"], short(job["record"])) == (left, [], shortfall)
    assert all(slip["outside"] for slip in job["left"])


def test_a_monthly_payslip_counts_when_the_form_has_none_of_the_dates_that_the_payslips_print():
    month = {"hourly_wage": None, "monthly_wage": 30000}
    [job] = sent(tea(**month), paid(NOVEMBER, 29000, **month), typed=dates_typed(OCTOBER))
    assert (job["left"], job["moved"]) == ([], [{"start": "2026-11-01", "end": "2026-11-30"}])
    assert (received(job["record"]), short(job["record"])) == (29000, 1000)


def test_a_month_that_the_worker_takes_off_the_form_does_not_pay_for_the_other():
    [job] = sent(tea(), paid(OCTOBER), paid(NOVEMBER), typed=dates_typed(OCTOBER))
    assert [(slip["period"]["start"], slip["outside"]) for slip in job["left"]] == [("2026-11-01", False)]
    assert (received(job["record"]), short(job["record"])) == (9250, 50 * (196 - 185))


def test_a_photo_goes_to_the_namesake_that_it_fits_whichever_one_is_shown():
    branch = tea(start="07:00", end="12:00", hourly_wage=190)
    by_wage = place(branch, read(tea()), choice="new")["form"]
    after = place(paid(OCTOBER), by_wage, current=1)
    assert (after["rule"], after["current"]) == ("same", 0)
    assert [short(record) for record in after["form"]] == [550, 300]
    # One wage at both: the hours tell them apart.
    by_hours = place(tea(start="07:00", end="12:00"), read(tea()), choice="new")["form"]
    after = place(tea(gross_pay=9250), by_hours, current=1)
    assert (after["current"], shifts(after["form"])) == (0, [10, 10])
    # A photo that fits neither stays with the one that is shown.
    assert place(paid(OCTOBER, hourly_wage=200), by_wage, current=1)["current"] == 1


# ---------- the dates a company added by hand starts with ----------

def test_the_dates_carried_over_give_way_to_shifts_on_other_dates(sample):
    typed = lambda days, **more: {"rows": [{"date": day, "start": "09:00", "end": "12:00", "break_minutes": "0"}
                                           for day in days]} | more
    companies = [typed(NOVEMBER_DAYS), typed(NOVEMBER_DAYS, pay_basis="monthly"), typed(DAYS), typed([]),
                 # The worker changed the dates, so a shift outside them is a mistake to report.
                 typed(NOVEMBER_DAYS, guessed=False)]
    assert js("given.companies.map((typed) => periodFromShifts({ ...nextJob(recordJob(given.sample)), ...typed }))",
              companies=companies, sample=sample) == [
        {"start": "2026-11-02", "end": "2026-11-13"}, {"start": "2026-11-01", "end": "2026-11-30"}, None, None, None]


def test_the_dates_of_a_photo_are_not_a_guess(sample):
    assert js("""[given.dated, given.undated].map((draft) =>
        addDraft(nextJob(recordJob(given.sample)), draft).guessed)""",
              sample=sample, dated=breakfast(), undated=breakfast(days=[])) == [False, True]


def test_the_dates_carried_over_give_way_to_a_photo_after_the_first_company_got_other_dates():
    [shop] = read(tea(days=NOVEMBER_DAYS))
    month = breakfast(hourly_wage=None, monthly_wage=30000, gross_pay=28000, days=DECEMBER_DAYS, **DECEMBER)
    second = lambda **typed: js("""
      const shop = recordJob(given.shop), added = { ...nextJob(shop), ...given.typed };
      const first = { ...shop, period_start: "2026-11-01", period_end: "2026-11-14" };
      placeDraft([first, added], 0, given.month).jobs.map(jobRecord)[1]""", shop=shop, month=month, typed=typed)
    assert second()["period"] == {"start": "2026-12-01", "end": "2026-12-31"}
    assert short(second()) == 2000
    # The dates that the worker typed stay in the record.
    typed = second(period_start="2026-11-20", period_end="2026-12-31", guessed=False)
    assert typed["period"] == {"start": "2026-11-20", "end": "2026-12-31"}


# ---------- the example button ----------

def test_the_example_opens_over_a_blank_company_or_an_example_but_never_over_what_was_typed(sample):
    changed = sample | {"employment": sample["employment"] | {"agreed_wage": 186}}
    typed = sample | {"employer": {"name": "模擬早餐店"}}
    unnamed = sample | {"employer": {"name": "—"}}
    forms = [([None], 0), ([sample], 0), ([changed], 0), ([typed], 0), ([unnamed], 0), ([typed, typed], 1),
             # An example or a blank company elsewhere on the form is used before another one is added.
             ([sample, typed], 1), ([typed, None], 0)]
    assert js("""given.forms.map(([form, current]) =>
        sampleSpot(form.map((record) => recordJob(record ?? BLANK_RECORD)), current, [given.sample]))""",
              forms=forms, sample=sample) == [0, 0, 0, 1, 1, 2, 0, 1]


# ---------- the page ----------

@pytest.mark.parametrize("language", ["zh-TW", "vi", "id", "th"])
@pytest.mark.parametrize("note", ["ui.jobs.left_out", "ui.jobs.outside", "ui.jobs.unpaid", "ui.jobs.moved",
                                  "ui.jobs.no_shifts"])
def test_what_is_added_counts_after_the_button_that_the_note_names(language, note):
    # Any change on the form takes the result away until the worker checks again.
    strings = client.get(f"/api/i18n/{language}").json()
    assert strings["ui.check"] in strings[note]


def test_the_page_loads_the_companies_before_the_form_that_uses_them():
    page = client.get("/").text
    assert 0 < page.index('src="/static/jobs.js?v=') < page.index('src="/static/app.js?v=')
