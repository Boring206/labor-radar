"""Acceptance check: the link the LINE bot replies with opens the online trial with the photo's schedule
already in the form, waiting for the worker to confirm it; one tap on the check button gives the result.

    uv run --with playwright python tools/check_line_link.py --chrome <chromium path> [--url <deployed site>]
Without --url it builds the site and serves it locally. With --url it checks a deployed copy and
blocks the usage counter, so a check run is not counted as a worker's check.
Exit code 0 when every check passes; each failure is printed.
"""
import argparse
import base64
import functools
import http.server
import json
import socket
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import build_static  # noqa: E402

MODEL_TEXT = json.dumps({
    "document_type": "schedule", "worker_name": "王小明", "employer_name": "虛構咖啡",
    "shifts": [{"date": "12-30", "start": "18:00", "end": "23:00"},
               {"date": "12-31", "start": "20:00", "end": "02:00", "break_minutes": 30},
               {"date": "01-01", "start": "10:00", "end": "16:00"},
               {"date": "01-0?", "start": "10:00", "end": "16:00"}],
    "hourly_wage": 196, "unreadable": ["右下角被手指擋住"],
}, ensure_ascii=False)
PAYSLIP_TEXT = json.dumps({
    "document_type": "payslip", "worker_name": "王小明", "employer_name": "虛構便利商店", "shifts": [],
    "hourly_wage": 183, "gross_pay": 3020, "pay_period_start": "113/10/01", "pay_period_end": "113/10/31",
    "unreadable": [],
}, ensure_ascii=False)
LOADED = "已帶入你在 LINE 傳的照片內容"  # start of ui.line.loaded in zh-TW
NO_TIMES = "沒有每天的上班時間"  # part of ui.upload.no_shifts in zh-TW
NO_SHIFTS = "還沒有任何一筆上班紀錄"  # start of ui.check.no_shifts in zh-TW
BROKEN = "讀不出內容"  # part of ui.line.bad_link in zh-TW


def fragment(text: str, padded: bool) -> str:
    """As Apps Script's Utilities.base64EncodeWebSafe writes it (padded), or with the padding cut."""
    data = base64.urlsafe_b64encode(text.encode("utf-8")).decode()
    return data if padded else data.rstrip("=")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def open_page(browser, width: int):
    page = browser.new_page(viewport={"width": width, "height": 860})
    page.route("https://script.google.com/**", lambda route: route.fulfill(
        json={"checks": 0, "feedback": 0}, headers={"Access-Control-Allow-Origin": "*"}))
    return page


def run(base: str, chrome: str | None, check) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chrome)
        for width, padded in ((375, True), (1366, False)):
            tag = f"{width}{'' if padded else ', unpadded'}"
            page = open_page(browser, width)
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.goto(base + "#line=" + fragment(MODEL_TEXT, padded))
            try:
                page.wait_for_function("document.querySelectorAll('#shift-rows tr').length >= 3", timeout=60000)
            except Exception:
                pass
            dates = page.eval_on_selector_all("#shift-rows [name=date]", "els => els.map(e => e.value)")
            check([d[5:] for d in dates] == ["12-30", "12-31", "01-01"], f"{tag}: the three readable shifts are in the form {dates}")
            check(len(dates) == 3 and int(dates[2][:4]) == int(dates[1][:4]) + 1, f"{tag}: 1/1 falls in the year after 12/31")
            check(page.input_value("#agreed_wage") == "196", f"{tag}: the hourly wage is filled in")
            check(page.input_value("#employer_name") == "虛構咖啡", f"{tag}: the employer is filled in")
            status = page.inner_text("#upload-status")
            check(LOADED in status, f"{tag}: the status says the schedule came from LINE ({status!r})")
            check("右下角被手指擋住" in status and "01-0?" in status, f"{tag}: the status lists what could not be read")
            check(page.evaluate("location.hash") == "", f"{tag}: the schedule is taken out of the address")
            check(page.locator("#result .result-hero").count() == 0, f"{tag}: no result before the worker confirms")
            overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check(overflow <= 0, f"{tag}: page does not scroll sideways ({overflow}px)")
            page.click("#check")
            try:
                page.wait_for_selector("#result .result-hero", timeout=60000)
            except Exception:
                pass
            check("最低工資" in page.inner_text("#result"), f"{tag}: the check finds the 1/1 minimum wage gap")
            page.evaluate("document.querySelector('#shift-rows').replaceChildren()")
            page.click("#check")
            check(page.is_hidden("#result") and NO_SHIFTS in page.inner_text("#errors"),
                  f"{tag}: after the shifts are removed, a refused check hides the earlier result")
            check(errors == [], f"{tag}: no console errors {errors}")
            page.close()

        # A payslip link opened in a tab that already shows a schedule (a desktop browser reuses the tab):
        # the payslip replaces the schedule, as on a fresh page, and a check with no shifts is refused.
        page = open_page(browser, 375)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + "#line=" + fragment(MODEL_TEXT, True))
        try:
            page.wait_for_function("document.querySelectorAll('#shift-rows tr').length >= 3", timeout=60000)
            page.evaluate("h => { location.hash = h; }", "#line=" + fragment(PAYSLIP_TEXT, True))
            page.wait_for_function("document.querySelector('#agreed_wage').value === '183'", timeout=60000)
        except Exception:
            pass
        check(page.locator("#shift-rows tr").count() == 0, "second link: the earlier schedule is gone")
        check(page.input_value("#employer_name") == "虛構便利商店", "second link: the payslip's employer is filled in")
        check(page.input_value("#period_start") == "2024-10-01" and page.input_value("#period_end") == "2024-10-31",
              f"second link: the ROC pay period becomes 2024-10 ({page.input_value('#period_start')}..{page.input_value('#period_end')})")
        status = page.inner_text("#upload-status")
        check(NO_TIMES in status, f"second link: the status says the photo has no daily times ({status!r})")
        page.click("#check")
        try:
            page.wait_for_selector("#errors:not([hidden])", timeout=10000)
        except Exception:
            pass
        check(NO_SHIFTS in page.inner_text("#errors"), "no shifts: the check is refused with a reason")
        check(page.locator("#result .result-hero").count() == 0, "no shifts: no result is shown")
        check(errors == [], f"second link: no page errors {errors}")
        page.close()

        page = open_page(browser, 375)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + "#line=%%%not-base64")
        try:
            page.wait_for_function(f"document.querySelector('#upload-status').textContent.includes('{BROKEN}')", timeout=30000)
        except Exception:
            pass
        check(page.locator("#shift-rows tr").count() == 0, "broken link: nothing is added to the form")
        check(BROKEN in page.inner_text("#upload-status"), "broken link: the status tells the worker to resend in LINE")
        check(errors == [], f"broken link: no page errors {errors}")
        browser.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chrome", default=None)
    parser.add_argument("--url", default=None, help="check this deployed site instead of a local build")
    args = parser.parse_args()
    failures: list[str] = []

    def check(ok: bool, what: str) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            failures.append(what)

    if args.url:
        run(args.url, args.chrome, check)
    else:
        port = free_port()
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            build_static.main(site, line_oa="https://lin.ee/test-oa")
            handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(site))
            handler.log_message = lambda *a: None
            server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                run(f"http://127.0.0.1:{port}/", args.chrome, check)
            finally:
                server.shutdown()
    print("PASS" if not failures else f"FAILED {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
