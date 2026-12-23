"""Photo → draft shifts and pay, via Gemini vision with a strict JSON schema.

The model only transcribes. Its output is parsed in labor_radar.draft into a typed draft
that the worker reviews in the form; the rule engine never sees model output directly.
"""

import base64
import os
from datetime import date

import httpx

from labor_radar.draft import PROMPT, RESPONSE_SCHEMA, Draft, ExtractionError, parse_draft  # noqa: F401

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "application/pdf"}
MAX_BYTES = 8 * 1024 * 1024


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
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as error:
        raise ExtractionError(f"Gemini call failed: {type(error).__name__}") from None
    return parse_draft(text, today)
