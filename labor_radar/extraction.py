"""Photo → draft shifts and pay, via Gemini vision with a strict JSON schema.

The model only transcribes. Its output is parsed here into a typed draft that the
worker reviews in the form; the rule engine never sees model output directly.
"""

import base64
import json
import os
import re
from datetime import date, time, timedelta

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "application/pdf"}
MAX_BYTES = 8 * 1024 * 1024

PROMPT = """你是資料轉錄員。圖片是台灣打工族的班表、打卡紀錄或薪資單。
只轉錄圖片上看得到的資料，不要推測、不要計算、不要判斷是否違法。
- 每一筆上班紀錄輸出一個 shift：date 用 YYYY-MM-DD，start/end 用 24 小時制 HH:MM。
- 圖上沒有年份時，用 {year} 年。
- 下班時間比上班早代表跨夜，照圖上的時間填，不要改日期。
- 看得到休息時間才填 break_minutes。
- 薪資單上的應發金額（扣勞健保前）填 gross_pay；看得到時薪或月薪才填。
- 看不清楚或無法判讀的地方寫進 unreadable，不要猜。"""

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "document_type": {"type": "STRING", "enum": ["schedule", "clock_records", "payslip", "other"]},
        "worker_name": {"type": "STRING", "nullable": True},
        "employer_name": {"type": "STRING", "nullable": True},
        "shifts": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "date": {"type": "STRING"},
                    "start": {"type": "STRING"},
                    "end": {"type": "STRING"},
                    "break_minutes": {"type": "INTEGER", "nullable": True},
                },
                "required": ["date", "start", "end"],
            },
        },
        "hourly_wage": {"type": "NUMBER", "nullable": True},
        "monthly_wage": {"type": "NUMBER", "nullable": True},
        "gross_pay": {"type": "NUMBER", "nullable": True},
        "pay_period_start": {"type": "STRING", "nullable": True},
        "pay_period_end": {"type": "STRING", "nullable": True},
        "unreadable": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["document_type", "shifts", "unreadable"],
}


class ExtractionError(RuntimeError):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


class DraftShift(BaseModel):
    model_config = ConfigDict(extra="ignore")
    date: date
    start: time
    end: time
    break_minutes: int | None = Field(None, ge=0, le=600)


class Draft(BaseModel):
    model_config = ConfigDict(extra="ignore")
    document_type: str
    worker_name: str | None = None
    employer_name: str | None = None
    shifts: list[DraftShift] = Field(max_length=1000)
    hourly_wage: float | None = Field(None, gt=0)
    monthly_wage: float | None = Field(None, gt=0)
    gross_pay: float | None = Field(None, ge=0)
    pay_period_start: date | None = None
    pay_period_end: date | None = None
    unreadable: list[str] = []
    year_adjusted: bool = False


DATE = re.compile(r"(?:(\d{2,4})\s*[-/.年]\s*)?(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?")
WEEKDAY = re.compile(r"\s*[(（][^)）]*[)）]\s*$")
TIME = re.compile(r"(\d{1,2}):(\d{2})")


def read_date(written: str, year: int) -> date:
    """A date as schedules print it: 2026-10-05, 10/5, 10月5日, 10/5（一）, or a ROC year such as 115/10/5."""
    match = DATE.fullmatch(WEEKDAY.sub("", str(written).strip()))
    if not match:
        raise ValueError(written)
    printed_year, month, day = match.groups()
    y = int(printed_year) if printed_year else year
    return date(y + 1911 if y < 1000 else y, int(month), int(day))


def read_time(written: str) -> time:
    match = TIME.fullmatch(str(written).strip().replace("：", ":"))
    if not match:
        raise ValueError(written)
    hour, minute = int(match[1]), int(match[2])
    return time(0, minute) if hour == 24 and minute == 0 else time(hour, minute)


def parse_draft(text: str, year: int) -> Draft:
    """Turn the model's JSON into a draft, keeping every line that reads and listing the rest.

    The schema asks for YYYY-MM-DD and HH:MM, but the model copies what the photo shows: a pay
    period printed as 10/5, a time it could not make out as "". One unreadable field costs the
    worker that line, which goes to `unreadable` for them to fill in, not the whole photo."""
    try:
        raw = json.loads(text)
    except ValueError:
        raise ExtractionError("Gemini output was not JSON") from None
    if not isinstance(raw, dict):
        raise ExtractionError("Gemini output was not a JSON object")
    unreadable = [str(note) for note in raw.get("unreadable") or []]
    shifts = []
    for item in raw.get("shifts") or []:
        item = item if isinstance(item, dict) else {}
        try:
            shifts.append(DraftShift(date=read_date(item.get("date"), year), start=read_time(item.get("start")),
                                     end=read_time(item.get("end")), break_minutes=item.get("break_minutes")))
        except (ValueError, ValidationError):
            unreadable.append(f"讀不出這筆班次，請手動補上：{item.get('date') or '?'} {item.get('start') or '?'}–{item.get('end') or '?'}")
    period = {}
    for field in ("pay_period_start", "pay_period_end"):
        if raw.get(field):
            try:
                period[field] = read_date(raw[field], year)
            except ValueError:
                unreadable.append(f"讀不出薪資期間的日期：{raw[field]}")
    try:
        return Draft.model_validate({**raw, **period, "shifts": shifts, "unreadable": unreadable,
                                     "pay_period_start": period.get("pay_period_start"),
                                     "pay_period_end": period.get("pay_period_end")})
    except ValidationError as error:
        raise ExtractionError(f"Gemini output did not match the schema: {error.error_count()} problems") from None


WRAP_SPAN = timedelta(days=183)
FUTURE_SLACK = timedelta(days=62)


def place_in_time(draft: Draft, today: date) -> Draft:
    """Fix the years the prompt made the model assume for dates printed without one.

    The model puts a yearless date in today's year. A schedule that runs past New Year then
    has its January days land in the January just gone, and a December schedule photographed
    in January lands next December. A schedule spans weeks, so dates more than half a year
    apart within one year mean the early months belong to the next year, and work dated
    months ahead belongs to the year before. Dates far outside that window are left for the
    intake checks to refuse."""
    days = [s.date for s in draft.shifts] + [d for d in (draft.pay_period_start, draft.pay_period_end) if d]
    if not days:
        return draft
    wraps = len({d.year for d in days}) == 1 and max(days) - min(days) > WRAP_SPAN
    early = {d for d in days if wraps and d.month <= 6}
    moved = {d: d.replace(year=d.year + 1) if d in early else d for d in days}
    latest = max(moved.values())
    if today + FUTURE_SLACK < latest <= today + FUTURE_SLACK + timedelta(days=366):
        try:
            moved = {d: m.replace(year=m.year - 1) for d, m in moved.items()}
        except ValueError:  # 2/29 has no counterpart a year away; leave it for the worker to fix
            return draft
    if all(d == m for d, m in moved.items()):
        return draft
    shifts = [s.model_copy(update={"date": moved[s.date]}) for s in draft.shifts]
    return draft.model_copy(update={
        "shifts": shifts,
        "pay_period_start": moved.get(draft.pay_period_start) if draft.pay_period_start else None,
        "pay_period_end": moved.get(draft.pay_period_end) if draft.pay_period_end else None,
        "year_adjusted": True,
    })


def available() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY"))


def extract(image: bytes, mime_type: str, year: int) -> Draft:
    if mime_type not in ALLOWED_TYPES:
        raise ExtractionError(f"unsupported file type {mime_type}", 415)
    if len(image) > MAX_BYTES:
        raise ExtractionError("file is larger than 8 MB", 413)
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise ExtractionError("GEMINI_API_KEY is not set", 503)
    body = {
        "contents": [{"parts": [
            {"text": PROMPT.format(year=year)},
            {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(image).decode()}},
        ]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }
    model = os.environ.get("GEMINI_MODEL", DEFAULT_MODEL)
    try:
        response = httpx.post(ENDPOINT.format(model=model), json=body, timeout=90,
                              headers={"x-goog-api-key": key})
        response.raise_for_status()
        text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
    except httpx.HTTPStatusError as error:
        raise ExtractionError(f"Gemini returned HTTP {error.response.status_code}") from None
    except (httpx.HTTPError, KeyError, IndexError) as error:
        raise ExtractionError(f"Gemini call failed: {type(error).__name__}") from None
    return parse_draft(text, year)
