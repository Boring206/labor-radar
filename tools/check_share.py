"""Acceptance check for the LINE share link, the LINE Official Account button and ?sample= links.

Starts the app itself on a free port, so nothing needs to be running:
    uv run --with playwright python tools/check_share.py --chrome <chromium path>
Exit code 0 when every check passes; each failure is printed.
"""
import argparse
import os
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request

from playwright.sync_api import sync_playwright

OA = "https://lin.ee/test-oa"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chrome", default=None)
    args = parser.parse_args()
    port = free_port()
    base = f"http://127.0.0.1:{port}/"
    env = os.environ | {"LABOR_RADAR_LINE_OA": OA}
    env.pop("GEMINI_API_KEY", None)
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "labor_radar.web:app", "--port", str(port)], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    failures: list[str] = []

    def check(ok: bool, what: str) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            failures.append(what)

    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base + "api/meta", timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=args.chrome)
            for width, height in ((1366, 900), (375, 812)):
                page = browser.new_page(viewport={"width": width, "height": height})
                errors: list[str] = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

                page.goto(base)
                page.wait_for_selector("#stats-count", state="attached")
                page.wait_for_timeout(800)
                check(page.locator("#result").is_hidden(), f"{width}: plain address shows no result")
                oa = page.locator("a.line-oa")
                check(oa.count() >= 1 and oa.first.get_attribute("href") == OA, f"{width}: LINE account button links to {OA}")
                check(oa.count() >= 1 and oa.first.is_visible(), f"{width}: LINE account button is visible")

                for sample, owed in (("new-year", "1,678"), ("default", "1,856")):
                    page.goto(f"{base}?sample={sample}")
                    page.wait_for_selector("#result .result-hero", timeout=15000)
                    hero = page.locator("#result .result-hero").inner_text()
                    check(owed in hero, f"{width}: ?sample={sample} runs the check and shows {owed}")
                    share = page.locator("#result a.share-line")
                    href = share.first.get_attribute("href") if share.count() else ""
                    check(href.startswith("https://line.me/R/share?text="), f"{width}: result offers a LINE share link")
                    text = urllib.parse.unquote(href.split("text=", 1)[-1]) if href else ""
                    check(base in text, f"{width}: share text carries the page address")
                    check("?sample" not in text, f"{width}: share text carries the address without ?sample")
                    check(all(leak not in text for leak in ("林小美", owed, "好喝手搖飲", "三民")),
                          f"{width}: share text carries no name, employer or amount")
                    check(share.count() >= 1 and share.first.is_visible(), f"{width}: share link is visible")
                    wide = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                    check(wide <= 1, f"{width}: page does not scroll sideways (overflow {wide}px)")

                page.goto(f"{base}?sample=nonsense")
                page.wait_for_timeout(1500)
                check(page.locator("#result").is_hidden(), f"{width}: unknown ?sample shows no result")
                check(not errors, f"{width}: no console errors {errors}")
                page.close()
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)
    print("PASS" if not failures else f"{len(failures)} FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
