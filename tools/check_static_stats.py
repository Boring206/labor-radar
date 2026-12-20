"""Acceptance check: the online trial counts checks and feedback through a counter address, and
sends nothing else. A stand-in counter on localhost plays the Apps Script web app.

    uv run --with playwright python tools/check_static_stats.py --chrome <chromium path>
Exit code 0 when every check passes; each failure is printed.
"""
import argparse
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

UNDERSTOOD = ("clear", "partly", "unclear")
STUCK = ("hours", "wage", "holiday", "result", "next_step", "none")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Counter(http.server.BaseHTTPRequestHandler):
    """Answers like stats.gs: GET gives the counts, POST takes one event as text/plain JSON."""
    posts: list[str] = []
    counts = {"checks": 0, "feedback": dict.fromkeys(UNDERSTOOD, 0), "stuck": dict.fromkeys(STUCK, 0), "since": "2026-12-21"}

    def log_message(self, *args):
        pass

    def _send(self, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(Counter.counts)

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        Counter.posts.append(body)
        event = json.loads(body)
        if event.get("event") == "check":
            Counter.counts["checks"] += 1
        elif event.get("event") == "feedback":
            Counter.counts["feedback"][event["understood"]] += 1
        self._send({"ok": True})


def serve(handler, port: int) -> http.server.ThreadingHTTPServer:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chrome", default=None)
    args = parser.parse_args()
    failures: list[str] = []

    def check(ok: bool, what: str) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            failures.append(what)

    counter_port, site_port = free_port(), free_port()
    counter = serve(Counter, counter_port)
    with tempfile.TemporaryDirectory() as tmp:
        site = Path(tmp) / "site"
        build_static.main(site, stats_url=f"http://127.0.0.1:{counter_port}/exec", line_oa="https://lin.ee/test-oa")
        files = serve(functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(site)), site_port)
        base = f"http://127.0.0.1:{site_port}/"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=args.chrome)
                page = browser.new_page(viewport={"width": 1366, "height": 900})
                errors: list[str] = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                page.goto(base)
                page.wait_for_selector("#stats-count:not([hidden])", timeout=15000)
                check("已有 0 次" in page.locator("#stats-count").inner_text(), "footer shows the counter's count before any check")

                page.click("#sample")
                page.click("#check")
                page.wait_for_selector("#result .result-hero", timeout=60000)
                page.wait_for_function("() => true", timeout=1000)
                for _ in range(50):
                    if Counter.posts:
                        break
                    page.wait_for_timeout(100)
                check([json.loads(b) for b in Counter.posts] == [{"event": "check"}], f"one check is counted and nothing else is sent {Counter.posts}")
                record = json.dumps(Counter.posts, ensure_ascii=False)
                check(all(s not in record for s in ("林小美", "好喝手搖飲", "1856", "17:00")), "no record data reaches the counter")

                card = page.locator("#result .feedback-card")
                check(card.count() == 1, "result offers the feedback card")
                card.locator("button.chip").first.click()
                card.locator("button.primary").click()
                page.wait_for_selector("#result .feedback-thanks", timeout=5000)
                for _ in range(50):
                    if len(Counter.posts) >= 2:
                        break
                    page.wait_for_timeout(100)
                check(len(Counter.posts) == 2 and json.loads(Counter.posts[1]) == {"event": "feedback", "understood": "clear"},
                      f"feedback is counted as one event {Counter.posts[1:]}")

                page.reload()
                page.wait_for_selector("#stats-count:not([hidden])", timeout=15000)
                check("已有 1 次" in page.locator("#stats-count").inner_text(), "footer shows the new count after a reload")
                check(not errors, f"no console errors {errors}")
                browser.close()
        finally:
            files.shutdown()
            counter.shutdown()
    print("PASS" if not failures else f"{len(failures)} FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
