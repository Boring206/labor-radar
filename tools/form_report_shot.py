"""Take samples/form_report.png again: the result of the first sample in the form, at desktop width. No key needed.

The app must be running:  uv run uvicorn labor_radar.web:app --port 8730
uv run --with playwright python tools/form_report_shot.py --chrome <chromium>
"""

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ABOVE = 30
"""Pixels of page kept above the result, so the card's edge shows."""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8730/")
    parser.add_argument("--chrome", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "samples" / "form_report.png")
    parser.add_argument("--width", type=int, default=1160)
    parser.add_argument("--height", type=int, default=1500)
    args = parser.parse_args()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(args.chrome))
        page = browser.new_page(viewport={"width": args.width, "height": 900}, reduced_motion="reduce")
        page.goto(args.url)
        page.click("#sample")
        page.click("#check")
        page.wait_for_selector("#result-violations")
        page.wait_for_load_state("networkidle")
        page.evaluate("window.scrollTo(0, 0)")
        top = page.locator("#result").bounding_box()["y"] - ABOVE
        page.screenshot(path=args.out, full_page=True,
                        clip={"x": 0, "y": top, "width": args.width, "height": args.height})
        browser.close()


if __name__ == "__main__":
    main()
