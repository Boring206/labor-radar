"""The documents say what the code does. Each check here is a way they have gone stale before: a feature changed
and nothing failed, so nobody looked at the text. When one fails, fix the document in the same change."""

import json
import re
from pathlib import Path

import pytest

from labor_radar import report
from labor_radar.agent.case import MAX_SHIFTS
from labor_radar.agent.guard import LEGALITY_TERMS
from labor_radar.agent.questions import Phase
from labor_radar.agent.tools import ALLOWED
from labor_radar.engine import assess
from labor_radar.extraction import DEFAULT_MODEL
from labor_radar.i18n import t
from labor_radar.intake import parse_record
from labor_radar.rules.registry import RULES

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
DEV = (ROOT / "README_dev.md").read_text(encoding="utf-8")
SAMPLES = ("lin_xiaomei", "lin_xiaomei_new_year")


def rows(text: str, header: str) -> list[list[str]]:
    """The cells of the table whose first line starts with `header`."""
    lines = text[text.index(header):].splitlines()[2:]
    table = lines[:next((n for n, line in enumerate(lines) if not line.startswith("|")), len(lines))]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in table]


def articles(text: str) -> set[str]:
    """Every article a cell names, one law name covering the articles after it: 勞動基準法第 32 條第 2 項、第 36 條第 3 項."""
    found, law = set(), ""
    for name, number in re.findall(r"([一-鿿]*?法|[一-鿿]*?細則|[一-鿿]*?條例)?第 ?([\d-]+) ?條", text):
        law = name or law
        found.add(f"{law.lstrip('和及、，')}第{number}條")
    return found


def sample(name: str) -> dict:
    record = json.loads((ROOT / "samples" / f"{name}.json").read_text(encoding="utf-8"))
    return report.render(assess(parse_record(record)))


def test_the_readme_lists_every_rule_with_articles_the_rule_cites():
    listed = rows(README, "| 項目 | 主要依據 |")
    assert [title for title, _ in listed] == [t("zh-TW", f"rule.{r.id}.title") for r in RULES]
    assert f"檢查的 {len(RULES)} 項規定" in README and f"| {len(RULES)} 項規定，" in README
    for (title, basis), rule in zip(listed, RULES, strict=True):
        cited = {article for c in rule.citations for article in articles(c.label)}
        assert articles(basis) and articles(basis) <= cited, title


@pytest.mark.parametrize("doc", ["README.md", "README_dev.md"])
def test_every_file_a_document_names_exists(doc):
    text = (ROOT / doc).read_text(encoding="utf-8")
    named = set(re.findall(r"`((?:labor_radar|tools|samples|tests|rules|agent|static|i18n)/[\w./*-]+)`", text))
    named |= set(re.findall(r"\]\((?!http)([^)#]+)\)", text))
    gone = {name for name in named if not any(list(base.glob(name)) for base in (ROOT, ROOT / "labor_radar"))}
    assert named and not gone


def test_the_developer_readme_names_every_module_and_tool():
    files = [p for p in (ROOT / "labor_radar").rglob("*.py") if p.name != "__init__.py"]
    files += [p for p in (ROOT / "tools").rglob("*") if p.is_file() and p.suffix != ".pyc"]
    assert not sorted(p.relative_to(ROOT).as_posix() for p in files if p.name not in DEV)


def test_the_developer_readme_explains_every_setting_and_build_option():
    source = "\n".join(p.read_text(encoding="utf-8") for folder in ("labor_radar", "tools")
                       for p in (ROOT / folder).rglob("*.py"))
    settings = set(re.findall(r"environ(?:\.get)?[\[(]\s*[\"'](\w+)", source))
    options = {option for script in ("tools/build_static.py", "tools/build_line_bot.py", "labor_radar/__main__.py")
               for option in re.findall(r"add_argument\(\"(--[\w-]+)", (ROOT / script).read_text(encoding="utf-8"))}
    assert settings and options
    assert not {name for name in settings | options if name not in DEV}


def test_the_stage_table_is_the_policy_the_code_enforces():
    phases = [Phase.GATHER, Phase.CLARIFY, Phase.CONFIRM, Phase.REPORT]
    table = {re.match(r"`(\w+)`", cells[0])[1]: cells[1:] for cells in rows(DEV, "| 工具 | gather |")}
    assert set(table) == set().union(*ALLOWED.values())
    for tool, cells in table.items():
        assert cells == ["可" if tool in ALLOWED[phase] else "不可" for phase in phases], tool


def test_the_developer_readme_lists_the_words_the_guard_blocks_and_the_limits():
    words = {re.sub(r"\(.*", "", pattern) for group in LEGALITY_TERMS.values() for pattern in group}
    assert not {word for word in words if word not in DEV}
    assert f"最多 {MAX_SHIFTS} 筆班次" in DEV
    for text in (README, DEV, (ROOT / "samples" / "agent_demo.transcript.md").read_text(encoding="utf-8")):
        assert DEFAULT_MODEL in text


@pytest.mark.parametrize("name", SAMPLES)
def test_the_sample_reports_are_what_the_app_says_now(name):
    view = sample(name)
    saved = (ROOT / "samples" / f"{name}.output.md").read_text(encoding="utf-8")
    assert saved.strip() == report.to_markdown(view).strip()
    _, *added = view["claim"]["lines"]
    amounts = [f"{int(view['claim']['shortfall']):,}", *(line["amount"] for line in added)]
    assert all(f"{amount} 元" in README for amount in amounts), amounts


def test_the_saved_json_report_is_what_the_app_says_now():
    saved = json.loads((ROOT / "samples" / "lin_xiaomei.output.json").read_text(encoding="utf-8"))
    assert saved == json.loads(json.dumps(sample("lin_xiaomei"), ensure_ascii=False))


def test_the_readme_gives_the_number_of_tests(request):
    said = int(re.search(r"共 (\d+) 個測試", README)[1])
    option = request.config.option
    recording = option.no_header and option.verbose > 0  # the command that writes the file checked here
    recorded = re.findall(r"=+ (\d+) passed", (ROOT / "samples" / "pytest_output.txt").read_text(encoding="utf-8"))
    assert recording or recorded == [str(said)]
    collected = {item.path for item in request.session.items}
    if collected == set((ROOT / "tests").glob("test_*.py")) and not (option.keyword or option.markexpr):
        assert len(request.session.items) == said
