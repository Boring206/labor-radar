"""Read the big amount the way a worker sees it: a comma whatever language the phone is set to.

    uv run uvicorn labor_radar.web:app --port 8741
    uv run --with playwright python tools/check_readable.py --url http://127.0.0.1:8741/ --chrome <chromium path>
Exit code 1 when anything is wrong.
"""
import argparse
import sys

from playwright.sync_api import sync_playwright

PHONES = {"zh-TW": "zh-TW", "vi": "vi-VN", "id": "id-ID", "th": "th-TH"}
AMOUNTS = "[...document.querySelectorAll('#result .owed, #result .total.big .num')].map((e) => e.textContent.match(/[\\d.,]+/)[0])"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8741/")
    ap.add_argument("--chrome", default=None)
    args = ap.parse_args()
    failed = 0

    def expect(what: str, ok: bool, seen: object = "") -> None:
        nonlocal failed
        failed += not ok
        print(f"ok   {what}" if ok else f"FAIL {what}: {seen}")

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome, headless=True)
        for lang, phone in PHONES.items():
            page = browser.new_page(locale=phone)
            page.goto(args.url)
            page.wait_for_function("Object.keys(strings).length && meta.sample")
            page.select_option("#lang", lang)
            page.wait_for_function("(lang) => document.documentElement.lang === lang", arg=lang)
            page.click("#sample")
            page.click("#check")
            page.wait_for_selector("#result .owed")
            amounts = page.evaluate(AMOUNTS)
            expect(f"{lang} on a {phone} phone: 1,856 everywhere", amounts == ["1,856"] * 2, amounts)
            page.close()
        browser.close()
    print(f"{failed} failed" if failed else "all passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
