"""Read and type what a worker does: the big amount has a comma whatever language the phone is set to, the whole
comma, and dark ink on paper, and a date can be typed as eight digits.

    uv run uvicorn labor_radar.web:app --port 8741
    uv run --with playwright python tools/check_readable.py --url http://127.0.0.1:8741/ --chrome <chromium path>
Exit code 1 when anything is wrong.
"""
import argparse
import sys

from playwright.sync_api import sync_playwright

PHONES = {"zh-TW": "zh-TW", "vi": "vi-VN", "id": "id-ID", "th": "th-TH"}
WIDTHS = (1920, 360)
AMOUNTS = "[...document.querySelectorAll('#result .owed, #result .total.big .num')].map((e) => e.textContent.match(/[\\d.,]+/)[0])"
# The amount is painted as the background of its own box, so ink below the box's lower edge is cut off. An empty
# inline-block stands on the baseline.
ROOM = """() => {
  const owed = document.querySelector("#result .owed"), style = getComputedStyle(owed);
  const pen = document.createElement("canvas").getContext("2d");
  pen.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
  const below = pen.measureText(owed.firstChild.data).actualBoundingBoxDescent;
  const foot = document.createElement("span");
  foot.style.display = "inline-block";
  owed.prepend(foot);
  const baseline = foot.getBoundingClientRect().bottom;
  foot.remove();
  return owed.getBoundingClientRect().bottom - baseline - below;
}"""
# A browser prints without backgrounds unless the user asks for them.
FAINT = """() => {
  const faint = [], texts = document.createTreeWalker(document.querySelector("#result"), NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const { data, parentElement } = texts.currentNode;
    if (!data.trim() || !parentElement.checkVisibility() || parentElement.matches(".idx")) continue;
    const [r, g, b, solid = 1] = getComputedStyle(parentElement).webkitTextFillColor.match(/[\\d.]+/g).map(Number);
    if (solid < 1 || r + g + b > 600) faint.push(data);
  }
  return faint;
}"""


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
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 900})
                room = page.evaluate(ROOM)
                expect(f"{lang} at {width}px: the comma is whole", room >= 0, f"{-room:.1f}px cut off")
            page.emulate_media(media="print")
            faint = page.evaluate(FAINT)
            expect(f"{lang} on paper: every word is dark", not faint, faint)
            page.close()

        page = browser.new_page(locale="zh-TW")  # the year is typed first
        page.goto(args.url)
        page.wait_for_function("Object.keys(strings).length && meta.sample")
        page.click("#add-shift")
        for box in ("#period_start", "#period_end", "#shift-rows [name=date]"):
            page.locator(box).first.focus()
            page.keyboard.type("20261102")
            typed = page.locator(box).first.input_value()
            expect(f"{box}: eight digits are a whole date", typed == "2026-11-02", repr(typed))
        browser.close()
    print(f"{failed} failed" if failed else "all passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
