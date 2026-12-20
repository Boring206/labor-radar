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
- 每一筆上班紀錄輸出一個 shift：start/end 用 24 小時制 HH:MM。
- date 和薪資期間照圖上的日期抄：圖上有年份寫 YYYY-MM-DD，沒有年份只寫 MM-DD，不要自己補年份。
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
FUTURE_SLACK = timedelta(days=62)

Written = tuple[int | None, int, int]  # (year as printed or None, month, day)


def read_date(written) -> Written | None:
    """A date as schedules print it: 2026-10-05, 10/5, 10月5日, 10/5（一）, or a ROC year such as 115/10/5."""
    match = DATE.fullmatch(WEEKDAY.sub("", str(written or "").strip()))
    if not match:
        return None
    year, month, day = (int(g) if g else None for g in match.groups())
    return (year + 1911 if year is not None and year < 1000 else year), month, day


def read_time(written) -> time:
    match = TIME.fullmatch(str(written or "").strip().replace("：", ":"))
    if not match:
        raise ValueError(written)
    hour, minute = int(match[1]), int(match[2])
    return time(0, minute) if hour == 24 and minute == 0 else time(hour, minute)


def _real(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def place_in_time(written: list[Written | None], today: date) -> tuple[list[date | None], bool]:
    """Give every written date a year. A printed year is kept. A date printed without one goes in
    the year that puts it nearest the printed dates; with none printed, in the latest year that
    makes it work already done or coming within two months, which carries a schedule across New
    Year in either direction. The flag says a year was guessed from today alone and differs from it."""
    printed = sorted(d for w in written if w and w[0] is not None and (d := _real(*w)))
    anchor = printed[len(printed) // 2] if printed else None
    around = anchor or today
    guessed_other_year = False

    def place(w: Written) -> date | None:
        nonlocal guessed_other_year
        year, month, day = w
        if year is not None:
            return _real(year, month, day)
        options = [d for y in range(around.year - 4, around.year + 2) if (d := _real(y, month, day))]
        if anchor:
            return min(options, key=lambda d: abs(d - anchor), default=None)
        chosen = max((d for d in options if d <= today + FUTURE_SLACK), default=None)
        guessed_other_year |= bool(chosen and chosen.year != today.year)
        return chosen

    return [place(w) if w else None for w in written], guessed_other_year


def parse_draft(text: str, today: date) -> Draft:
    """Turn the model's JSON into a draft, keeping every line that reads and listing the rest.

    The model copies dates and times as printed: 10/5 without a year, a time it could not make
    out as "". Years are placed here, and one unreadable field costs the worker that line, which
    goes to `unreadable` for them to fill in, not the whole photo."""
    try:
        raw = json.loads(text)
    except ValueError:
        raise ExtractionError("Gemini output was not JSON") from None
    if not isinstance(raw, dict):
        raise ExtractionError("Gemini output was not a JSON object")
    items = [item if isinstance(item, dict) else {} for item in raw.get("shifts") or []]
    periods = ("pay_period_start", "pay_period_end")
    days, guessed = place_in_time([read_date(i.get("date")) for i in items] + [read_date(raw.get(f)) for f in periods], today)
    unreadable = [str(note) for note in raw.get("unreadable") or []]
    shifts = []
    for item, day in zip(items, days):
        try:
            if day is None:
                raise ValueError(item.get("date"))
            shifts.append(DraftShift(date=day, start=read_time(item.get("start")), end=read_time(item.get("end")),
                                     break_minutes=item.get("break_minutes")))
        except (ValueError, ValidationError):
            unreadable.append(f"讀不出這筆班次，請手動補上：{item.get('date') or '?'} {item.get('start') or '?'}–{item.get('end') or '?'}")
    period = dict(zip(periods, days[len(items):]))
    for field in periods:
        if raw.get(field) and period[field] is None:
            unreadable.append(f"讀不出薪資期間的日期：{raw[field]}")
    try:
        return Draft.model_validate({**raw, **period, "shifts": shifts, "unreadable": unreadable, "year_adjusted": guessed})
    except ValidationError as error:
        raise ExtractionError(f"Gemini output did not match the schema: {error.error_count()} problems") from None


def available() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY"))


def extract(image: bytes, mime_type: str, today: date) -> Draft:
    if mime_type not in ALLOWED_TYPES:
        raise ExtractionError(f"unsupported file type {mime_type}", 415)
    if len(image) > MAX_BYTES:
        raise ExtractionError("file is larger than 8 MB", 413)
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise ExtractionError("GEMINI_API_KEY is not set", 503)
    body = {
        "contents": [{"parts": [
            {"text": PROMPT},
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
    return parse_draft(text, today)
