"""Build the LINE Official Account Apps Script from the shared prompt and schema.

    uv run --no-sync python tools/build_line_bot.py <out.gs> --site <online trial url>
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from labor_radar.draft import PROMPT, RESPONSE_SCHEMA  # noqa: E402
from labor_radar.extraction import DEFAULT_MODEL  # noqa: E402

TEMPLATE = Path(__file__).parent / "line" / "line_bot.template.gs"


def js_literal(value) -> str:
    return (json.dumps(value, ensure_ascii=False)
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029"))


def build(out: Path, site: str) -> None:
    content = TEMPLATE.read_text(encoding="utf-8")
    replacements = {
        "__SITE__": js_literal(site),
        "__DEFAULT_MODEL__": js_literal(DEFAULT_MODEL),
        "__PROMPT__": js_literal(PROMPT),
        "__RESPONSE_SCHEMA__": js_literal(RESPONSE_SCHEMA),
    }
    for placeholder, literal in replacements.items():
        if placeholder not in content:
            raise SystemExit(f"missing placeholder {placeholder} in {TEMPLATE}")
        content = content.replace(placeholder, literal)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")
    print(f"built {out} ({len(content)} chars)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--site", required=True)
    opts = parser.parse_args()
    build(opts.out.resolve(), opts.site)
