"""A schedule read in LINE reaches the page as the model's own JSON. The page turns it into a draft with
the parser the photo upload uses, on the server and in the online trial's engine alike."""

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from labor_radar import extraction
from labor_radar.web import app
from tools import build_static

client = TestClient(app)
ENTRY = Path(build_static.__file__).parent / "static" / "engine_entry.py"
TODAY = "2026-12-21"
MODEL_TEXT = json.dumps({
    "document_type": "schedule",
    "worker_name": "王小明",
    "employer_name": "虛構咖啡",
    "shifts": [
        {"date": "12-30", "start": "18:00", "end": "23:00"},
        {"date": "12-31", "start": "20:00", "end": "02:00", "break_minutes": 30},
        {"date": "01-01", "start": "10:00", "end": "16:00"},
        {"date": "01-0?", "start": "10:00", "end": "16:00"},
    ],
    "hourly_wage": 196,
    "unreadable": ["右下角被手指擋住"],
}, ensure_ascii=False)


def post_draft(text: str, query: str = f"?today={TODAY}"):
    return client.post(f"/api/draft{query}", content=text.encode("utf-8"),
                       headers={"Content-Type": "text/plain; charset=utf-8"})


def photo_draft(monkeypatch, text: str, today: date) -> dict:
    """What the photo upload gives when Gemini answers with `text`."""
    class Answer:
        def raise_for_status(self):
            pass

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": text}]}}]}

    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: Answer())
    return extraction.extract(b"\xff\xd8 not really a photo", "image/jpeg", today).model_dump(mode="json")


def test_the_server_gives_the_draft_the_photo_upload_gives_for_the_same_model_answer(monkeypatch):
    response = post_draft(MODEL_TEXT)
    assert response.status_code == 200
    assert response.json() == photo_draft(monkeypatch, MODEL_TEXT, date(2026, 12, 21))


def test_the_draft_carries_the_years_the_parser_places_and_the_lines_it_could_not_read():
    draft = post_draft(MODEL_TEXT).json()
    assert [s["date"] for s in draft["shifts"]] == ["2026-12-30", "2026-12-31", "2027-01-01"]
    assert draft["hourly_wage"] == 196 and draft["employer_name"] == "虛構咖啡"
    assert draft["unreadable"][0] == "右下角被手指擋住"
    assert any("01-0?" in note for note in draft["unreadable"])


def test_text_that_is_not_the_model_json_is_refused_with_a_reason():
    for text in ("not json", "[1, 2]", ""):
        response = post_draft(text)
        assert response.status_code == 422, text
        assert response.json()["detail"], text


def test_a_today_that_is_not_a_date_is_refused():
    assert post_draft(MODEL_TEXT, "?today=2026-13-40").status_code == 422


def test_without_today_the_server_uses_its_own_date():
    assert post_draft(MODEL_TEXT, "").status_code == 200


def test_more_than_twenty_thousand_bytes_is_refused():
    assert post_draft("x" * 20_001).status_code == 413


SELF_CHECK = """
import json, sys
sys.modules["fastapi"] = sys.modules["httpx"] = None
sys.path.insert(0, sys.argv[1])
exec(open(sys.argv[2], encoding="utf-8").read())
for text in json.loads(sys.stdin.read()):
    print(draft(text, sys.argv[3]))
"""


def test_the_online_trial_engine_gives_the_same_answers_without_any_server_code(tmp_path):
    engine = tmp_path / "engine.zip"
    build_static.zip_engine(engine)
    texts = [MODEL_TEXT, "not json"]
    run = subprocess.run([sys.executable, "-I", "-c", SELF_CHECK, str(engine), str(ENTRY), TODAY],
                         input=json.dumps(texts), capture_output=True, text=True, encoding="utf-8", check=True)
    good, bad = (json.loads(line) for line in run.stdout.splitlines())
    assert good == {"status": 200, "body": post_draft(MODEL_TEXT).json()}
    assert bad["status"] == 422 and bad["body"]["detail"]
