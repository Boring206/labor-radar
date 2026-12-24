"""Problems found when six made-up workers used the whole tool before the finals (2026-12-25). Each test is one
result a worker would have read wrongly."""

import json
import re

import pytest
from conftest import agent_case, make, run
from fastapi.testclient import TestClient

from labor_radar import paperwork, report
from labor_radar.agent.llm import ScriptedLLM, Step
from labor_radar.agent.loop import run_turn
from labor_radar.i18n import CATALOGS
from labor_radar.web import app

MONTH = [f"2026-10-{d:02}" for d in range(1, 32)]
CAREGIVER = make([(d, "07:00", "21:00", 60) for d in MONTH], MONTH[0], MONTH[-1],
                 pay_basis="monthly", wage=20000, payslip=20000, domestic_worker=True)


# ---------- a family caregiver is outside the Labor Standards Act: nothing was checked ----------

@pytest.mark.parametrize("lang", CATALOGS)
def test_a_family_caregiver_is_told_nothing_was_checked_instead_of_paid_enough(lang):
    view = report.render(run(CAREGIVER), lang)
    page = report.to_markdown(view)
    message = CATALOGS[lang]["claim.domestic_worker"]
    assert CATALOGS[lang]["claim.settled"] not in page and "20,000" not in page
    assert "1955" in message and message in page
    assert view["claim"] == {"complete": False, "message": message} and view["summary"] == [message]


def test_no_mediation_petition_is_written_for_a_family_caregiver():
    assessment = run(CAREGIVER)
    assert paperwork.mediation_draft(assessment) is None
    view = report.render(assessment)
    assert view["mediation_draft"] is None and "調解申請書" not in report.to_markdown(view)


def test_the_assistant_tells_a_family_caregiver_the_same():
    llm = ScriptedLLM([Step.calling(("run_check", {})), Step.calling(("draft_mediation", {})), Step.saying("請打 1955。")])
    case = agent_case(CAREGIVER).model_copy(update={"confirmed": True})
    result = run_turn(case, "幫我檢查，再幫我寫申請書", llm, "zh-TW")
    sent = json.dumps([r.contents for r in llm.requests], ensure_ascii=False)
    assert result.report_view["claim"]["message"] == CATALOGS["zh-TW"]["claim.domestic_worker"]
    assert CATALOGS["zh-TW"]["claim.domestic_worker"] in sent and "調解申請書（草稿）" not in sent


# ---------- shifts of two employers in one form make a shortfall that does not exist ----------

@pytest.mark.parametrize("lang, words", [("zh-TW", "一次只填一家公司的班表"), ("vi", "một công ty"),
                                         ("id", "satu perusahaan"), ("th", "บริษัทเดียว")])
def test_the_shift_step_asks_for_one_company_at_a_time(lang, words):
    page = TestClient(app).get("/").text
    step = page[page.index('id="shifts-card"'):page.index('id="check"')]
    hints = [CATALOGS[lang][key] for key in re.findall(r'class="hint" data-i18n="([^"]+)"', step)]
    assert words in " ".join(hints)
