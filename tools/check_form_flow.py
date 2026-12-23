"""Acceptance check of the form in a real browser: mistakes are named in the worker's language, a half-filled
shift is never dropped in silence, and a lost connection leaves the form usable.

    uv run uvicorn labor_radar.web:app --port 8742
    uv run --with playwright python tools/check_form_flow.py --url http://127.0.0.1:8742/ --chrome <chromium path>
Exit code 0 when every check passes; each failure is printed.
"""
import argparse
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
