"""The static site's /api/check, run in Pyodide: the same engine and report the server uses."""

import json

from labor_radar import report
from labor_radar.engine import assess
from labor_radar.intake import IntakeError, parse_record


def check(record: str, lang: str, markdown: bool) -> str:
    try:
        view = report.render(assess(parse_record(json.loads(record))), lang)
    except IntakeError as error:
        return json.dumps({"status": 422, "body": {"detail": error.problems}}, ensure_ascii=False)
    except ValueError:
        return json.dumps({"status": 400, "body": {"detail": ["JSON"]}})
    return json.dumps({"status": 200, "body": report.to_markdown(view) if markdown else view}, ensure_ascii=False)
