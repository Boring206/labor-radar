"""The HTTP surface, and the vision boundary with Gemini replaced by a canned reply."""

import inspect
import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from labor_radar import extraction, web
from labor_radar.web import app

client = TestClient(app)
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def test_check_returns_the_localized_report(sample):
    response = client.post("/api/check?lang=zh-TW", json=sample)
    assert response.status_code == 200
    body = response.json()
    assert [v["rule_id"] for v in body["violations"]] == ["minimum_wage", "rest_break", "holiday_pay"]
    assert body["disclaimer"].startswith("本工具提供的是法律資訊，不是法律意見")


def test_check_rejects_bad_input_with_the_reasons(sample):
    response = client.post("/api/check", json=sample | {"period": {"start": "2026-10-18", "end": "2026-10-05"}})
    assert response.status_code == 422
    assert any("period" in problem for problem in response.json()["detail"])


@pytest.mark.parametrize("day", ["9999-12-31", "0001-01-01"])
def test_a_date_the_calendar_cannot_handle_is_a_422_not_a_crash(sample, day):
    record = sample | {"period": {"start": day, "end": day}, "payslips": [],
                       "shifts": [{"date": day, "start": "22:00", "end": "02:00"}]}
    response = client.post("/api/check", json=record)
    assert response.status_code == 422
    assert any("date" in problem for problem in response.json()["detail"])


def test_draft_languages_are_flagged(sample):
    body = client.post("/api/check?lang=vi", json=sample).json()
    assert body["draft_translation"] is True and body["draft_banner"]


def test_extract_without_a_key_is_unavailable(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    response = client.post("/api/extract", files={"file": ("a.png", PNG, "image/png")})
    assert response.status_code == 503


def _fake_gemini(monkeypatch, reply: dict):
    sent = {}

    def post(url, **kwargs):
        sent.update(url=url, body=kwargs["json"])
        payload = {"candidates": [{"content": {"parts": [{"text": json.dumps(reply)}]}}]}
        return httpx.Response(200, json=payload, request=httpx.Request("POST", url))

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(extraction.httpx, "post", post)
    return sent


def test_extract_sends_the_schema_and_returns_typed_shifts(monkeypatch):
    sent = _fake_gemini(monkeypatch, {
        "document_type": "schedule", "shifts": [{"date": "2026-10-07", "start": "17:00", "end": "23:00"}],
        "hourly_wage": 185, "unreadable": ["10/9 那格被手指擋住"],
    })
    response = client.post("/api/extract", files={"file": ("a.png", PNG, "image/png")})
    assert response.status_code == 200
    assert response.json()["shifts"] == [{"date": "2026-10-07", "start": "17:00:00", "end": "23:00:00", "break_minutes": None}]
    config = sent["body"]["generationConfig"]
    assert config["responseMimeType"] == "application/json" and config["responseSchema"] == extraction.RESPONSE_SCHEMA


def test_extract_keeps_the_shifts_that_read_and_lists_the_ones_that_do_not(monkeypatch):
    _fake_gemini(monkeypatch, {"document_type": "schedule", "unreadable": [], "pay_period_start": "10/5", "shifts": [
        {"date": "10/7", "start": "17:00", "end": "23:00"},
        {"date": "十月八日", "start": "17:00", "end": "23:00"},
        {"date": "2026-10-09", "start": "25:00", "end": "23:00"},
    ]})
    body = client.post("/api/extract", files={"file": ("a.png", PNG, "image/png")}).json()
    assert [s["date"][5:] for s in body["shifts"]] == ["10-07"]
    assert body["pay_period_start"][5:] == "10-05"
    assert "十月八日" in body["unreadable"][0] and "25:00" in body["unreadable"][1]


def test_extract_refuses_output_that_is_not_a_draft(monkeypatch):
    _fake_gemini(monkeypatch, {"shifts": [], "unreadable": []})
    response = client.post("/api/extract", files={"file": ("a.png", PNG, "image/png")})
    assert response.status_code == 502


def test_extract_refuses_files_it_should_not_send(monkeypatch):
    _fake_gemini(monkeypatch, {"document_type": "other", "shifts": [], "unreadable": []})
    response = client.post("/api/extract", files={"file": ("a.txt", b"hello", "text/plain")})
    assert response.status_code == 415


def test_sample_record_is_served_for_the_demo():
    meta = client.get("/api/meta").json()
    assert meta["sample"]["worker"]["name"] == "林小美"
    assert meta["sample_new_year"]["period"] == {"start": "2026-12-28", "end": "2027-01-10"}
    assert {l["code"] for l in meta["languages"]} >= {"zh-TW", "vi", "id", "th"}
    json.dumps(meta)


def test_new_year_sample_applies_the_2027_minimum_wage_from_january_first():
    record = client.get("/api/meta").json()["sample_new_year"]
    body = client.post("/api/check?lang=zh-TW", json=record).json()
    assert [v["rule_id"] for v in body["violations"]] == ["minimum_wage", "rest_break", "holiday_pay"]
    assert "1,678" in client.post("/api/check.md?lang=zh-TW", json=record).text


def test_extract_places_a_yearless_january_after_the_december_it_follows(monkeypatch):
    from labor_radar import web

    class Today(web.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 30)

    monkeypatch.setattr(web, "date", Today)
    _fake_gemini(monkeypatch, {"document_type": "schedule", "unreadable": [], "shifts": [
        {"date": "12-30", "start": "17:00", "end": "22:00"},
        {"date": "01-01", "start": "10:00", "end": "18:00"},
    ]})
    body = client.post("/api/extract", files={"file": ("a.png", PNG, "image/png")}).json()
    assert [s["date"] for s in body["shifts"]] == ["2026-12-30", "2027-01-01"]
    assert body["year_adjusted"] is True



def test_a_slow_photo_does_not_hold_up_other_requests():
    # FastAPI runs a plain function in a thread; a coroutine would block every other request while Gemini reads.
    assert not inspect.iscoroutinefunction(web.extract)


def test_a_gemini_reply_that_is_not_json_is_a_readable_error_not_a_crash(monkeypatch):
    _fake_gemini(monkeypatch, {})
    monkeypatch.setattr(extraction.httpx, "post", lambda url, **_: httpx.Response(
        200, text="<html>busy</html>", request=httpx.Request("POST", url)))
    response = client.post("/api/extract", files={"file": ("a.png", PNG, "image/png")})
    assert response.status_code == 502


@pytest.mark.parametrize("lang", ["zh-TW", "vi", "id", "th"])
def test_every_mistake_the_form_reports_is_written_in_the_workers_language(lang):
    own = json.loads((web.HERE / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
    script = (web.HERE / "static" / "app.js").read_text(encoding="utf-8")
    keys = {f"ui.check.{k}" for k in re.findall(r'report\([^\n]*?, "(\w+)"', script)} | {"ui.check.failed", "ui.upload.failed"}
    assert len(keys) == 10
    assert keys <= set(own)
