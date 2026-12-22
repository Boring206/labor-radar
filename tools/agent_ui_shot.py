"""Walk the AI 助理 tab from the greeting to the report in a headless browser and save screenshots.

The app must be running with GEMINI_API_KEY set:  uv run uvicorn labor_radar.web:app --port 8730
uv run --with playwright python tools/agent_ui_shot.py --chrome ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome
Each run calls Gemini about six times. It stops with an error when the flow does not reach the known result.
"""

import argparse
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OPENING = "我在手搖飲店打工，時薪 185。老闆每週自己排班，我上的時段不固定。"
OPTIONS = ("受僱員工", "沒有")
TURN_TIMEOUT_MS = 120_000


def wait_for_reply(page: Page) -> None:
    page.wait_for_selector(".bubble.pending", state="attached")
    page.wait_for_selector(".bubble.pending", state="detached", timeout=TURN_TIMEOUT_MS)


def answer_questions(page: Page) -> None:
    for _ in range(6):
        if not page.locator(".options").count():
            return
        known = [page.locator(".options button", has_text=text).first for text in OPTIONS]
        next((o for o in known if o.count()), page.locator(".options .skip")).click()
        wait_for_reply(page)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8730/?mode=agent")
    parser.add_argument("--chrome", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "samples")
    parser.add_argument("--width", type=int, default=1320)
    parser.add_argument("--height", type=int, default=900)
    args = parser.parse_args()

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(args.chrome), headless=True)
        page = browser.new_page(viewport={"width": args.width, "height": args.height})
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def shot(name: str, **options: bool) -> None:
            page.locator(".agent-head").evaluate("e => window.scrollTo({ top: e.offsetTop - 90, behavior: 'instant' })")
            page.wait_for_timeout(2600)  # the highlight on new facts has faded by then
            page.screenshot(path=str(args.out / f"{name}.png"), **options)

        page.goto(args.url)
        page.wait_for_selector(".starters")
        shot("agent_ui_start")
        page.set_input_files("#chat-file", str(ROOT / "samples" / "schedule_lin_xiaomei.jpg"))
        page.fill("#chat-input", OPENING)
        page.click("#chat-send")
        wait_for_reply(page)
        shot("agent_ui_clarify")
        answer_questions(page)
        page.wait_for_selector("#confirm")
        page.fill("#chat-input", "薪資單上的應發金額是 8140 元")
        page.click("#chat-send")
        wait_for_reply(page)
        answer_questions(page)
        page.wait_for_selector("#confirm")
        assert "8 個班次" in page.locator(".recap").inner_text()
        shot("agent_ui")
        page.click("#confirm")
        page.wait_for_selector(".next .owed", timeout=TURN_TIMEOUT_MS)
        assert "1,856" in page.locator(".next .owed").inner_text()
        shot("agent_ui_result")
        page.click(".next .actions .primary")
        page.wait_for_selector("#agent-result .finding")
        shot("agent_ui_report", full_page=True)
        browser.close()
        assert not errors, errors


if __name__ == "__main__":
    main()
