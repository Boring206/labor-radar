"""Acceptance check of the form in a real browser: mistakes are named in the worker's language, a half-filled
shift is never dropped in silence, a lost connection leaves the form usable, two companies stay apart, the example
never covers a company the worker typed, and the dates carried over to an added company never block its shifts.

    uv run uvicorn labor_radar.web:app --port 8742
    uv run --with playwright python tools/check_form_flow.py --url http://127.0.0.1:8742/ --chrome <chromium path>
Exit code 0 when every check passes; each failure is printed.
"""
import argparse
import base64
import json
import sys

from playwright.sync_api import sync_playwright


def one_company(browser, url, expect) -> None:
    page = browser.new_page(viewport={"width": 390, "height": 844})
    crashes = []
    page.on("pageerror", lambda e: crashes.append(str(e)))
    page.goto(url)
    page.wait_for_selector("#lang option", state="attached")
    errors = lambda: page.locator("#errors li").all_inner_texts()
    checks = lambda: page.evaluate("fetch('/api/stats').then((r) => r.json()).then((s) => s.checks)")

    def sample() -> None:
        page.evaluate("fillForm(meta.sample)")

    def edit(row: int, name: str, value: str) -> None:
        page.locator("#shift-rows tr").nth(row).locator(f"[name={name}]").fill(value)

    def check(wait: str) -> None:
        page.evaluate("document.querySelector('#check').click()")
        page.wait_for_selector(wait)

    page.evaluate("document.querySelector('#add-shift').click()")
    edit(0, "date", "2026-10-05")
    check("#errors li")
    expect("an empty form names the wage, the period and the half-filled shift", len(errors()) == 3, errors())
    expect("the messages are not the server's English", not any("Input should" in e for e in errors()), errors())

    start = page.evaluate("meta.sample.shifts[0].start")
    for name, value, word in (("end", "", "沒填完"), ("end", start, "下班時間一樣"), ("break_minutes", "900", "休息時間"),
                              ("date", "2026-11-30", "不在紀錄期間")):
        sample()
        edit(0, name, value)
        check("#errors li")
        expect(f"a wrong {name} is reported and no amount is shown",
               len(errors()) == 1 and word in errors()[0] and page.locator("#result").is_hidden(), errors())
    page.locator("#errors button").first.click()
    expect("tapping the message goes to the field", page.evaluate("document.activeElement.name") == "date")

    sample()
    for box in (page.locator("#agreed_wage"), page.locator("#shift-rows [name=break_minutes]").first):
        box.click()
        before, top = box.input_value(), page.evaluate("scrollY")
        page.mouse.wheel(0, 200)
        page.wait_for_timeout(400)
        expect("the mouse wheel scrolls the page and leaves the number it is on",
               box.input_value() == before and page.evaluate("scrollY") > top, (before, box.input_value()))

    first = page.evaluate("readForm().shifts[0]")
    page.evaluate("$('shift-rows').append(shiftRow(readForm().shifts[0]))")
    check("#errors li")
    expect("the same shift twice is reported", len(errors()) == 1 and "重疊" in errors()[0], errors())

    sample()
    page.evaluate("$('add-shift').click()")
    before = checks()
    page.evaluate("for (let i = 0; i < 3; i++) $('check').click()")
    page.wait_for_selector("#result .owed")
    expect("an untouched extra row does not stop the check", "1,856" in page.locator("#result .owed").inner_text())
    expect("the amount says 7 shifts have no break written",
           "有 7 班沒有寫休息時間" in page.locator("#result .hero-amount").inner_text())
    page.wait_for_timeout(300)
    expect("three quick taps are one check", checks() - before == 1, checks() - before)

    page.select_option("#lang", "th")
    page.wait_for_function("document.querySelector('#result .owed-label')?.textContent === strings['ui.result.owed']")
    expect("the result follows the language", "1,856" in page.locator("#result .owed").inner_text())
    expect("so do the shift rows", page.evaluate("$('shift-rows').querySelector('button').textContent === strings['ui.remove']"))
    expect("a translation is not a new check", checks() - before == 1, checks() - before)
    page.select_option("#lang", "zh-TW")
    page.wait_for_function("document.querySelector('#result .owed-label')?.textContent === '估計雇主少給你'")

    page.evaluate(f"applyDraft({{ shifts: [{{ date: '{first['date']}', start: '{first['start']}:00', end: '{first['end']}:00' }}] }})")
    expect("the same photo again adds nothing", page.evaluate("readForm().shifts.length === meta.sample.shifts.length"))

    day = {"date": "2026-10-18", "start": "09:00:00", "end": "12:00:00"}
    line = base64.urlsafe_b64encode(json.dumps({"document_type": "schedule", "shifts": [day]}).encode()).decode()
    raised = page.evaluate("JSON.stringify({ ...meta.sample, employment: { ...meta.sample.employment, agreed_wage: 300 } })")
    page.evaluate("document.querySelector('#json').closest('details').open = true")
    for what, change in (
            ("the other example", lambda: page.click("#sample-new-year")),
            ("a wage typed over", lambda: page.fill("#agreed_wage", "300")),
            ("a shift taken out", lambda: page.locator("#shift-rows button").first.click()),
            ("a photo", lambda: page.evaluate("applyDraft", {"shifts": [day]})),
            ("a LINE link", lambda: page.evaluate("async (text) => { history.replaceState(null, '', `#line=${text}`); await loadLineLink(); }", line)),
            ("the JSON typed over", lambda: page.fill("#json", raised))):
        sample()
        check("#result .owed")
        change()
        expect(f"{what}: the amount from before goes", page.locator("#result").is_hidden())
    page.locator("#json").blur()  # else the box says it changed later on, in the middle of the next check
    page.evaluate("document.querySelector('#json').closest('details').open = false")
    sample()
    check("#result .owed")
    page.locator("#result .checklist input").first.check()
    expect("ticking a line in the report leaves it on the page", page.locator("#result").is_visible())
    page.evaluate("""() => { const send = window.fetch;
        window.fetch = async (...asked) => { const answer = await send(...asked); window.fetch = send;
          $("agreed_wage").value = 300; $("agreed_wage").dispatchEvent(new Event("input", { bubbles: true })); return answer; }; }""")
    check("#errors li, #result .owed")
    page.wait_for_function("!$('check').disabled")
    expect("a wage typed over while the check runs: no amount for the wage from before, and the page says so",
           page.locator("#result").is_hidden() and "資料有改" in "".join(errors()), errors())
    expect("and what was typed stays", page.evaluate("JSON.parse($('json').value).employment.agreed_wage") == 300)

    sample()
    page.evaluate("document.querySelector('#json').closest('details').open = true")
    page.locator("#agreed_wage").fill("300")
    expect("the JSON follows a change in the form", page.evaluate("JSON.parse($('json').value).employment.agreed_wage") == 300)
    expect("and the check uses it", page.evaluate("readForm().employment.agreed_wage") == 300 and not page.evaluate("jsonEdited"))
    for last, amount in (("2026-10-11", ""), ("2026-10-31", ""), ("2026-10-18", "4000")):
        slip = {"gross_pay": 4000, "period": {"start": "2026-10-05", "end": last}}
        page.fill("#json", page.evaluate("(slip) => JSON.stringify({ ...meta.sample, payslips: [slip] })", slip))
        page.locator("#json").press("Tab")
        said = "薪資單的日期" in "".join(errors())
        expect(f"JSON with a payslip up to {last}: the amount is {amount or 'left out, and the page says so'}",
               page.input_value("#gross_pay") == amount and said == (not amount), (page.input_value("#gross_pay"), errors()))
    page.evaluate("document.querySelector('#json').closest('details').open = false")

    sample()
    kept = page.evaluate("[readForm().worker.phone, readForm().employer.representative]")
    page.locator("#worker_name").fill("陳大文")
    page.locator("#employer_name").fill("別家店")
    moved = page.evaluate("[readForm().worker, readForm().employer]")
    expect("the example's phone and address do not follow another name",
           all(kept) and moved == [{"name": "陳大文"}, {"name": "別家店"}], (kept, moved))

    page.evaluate("fillForm({...meta.sample, payslips: [{gross_pay: 1000, period: {}}, {gross_pay: 234, period: {}}]})")
    expect("two payslips go into the form as their sum", page.evaluate("readForm().payslips[0].gross_pay") == 1234)
    for start, end in (("2026-10-01", "2026-10-31"), ("2026-11-01", "2026-11-30")):
        page.evaluate("applyDraft", {"shifts": [], "gross_pay": 10000, "pay_period_start": start, "pay_period_end": end})
    says = page.evaluate("""tr("ui.jobs.added_up", { label: tr("ui.paid_total"), old: 10000, read: 10000, new: 20000 })""")
    expect("and so do two photos of them, and the page says so", page.input_value("#gross_pay") == "20000"
           and says in page.locator("#upload-placed").inner_text(), page.locator("#upload-placed").inner_text())
    page.evaluate("applyDraft", {"shifts": [], "gross_pay": 20000})
    says = page.evaluate("""tr("ui.jobs.undated", { label: tr("ui.paid_total"), old: 20000, new: 20000 })""")
    expect("a payslip that prints no dates is not taken for the same one in silence",
           says in page.locator("#upload-placed").inner_text(), page.locator("#upload-placed").inner_text())

    draft = {"shifts": [{"date": "2026-10-05", "start": "09:00:00", "end": "18:00:00", "break_minutes": None}],
             "unreadable": ["右下角看不清楚", "讀不出這筆班次"], "year_adjusted": False,
             "missed": [{"key": "ui.missed.shift", "date": "10/7", "start": "?", "end": "22:00"}]}
    said = {lang: page.evaluate("""async ([lang, draft]) => { window.lang = lang; const old = strings;
        strings = await (await fetch(`/api/i18n/${lang}`)).json(); const text = draftStatus("", draft); strings = old; return text; }""",
                                [lang, draft]) for lang in ("zh-TW", "vi")}
    expect("a photo without break times says so", "休息" in said["zh-TW"], said)
    expect("a line that could not be read is said in the worker's language",
           "Không đọc được ca" in said["vi"] and "讀不出" not in said["vi"] and "10/7 ?–22:00" in said["vi"], said)

    payload = base64.urlsafe_b64encode(json.dumps({"document_type": "schedule", "shifts": [
        {"date": "2026-10-05", "start": "09:00", "end": "18:00"}], "unreadable": []}).encode()).decode()
    link = browser.new_page(viewport={"width": 390, "height": 844})
    link.route("**/api/draft*", lambda route: route.fulfill(status=503, json={"detail": ["down"]}))
    link.goto(f"{url}#line={payload}")
    link.wait_for_function("$('upload-status').textContent.includes('沒有載入完成')")
    expect("a LINE link stays in the address when the check engine did not load", "#line=" in link.url, link.url)
    link.unroute("**/api/draft*")
    link.reload()
    link.wait_for_function("readForm().shifts.length === 1")
    expect("and a reload reads it", "#line=" not in link.url, link.url)
    link.close()

    page.evaluate("fillForm({...meta.sample, employment: {...meta.sample.employment, domestic_worker: true}})")
    page.evaluate("$('check').click()")
    page.wait_for_function("document.querySelector('#result .owed')?.textContent.includes('1955')")
    expect("a family caregiver sees no counts, no table of amounts and no petition",
           not page.locator("#result .stats, #result-claim, #result-mediation, #result pre.draft").count())

    sample()
    page.route("**/api/check*", lambda route: route.abort())
    check("#errors li")
    expect("a lost connection says so and keeps the form",
           "網路" in errors()[0] and page.evaluate("readForm().shifts.length") > 0, errors())
    page.unroute("**/api/check*")
    check("#result .owed")
    expect("and the next tap works", page.locator("#errors").is_hidden())
    expect("no script error along the way", not crashes, crashes)


# One simulated worker: evenings in a tea shop, mornings in a breakfast shop, both paid less than the 196 of 2026.
DAYS = [f"2026-10-{day:02}" for day in (5, 6, 7, 8, 9, 12, 13, 14, 15, 16)]
TEA = {"name": "模擬手搖飲店", "wage": 185, "start": "17:00", "end": "22:00"}
BREAKFAST = {"name": "模擬早餐店", "wage": 190, "start": "07:00", "end": "12:00"}


def two_companies(browser, url, expect) -> None:
    page = browser.new_page(viewport={"width": 360, "height": 800})
    page.set_default_timeout(60_000)
    crashes = []
    page.on("pageerror", lambda e: crashes.append(str(e)))
    page.goto(url)
    page.wait_for_function("Object.keys(strings).length && meta.sample")
    # Watched inside the page: on the trial site a check never reaches the network.
    page.evaluate("""() => {
        const send = window.fetch;
        let busy = 0;
        Object.assign(window, { asked: [], most: 0, failAt: 0 });
        window.fetch = async (url, ...rest) => {
          if (!String(url).includes("/api/check")) return send(url, ...rest);
          asked.push(String(url));
          most = Math.max(most, ++busy);
          try {
            if (asked.length === failAt) throw new TypeError("down");
            return await send(url, ...rest);
          } finally { busy--; }
        };
    }""")
    typed = lambda: page.evaluate("""[...document.querySelectorAll("input:not([type=file]), select")]
        .filter((box) => !box.closest("#result")).map((box) => (box.type === "checkbox" ? box.checked : box.value))""")
    chips = lambda: page.locator("#job-list button").all_inner_texts()
    now = lambda: page.locator("#job-list [aria-current=true]").inner_text()
    rows = lambda: page.locator("#shift-rows tr").count()
    counted = lambda: page.evaluate("asked.filter((url) => !url.includes('count=false')).length")
    first_chip, second_chip = (page.locator("#job-list button").nth(n) for n in (0, 1))
    tea, breakfast = f"第 1 家：{TEA['name']}", f"第 2 家：{BREAKFAST['name']}"

    def fill(job, **more) -> None:
        for box, value in {**more, "employer_name": job["name"], "agreed_wage": job["wage"], "gross_pay": job["wage"] * 50}.items():
            page.fill(f"#{box}", str(value))
        for day in DAYS:
            page.click("#add-shift")
            row = page.locator("#shift-rows tr").last
            for name, value in (("date", day), ("start", job["start"]), ("end", job["end"])):
                row.locator(f"[name={name}]").fill(value)

    def wait_for_reports(language: str) -> None:
        page.wait_for_function("""(language) => {
            const amounts = [...document.querySelectorAll(".result-job .owed")].map((x) => x.textContent.replace(/\\D/g, ""));
            const labels = [...document.querySelectorAll(".result-job .owed-label")].map((x) => x.textContent);
            return document.documentElement.lang === language && amounts.join() === "550,300"
              && labels.every((text) => text === strings["ui.result.owed"]); }""", arg=language)

    fill(TEA, worker_name="阮氏模擬", city="高雄市", period_start=DAYS[0], period_end="2026-10-18")
    expect("with one company there is no list and nothing to remove",
           chips() == [] and page.locator("#remove-job").is_hidden(), chips())
    first = typed()
    page.click("#add-job")
    begun = page.evaluate("""[document.activeElement.id, ...["worker_name", "city", "period_start", "period_end",
        "employer_name", "agreed_wage", "gross_pay"].map((id) => $(id).value)]""")
    expect("a further company starts at its name, with only the worker, the place and the dates filled in",
           begun == ["employer_name", "阮氏模擬", "高雄市", DAYS[0], "2026-10-18", "", "", ""] and rows() == 0, (begun, rows()))
    fill(BREAKFAST)
    page.click("#add-shift")
    page.locator("#shift-rows tr").last.locator("[name=date]").fill("2026-10-17")
    second = typed()
    first_chip.click()
    expect("the first company is as it was typed", typed() == first and now() == tea, (now(), typed()))
    second_chip.click()
    expect("and so is the second, half-filled shift included", typed() == second and now() == breakfast, (now(), typed()))

    first_chip.click()
    page.click("#check")
    page.wait_for_selector("#errors li")
    said = page.locator("#errors").inner_text()
    expect("a mistake in the other company opens it and names it, and nothing is checked",
           breakfast in said and now() == breakfast and page.locator("#result").is_hidden() and counted() == 0, (now(), said))
    page.locator("#shift-rows tr").last.locator("button").click()
    page.click("#check")
    wait_for_reports("zh-TW")
    overview = page.locator("#result-overview tr").all_inner_texts()[1:]
    expect("the overview gives each company its own amount",
           [("550" in row, "300" in row, tea in row, breakfast in row) for row in overview]
           == [(True, False, True, False), (False, True, False, True)], overview)
    expect("and the two are never added up", "850" not in page.locator("#result").inner_text())
    drafts = page.locator("#result pre.draft").all_inner_texts()
    expect("each company has an application of its own",
           [(TEA["name"] in draft, BREAKFAST["name"] in draft) for draft in drafts] == [(True, False), (False, True)], drafts)
    expect("the disclaimer and the feedback card are there once",
           page.locator("#result .disclaimer").count() == 1 and page.locator("#result .feedback-card").count() <= 1)
    asked = page.evaluate("[asked.length, most]")
    expect("two companies are two requests, one after the other, and one check", (asked, counted()) == ([2, 1], 1), (asked, counted()))
    with page.expect_download() as saved:
        page.locator("#result-2 .result-hero button.primary").click()
    expect("a saved draft is named after its company",
           saved.value.suggested_filename == f"勞資爭議調解申請書草稿_{BREAKFAST['name']}.txt", saved.value.suggested_filename)

    for language in ("vi", "id", "th", "zh-TW"):
        page.select_option("#lang", language)
        wait_for_reports(language)
        names = page.evaluate("(names) => names.map((name, n) => tr('ui.jobs.name', { n: n + 1, name }))",
                              [TEA["name"], BREAKFAST["name"]])
        titles = page.locator(".result-job > h2").all_inner_texts()
        expect(f"{language}: the list and both reports follow the language", chips() == names == titles, (chips(), titles))
        wide = page.evaluate("""() => document.documentElement.scrollWidth <= innerWidth ? "" : [...document.querySelectorAll("body *")]
            .filter((x) => x.getBoundingClientRect().right > innerWidth + 1).slice(0, 3).map((x) => x.outerHTML.slice(0, 120)).join(" | ")
            || String(document.documentElement.scrollWidth)""")
        expect(f"{language}: nothing scrolls sideways at 360 pixels", not wide, wide)
    expect("a translation is not a new check", counted() == 1, counted())
    page.emulate_media(media="print")
    expect("both reports are printed, the second on a new page",
           all(page.locator(f"#result-{n}").is_visible() for n in (1, 2))
           and page.evaluate("getComputedStyle($('result-2')).breakBefore") == "page")
    cut = page.evaluate("[...document.querySelectorAll('#result pre.draft')].map((x) => x.scrollHeight - x.clientHeight)")
    expect("and both applications are printed to the end", cut == [0, 0], cut)
    page.emulate_media(media="screen")

    second_chip.click()
    expect("looking at the other company leaves the result on the page", page.locator("#result").is_visible())
    page.click("#add-job")
    expect("one more company takes it away, because it is not in it", page.locator("#result").is_hidden())
    page.click("#remove-job")

    page.evaluate("failAt = asked.length + 2")
    page.click("#check")
    page.wait_for_selector("#errors li")
    expect("when one company's check is lost there is no half result", page.locator("#result").is_hidden())

    page.click("#remove-job")
    page.locator("#remove-ask button").first.click()
    expect("removing asks first, and no is no", chips() == [tea, breakfast] and page.locator("#remove-ask").is_hidden(), chips())
    page.click("#remove-job")
    page.locator("#remove-ask button").last.click()
    expect("yes removes that company alone", chips() == [] and typed() == first, chips())
    page.click("#add-job")
    page.click("#remove-job")
    expect("a company with nothing in it goes at once", chips() == [] and typed() == first, chips())

    placed = page.locator("#upload-placed")
    for name, reason in ((BREAKFAST["name"], "ui.jobs.placed_new"), (None, "ui.jobs.placed_wage")):
        read = {"document_type": "schedule", "employer_name": name, "hourly_wage": BREAKFAST["wage"], "shifts": [
            {"date": "2026-10-19", "start": "07:00", "end": "12:00", "break_minutes": 0}]}
        page.evaluate("async (text) => { history.replaceState(null, '', `#line=${text}`); await loadLineLink(); }",
                      base64.urlsafe_b64encode(json.dumps(read).encode()).decode().rstrip("="))
        photo = "a photo of another company" if name else "a photo without a company and at another wage"
        says = page.evaluate("([key, company]) => tr(key, { company })", [reason, tea])
        expect(f"{photo} opens another company and says why",
               len(chips()) == 2 and rows() == 1 and says in placed.inner_text(), (chips(), placed.inner_text()))
        placed.locator("button").click()
        expect(f"{photo}: 'the same company' puts it into the first", chips() == [] and rows() == 11, (chips(), rows()))
        placed.locator("button").click()
        expect(f"{photo}: 'another company' takes it out again", len(chips()) == 2 and rows() == 1, (chips(), rows()))
        page.click("#remove-job")
        page.locator("#remove-ask button").last.click()
    expect("no script error with two companies", not crashes, crashes)


def the_example(browser, url, expect) -> None:
    page = browser.new_page(viewport={"width": 1920, "height": 1080})
    page.set_default_timeout(60_000)
    crashes = []
    page.on("pageerror", lambda e: crashes.append(str(e)))
    page.goto(url)
    page.wait_for_function("Object.keys(strings).length && meta.sample")
    example = page.evaluate("meta.sample.employer.name")
    names = lambda: page.evaluate("allJobs().map((job) => job.employer_name)")
    record = lambda n: page.evaluate("(n) => JSON.stringify(jobRecord(allJobs()[n]))", n)
    shown = lambda: page.input_value("#employer_name")

    def owed() -> list:
        page.click("#check")
        page.wait_for_function("!$('check').disabled")
        return [text.strip() for text in page.locator("#result .owed").all_inner_texts()]

    for button, amount in (("#sample", "1,856元"), ("#sample-new-year", "1,678元")):
        page.click("#sample")
        page.fill("#agreed_wage", "200")
        page.click(button)
        got = names(), owed()
        expect(f"{button} replaces an example that was changed", got == ([example], [amount]), got)

    for language in ("vi", "id", "th", "zh-TW"):
        page.select_option("#lang", language)
        page.wait_for_function("""(language) => document.documentElement.lang === language
            && document.querySelector("#result .owed-label").textContent === strings["ui.result.owed"]""", arg=language)
        why = page.locator("#result-mediation .hint").all_inner_texts()
        expect(f"{language}: the page {'has no need to say' if language == 'zh-TW' else 'says'} why the draft is in Chinese",
               len(why) == (language != "zh-TW") and why == page.evaluate("[strings['ui.draft_in_chinese']]")[:len(why)], why)

    page.click("#sample")
    page.click("#add-job")
    page.fill("#employer_name", "虛構早餐店")
    page.fill("#agreed_wage", "190")
    second = record(1)
    page.click("#sample")
    expect("the example leaves the second company as it was typed",
           (names(), record(1), shown()) == ([example, "虛構早餐店"], second, example), (names(), shown()))
    page.fill("#employer_name", "虛構餐廳")
    first = record(0)
    page.click("#sample-new-year")
    expect("the example opens as another company when all of them are the worker's",
           (names(), shown()) == (["虛構餐廳", "虛構早餐店", example], example)
           and [record(0), record(1)] == [first, second], (names(), shown()))

    def second_company(month: int) -> None:
        page.reload()
        page.wait_for_function("Object.keys(strings).length && meta.sample")
        page.click("#sample")
        page.click("#add-job")
        for box, value in (("employer_name", "虛構早餐店"), ("agreed_wage", "180"), ("gross_pay", "5000")):
            page.fill(f"#{box}", value)
        # Eight shifts of 3.5 hours: 28 x 196 - 5000 = 488.
        for day in (5, 6, 7, 8, 12, 13, 14, 15) if month == 10 else (2, 3, 4, 5, 9, 10, 11, 12):
            page.click("#add-shift")
            row = page.locator("#shift-rows tr").last
            for name, value in (("date", f"2026-{month}-{day:02}"), ("start", "07:00"), ("end", "10:30"),
                                ("break_minutes", "0")):
                row.locator(f"[name={name}]").fill(value)

    for month, dates in ((10, "2026-10-05 ~ 2026-10-18"), (11, "2026-11-02 ~ 2026-11-12")):
        second_company(month)
        got = (owed(), " ~ ".join(page.input_value(f"#period_{box}") for box in ("start", "end")),
               page.locator("#result .who").all_inner_texts()[1:])
        expect(f"shifts in month {month} at the added company are checked, and the page names the dates",
               got[:2] == (["1,856元", "488元"], dates) and dates in "".join(got[2]), got)
    second_company(11)
    page.fill("#period_end", "2026-10-31")
    page.click("#check")
    page.wait_for_selector("#errors li")
    errors = page.locator("#errors li").all_inner_texts()
    expect("a shift outside the dates the worker typed is still reported",
           "不在紀錄期間" in errors[0] and page.locator("#result").is_hidden(), errors)
    expect("no script error with the example", not crashes, crashes)


FLOWS = {"one": one_company, "two": two_companies, "example": the_example}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8742/")
    ap.add_argument("--chrome", default=None)
    ap.add_argument("--only", choices=FLOWS, help="run one of the flows, for example against the trial site")
    args = ap.parse_args()
    failed = []

    def expect(what: str, ok: bool, got: object = "") -> None:
        print(f"{'ok  ' if ok else 'FAIL'} {what}" + ("" if ok else f": {got}"))
        if not ok:
            failed.append(what)

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome, headless=True)
        for flow in [args.only] if args.only else FLOWS:
            FLOWS[flow](browser, args.url, expect)
        browser.close()
    print(f"\n{len(failed)} failed" if failed else "\nall passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
