"""The static site's /api/check and /api/draft, run in Pyodide: the same engine and parser the server uses."""

import json
import re
from datetime import date

from labor_radar import report
from labor_radar.draft import ExtractionError, parse_draft
from labor_radar.engine import assess
from labor_radar.intake import IntakeError, parse_record

ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def check(record: str, lang: str, markdown: bool) -> str:
    try:
        view = report.render(assess(parse_record(json.loads(record))), lang)
    except IntakeError as error:
        return json.dumps({"status": 422, "body": {"detail": error.problems}}, ensure_ascii=False)
    except ValueError:
        return json.dumps({"status": 400, "body": {"detail": ["JSON"]}})
    return json.dumps({"status": 200, "body": report.to_markdown(view) if markdown else view}, ensure_ascii=False)


def draft(text: str, today: str) -> str:
    try:
        if today:
            if not ISO_DATE.fullmatch(today):
                raise ValueError("invalid date")
            day = date.fromisoformat(today)
        else:
            day = date.today()
    except ValueError:
        return json.dumps({"status": 422, "body": {"detail": ["invalid today date"]}}, ensure_ascii=False)
    try:
        parsed = parse_draft(text, day)
    except ExtractionError as error:
        return json.dumps({"status": 422, "body": {"detail": [str(error)]}}, ensure_ascii=False)
    return json.dumps({"status": 200, "body": parsed.model_dump(mode="json")}, ensure_ascii=False)
