"""Acceptance check of the form in a real browser: mistakes are named in the worker's language, a half-filled
shift is never dropped in silence, and a lost connection leaves the form usable.

    uv run uvicorn labor_radar.web:app --port 8742
    uv run --with playwright python tools/check_form_flow.py --url http://127.0.0.1:8742/ --chrome <chromium path>
Exit code 0 when every check passes; each failure is printed.
"""
import argparse
import base64
import json
import sys

from playwright.sync_api import sync_playwright


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8742/")
    ap.add_argument("--chrome", default=None)
    args = ap.parse_args()
    failed = []

    def expect(what: str, ok: bool, got: object = "") -> None:
        print(f"{'ok  ' if ok else 'FAIL'} {what}" + ("" if ok else f": {got}"))
        if not ok:
            failed.append(what)

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome, headless=True)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        crashes = []
        page.on("pageerror", lambda e: crashes.append(str(e)))
        page.goto(args.url)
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

        for name, value, word in (("end", "", "沒填完"), ("break_minutes", "900", "休息時間"),
                                  ("date", "2026-11-30", "不在紀錄期間")):
            sample()
            edit(0, name, value)
            check("#errors li")
            expect(f"a wrong {name} is reported and no amount is shown",
                   len(errors()) == 1 and word in errors()[0] and page.locator("#result").is_hidden(), errors())
        page.locator("#errors button").first.click()
        expect("tapping the message goes to the field", page.evaluate("document.activeElement.name") == "date")

        sample()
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

        sample()
        page.evaluate("document.querySelector('#json').closest('details').open = true")
        page.locator("#agreed_wage").fill("300")
        expect("the JSON follows a change in the form", page.evaluate("JSON.parse($('json').value).employment.agreed_wage") == 300)
        expect("and the check uses it", page.evaluate("readForm().employment.agreed_wage") == 300 and not page.evaluate("jsonEdited"))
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
        link.goto(f"{args.url}#line={payload}")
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
        browser.close()
    print(f"\n{len(failed)} failed" if failed else "\nall passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
