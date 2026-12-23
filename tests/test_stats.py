"""Anonymous trial counts: how many checks ran and what people said about the result, nothing else."""

import json

import pytest
from fastapi.testclient import TestClient

from labor_radar import stats, web

client = TestClient(web.app)
UNDERSTOOD = ["clear", "partly", "unclear"]
STUCK = ["hours", "wage", "holiday", "result", "next_step", "none"]


@pytest.fixture(autouse=True)
def fresh_store(monkeypatch):
    store = stats.Store(None)
    monkeypatch.setattr(web, "STATS", store)
    return store


def test_the_page_is_told_the_server_keeps_counts():
    assert client.get("/api/meta").json()["stats"] is True


def test_a_fresh_site_reports_zero_for_every_option():
    body = client.get("/api/stats").json()
    assert body["checks"] == 0
    assert body["feedback"] == {k: 0 for k in UNDERSTOOD}
    assert body["stuck"] == {k: 0 for k in STUCK}
    assert set(body) == {"checks", "feedback", "stuck", "since"}


def test_each_check_counts_once_and_the_markdown_download_does_not(sample):
    client.post("/api/check", json=sample)
    client.post("/api/check", json=sample)
    client.post("/api/check.md", json=sample)
    assert client.get("/api/stats").json()["checks"] == 2


def test_a_record_the_intake_refuses_is_not_counted(sample):
    sample["period"]["end"] = "1999-01-01"
    assert client.post("/api/check", json=sample).status_code == 422
    assert client.get("/api/stats").json()["checks"] == 0


def test_feedback_adds_one_to_the_options_picked():
    assert client.post("/api/feedback", json={"understood": "partly", "stuck": "holiday"}).status_code == 204
    assert client.post("/api/feedback", json={"understood": "clear"}).status_code == 204
    body = client.get("/api/stats").json()
    assert body["feedback"] == {"clear": 1, "partly": 1, "unclear": 0}
    assert body["stuck"]["holiday"] == 1 and sum(body["stuck"].values()) == 1


@pytest.mark.parametrize("payload", [
    {},
    {"understood": "maybe"},
    {"understood": "clear", "stuck": "boss"},
    {"understood": "clear", "comment": "my boss at 7-11 owes me 3000"},
])
def test_feedback_outside_the_fixed_options_is_refused_and_not_counted(payload):
    assert client.post("/api/feedback", json=payload).status_code == 422
    body = client.get("/api/stats").json()
    assert sum(body["feedback"].values()) == 0 and sum(body["stuck"].values()) == 0


def test_counts_survive_a_restart_and_the_file_holds_only_counts(tmp_path, monkeypatch, sample):
    path = tmp_path / "stats.json"
    monkeypatch.setattr(web, "STATS", stats.Store(path))
    client.post("/api/check", json=sample)
    client.post("/api/feedback", json={"understood": "unclear", "stuck": "wage"})

    restarted = stats.Store(path).snapshot()
    assert restarted["checks"] == 1 and restarted["feedback"]["unclear"] == 1 and restarted["stuck"]["wage"] == 1

    text = path.read_text(encoding="utf-8")
    for private in (sample["worker"]["name"], sample["employer"]["name"], str(sample["employment"]["agreed_wage"])):
        assert private not in text
    assert set(json.loads(text)) == {"checks", "feedback", "stuck", "since"}


def test_a_missing_or_damaged_file_starts_from_zero(tmp_path):
    damaged = tmp_path / "stats.json"
    damaged.write_text("{not json", encoding="utf-8")
    assert stats.Store(damaged).snapshot()["checks"] == 0
    assert stats.Store(tmp_path / "absent.json").snapshot()["checks"] == 0


def test_reading_the_same_check_in_another_language_is_not_counted_again(sample):
    client.post("/api/check", json=sample)
    again = client.post("/api/check?lang=th&count=false", json=sample)
    assert again.status_code == 200 and again.json()["lang"] == "th"
    assert client.get("/api/stats").json()["checks"] == 1


def test_a_count_that_cannot_be_saved_does_not_cost_the_worker_the_result(tmp_path, monkeypatch, sample):
    blocked = tmp_path / "a_file"
    blocked.write_text("", encoding="utf-8")
    monkeypatch.setattr(web, "STATS", stats.Store(blocked / "stats.json"))
    assert client.post("/api/check", json=sample).status_code == 200
    assert client.get("/api/stats").json()["checks"] == 1
