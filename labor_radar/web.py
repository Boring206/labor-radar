"""Local web app: uv run uvicorn labor_radar.web:app --port 8730"""

import json
import os
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from labor_radar import draft as draft_parser, extraction, report, stats
from labor_radar.agent import questions
from labor_radar.agent.case import Case, Phase, fact_table
from labor_radar.agent.llm import LLM, GeminiLLM
from labor_radar.agent.loop import TurnResult, run_turn
from labor_radar.agent.questions import Tap
from labor_radar.agent.tools import Attachment
from labor_radar.engine import assess
from labor_radar.i18n import CATALOGS, REFERENCE, languages, resolve
from labor_radar.intake import IntakeError, parse_record
from labor_radar.rules import law

HERE = Path(__file__).parent
SAMPLES = HERE.parent / "samples"

app = FastAPI(title="勞權雷達", docs_url="/api/docs")
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
STATS = stats.Store(Path(p) if (p := os.environ.get("LABOR_RADAR_STATS_FILE")) else None)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    # The page names its scripts with a version, so a fresh page is all a returning browser needs.
    return FileResponse(HERE / "static" / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/meta")
def meta() -> dict:
    codes = law.pcodes()
    laws = codes | {
        "勞基法": codes["勞動基準法"],
        "勞基法施行細則": codes["勞動基準法施行細則"],
        "施行細則": codes["勞動基準法施行細則"],
    }
    return {
        "languages": languages(),
        "laws": laws,
        "gemini": extraction.available(),
        "agent": extraction.available(),
        "stats": True,
        "line_oa": os.environ.get("LABOR_RADAR_LINE_OA") or None,
        "sample": json.loads((SAMPLES / "lin_xiaomei.json").read_text(encoding="utf-8")),
        "sample_new_year": json.loads((SAMPLES / "lin_xiaomei_new_year.json").read_text(encoding="utf-8")),
    }


@app.get("/api/i18n/{lang}")
def catalog(lang: str) -> dict:
    return CATALOGS[REFERENCE] | CATALOGS[resolve(lang)]


def _assess(record: dict):
    try:
        return assess(parse_record(record))
    except IntakeError as error:
        raise HTTPException(status_code=422, detail=error.problems) from None


@app.post("/api/check")
def check(record: dict = Body(...), lang: str = Query(REFERENCE), count: bool = Query(True)) -> dict:
    """`count=false` is the page asking for the same check again in another language."""
    view = report.render(_assess(record), lang)
    if count:
        STATS.count_check()
    return view


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    understood: Literal[stats.UNDERSTOOD]
    stuck: Literal[stats.STUCK] | None = None


@app.post("/api/feedback", status_code=204)
def feedback(body: FeedbackIn) -> None:
    STATS.add_feedback(body.understood, body.stuck)


@app.get("/api/stats")
def get_stats() -> dict:
    return STATS.snapshot()


@app.post("/api/check.md", response_class=PlainTextResponse)
def check_markdown(record: dict = Body(...), lang: str = Query(REFERENCE)) -> str:
    return report.to_markdown(report.render(_assess(record), lang))


MAX_DRAFT_BYTES = 20_000


@app.post("/api/draft")
async def draft(request: Request, today: date | None = Query(None)) -> dict:
    data = await request.body()
    if len(data) > MAX_DRAFT_BYTES:
        raise HTTPException(status_code=413, detail="draft is larger than 20,000 bytes")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=422, detail="draft must be UTF-8 text") from None
    try:
        parsed = draft_parser.parse_draft(text, today or date.today())
    except draft_parser.ExtractionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return parsed.model_dump(mode="json")


@app.post("/api/extract")
def extract(file: UploadFile = File(...)) -> dict:
    # Not async: reading a photo waits on Gemini for seconds, and must not hold up everyone else's requests.
    data = file.file.read(extraction.MAX_BYTES + 1)
    try:
        draft = extraction.extract(data, file.content_type or "", date.today())
    except extraction.ExtractionError as error:
        raise HTTPException(status_code=error.status, detail=str(error)) from None
    return draft.model_dump(mode="json")


class TurnIn(BaseModel):
    case: Case = Field(default_factory=Case)
    message: str = Field("", max_length=2000)
    tap: Tap | None = None
    lang: str = Field(REFERENCE, max_length=20)

    @model_validator(mode="after")
    def _one_input(self) -> "TurnIn":
        if bool(self.message.strip()) == (self.tap is not None):
            raise ValueError("send either a message or a tapped option")
        return self


class ConfirmIn(BaseModel):
    case: Case


def get_llm() -> LLM:
    if not extraction.available():
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY is not set, so the AI assistant is off")
    return GeminiLLM()


def _untrusted_turn(raw: str) -> TurnIn:
    try:
        return TurnIn.model_validate_json(raw)
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=[
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
        ]) from None


@app.post("/api/agent/turn")
def agent_turn(payload: str = Form(...), file: UploadFile | None = File(None),
               llm: LLM = Depends(get_llm)) -> TurnResult:
    turn = _untrusted_turn(payload)
    attachment = None
    if file is not None:
        data = file.file.read(extraction.MAX_BYTES + 1)
        if len(data) > extraction.MAX_BYTES:
            raise HTTPException(status_code=413, detail="file is larger than 8 MB")
        attachment = Attachment(data, file.content_type or "", file.filename or "")
    return run_turn(turn.case, turn.tap or turn.message, llm, turn.lang, attachment)


@app.post("/api/agent/confirm")
def agent_confirm(body: ConfirmIn, lang: str = Query(REFERENCE)) -> dict:
    if questions.phase(body.case) is not Phase.CONFIRM:
        raise HTTPException(status_code=409, detail="the facts cannot be confirmed yet, or are already confirmed")
    case = body.case.model_copy(update={"confirmed": True, "reported": False})
    return {"case": case, "phase": questions.phase(case),
            "facts": [row.as_dict() for row in fact_table(case, resolve(lang))]}
