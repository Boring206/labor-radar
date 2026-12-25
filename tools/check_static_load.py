"""Acceptance check: the online trial on a weak connection. A download is cut off, and the page has to say
so and work again once the network is back.

    uv run --with playwright python tools/check_static_load.py --chrome <chromium path>
It builds the site and serves it locally. Python itself comes from the CDN, so the network must be up.
Exit code 0 when every check passes; each failure is printed.
"""
import argparse
import functools
import http.server
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import TimeoutError, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import build_static  # noqa: E402

OWED = "1,856"  # the sample's amount
NOT_LOADED = "檢查程式沒有下載完"  # start of ui.check.not_loaded in zh-TW


def settled(page, selector: str, timeout: int) -> bool:
    try:
        page.wait_for_selector(selector, timeout=timeout)
    except TimeoutError:
        return False
    return True


def engine_cut_off(browser, base: str, check) -> None:
    """The engine's largest file stops coming while the worker waits for the result."""
    page = browser.new_page(viewport={"width": 390, "height": 844})
    held = []
    page.route("**/pyodide.asm.wasm", lambda route: route.continue_() if held else held.append(route))
    page.goto(base)
    page.wait_for_function("document.querySelector('#sample').textContent")
    page.click("#sample")
    page.click("#check")
    for _ in range(300):
        if held:
            break
        page.wait_for_timeout(100)
    held[0].abort("connectionreset")
    said = page.inner_text("#errors") if settled(page, "#errors", 10000) else ""
    check(NOT_LOADED in said, f"engine cut off: the page says the download failed {said!r}")
    check(page.is_enabled("#check"), "engine cut off: the button can be pressed again")
    page.evaluate("document.querySelector('#check').click()")
    owed = page.inner_text("#result .owed") if settled(page, "#result .owed", 60000) else ""
    check(owed.startswith(OWED), f"engine cut off: pressing again downloads it and gives {OWED} {owed!r}")
    page.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chrome", default=None)
    args = parser.parse_args()
    failures: list[str] = []

    def check(ok: bool, what: str) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        site = Path(tmp) / "site"
        build_static.main(site)
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(site))
        http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}/"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=args.chrome)
                engine_cut_off(browser, base, check)
                browser.close()
        finally:
            server.shutdown()
    print("all passed" if not failures else f"{len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
