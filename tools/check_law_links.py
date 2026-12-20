"""Acceptance check: in the rendered result every article the text mentions is a link to that article
in the national law database, and each citation opens to show the article's own words.

Starts the app itself on a free port:
    uv run --with playwright python tools/check_law_links.py --chrome <chromium path>
Exit code 0 when every check passes; each failure is printed.
"""
import argparse
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

# Every text node in the result that mentions an article, with the link it sits in (if any).
SCAN = r"""
(root) => {
  const out = [];
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const article = /第\s*(\d+(?:-\d+)?)\s*條/g;
  while (walk.nextNode()) {
    const node = walk.currentNode;
    if (node.parentElement.closest("pre, .disputes, details.law .law-text, .disclaimer, script, style")) continue;
    for (const m of node.textContent.matchAll(article)) {
      const a = node.parentElement.closest("a");
      out.push({ text: node.textContent.trim().slice(0, 60), flno: m[1], href: a ? a.href : null });
    }
  }
  return out;
}
"""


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
    env = dict(os.environ)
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
            page = browser.new_page(viewport={"width": 1366, "height": 900})
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            for button, name in (("#sample", "sample"), ("#sample-new-year", "new-year sample")):
                page.goto(base)
                page.wait_for_selector(button)
                page.wait_for_timeout(500)
                page.click(button)
                page.click("#check")
                page.wait_for_selector("#result .result-hero", timeout=15000)
                mentions = page.evaluate(SCAN, page.locator("#result").element_handle())
                check(len(mentions) >= 5, f"{name}: result mentions articles ({len(mentions)})")
                unlinked = [m for m in mentions if not (m["href"] or "").startswith("https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=")]
                check(not unlinked, f"{name}: every article mention is a law database link {unlinked[:3]}")
                wrong = [m for m in mentions if m["href"] and not re.search(rf"[?&]flno={re.escape(m['flno'])}(&|$)", m["href"])]
                check(not wrong, f"{name}: each link opens the article it names {wrong[:3]}")
                wage = [m for m in mentions if "最低工資法" in m["text"]]
                check(all("pcode=N0030028" in m["href"] for m in wage if m["href"]), f"{name}: 最低工資法 links to N0030028")
                laws = page.locator("#result details.law")
                check(laws.count() >= 3, f"{name}: citations can be opened ({laws.count()})")
                if laws.count():
                    first = laws.first
                    first.locator("summary").click()
                    body = first.locator(".law-text").inner_text()
                    check(len(body) > 15, f"{name}: an opened citation shows the article text")
                    check(first.locator("a[href^='https://law.moj.gov.tw/']").count() >= 1, f"{name}: opened citation links to the database")
                    check("民國" in first.inner_text(), f"{name}: opened citation shows the database date")
            gazette = page.locator("#result a[href^='https://gazette.nat.gov.tw/']")
            check(gazette.count() >= 1, "new-year sample: minimum wage links its 2027 announcement")
            check(not errors, f"no console errors {errors}")
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)
    print("PASS" if not failures else f"{len(failures)} FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
