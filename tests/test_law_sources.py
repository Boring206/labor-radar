"""Every law the report relies on shows where it comes from: the article's own words as the national
law database prints them, and a link to that article. Minimum wage amounts link to the announcement."""

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from labor_radar import report
from labor_radar.rules import law
from labor_radar.web import app

client = TestClient(app)
SAMPLES = Path(__file__).resolve().parents[1] / "samples"
SOURCES = (Path(law.__file__).parent / "sources.md").read_text(encoding="utf-8")
ARTICLE = re.compile(r"第\s*(\d+(?:-\d+)?)\s*條")


def quoted(label_without_paragraph: str) -> str:
    """The article's lines as sources.md quotes them, without the leading '> '."""
    block = SOURCES.split(f"## {label_without_paragraph}\n", 1)[1].split("\n## ", 1)[0].split("\n# ", 1)[0]
    return "\n".join(line[2:] for line in block.splitlines()
                     if line.startswith("> ") and "全國法規資料庫標示日期" not in line)


def views():
    for name in ("lin_xiaomei.json", "lin_xiaomei_new_year.json"):
        record = json.loads((SAMPLES / name).read_text(encoding="utf-8"))
        yield name, client.post("/api/check?lang=zh-TW", json=record).json()


def items(view):
    return view["violations"] + view["needs_human"] + view["notes"]


def test_every_citation_carries_the_article_text_its_link_and_the_database_date():
    seen = 0
    for _, view in views():
        for item in items(view):
            for c in item["citations"]:
                head = re.sub(r"第\d+項$", "", c["label"])
                assert c["text"] == quoted(head), c["label"]
                assert c["text"].strip()
                assert c["url"].startswith("https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=")
                assert re.fullmatch(r"民國 \d{3} 年 \d{2} 月 \d{2} 日", c["as_of"]), c["as_of"]
                seen += 1
    assert seen >= 8


def test_every_law_in_the_citation_table_has_its_text():
    for citation in law.ALL:
        assert quoted(f"{citation.law}第{citation.flno}條"), citation.label


def test_meta_tells_the_page_which_database_code_each_law_name_has():
    laws = client.get("/api/meta").json()["laws"]
    assert laws["勞動基準法"] == laws["勞基法"] == "N0030001"
    assert laws["勞動基準法施行細則"] == laws["施行細則"] == "N0030002"
    assert laws["最低工資法"] == "N0030028"
    assert laws["紀念日及節日實施條例"] == "D0020095"
    assert laws["勞資爭議處理法"] == "N0020007"
    assert set(law.pcodes().values()) <= set(laws.values())


def test_every_law_the_wording_names_before_an_article_can_be_linked():
    laws = client.get("/api/meta").json()["laws"]
    names = sorted(laws, key=len, reverse=True)
    catalog = client.get("/api/i18n/zh-TW").json()
    for key, text in catalog.items():
        for match in ARTICLE.finditer(text):
            before = text[max(0, match.start() - 20):match.start()].rstrip()
            law_like = re.search(r"[\u4e00-\u9fff]{2,}(?:法|條例|細則)$", before)
            if law_like:
                assert any(before.endswith(n) for n in names), (key, before)


def test_the_delivery_platform_law_the_wording_cites_is_in_the_table_and_quoted():
    laws = client.get("/api/meta").json()["laws"]
    assert "外送員權益保障及外送平臺管理法" in laws
    assert quoted("外送員權益保障及外送平臺管理法第1條")


def test_minimum_wage_findings_link_the_announcement_of_each_amount_they_use():
    _, view = list(views())[1]
    wage = next(i for i in items(view) if i["rule_id"] == "minimum_wage")
    sources = wage["sources"]
    assert any("205" in s["label"] and s["url"].startswith("https://gazette.nat.gov.tw/") for s in sources)
    assert any("196" in s["label"] and s["url"].startswith("https://www.mol.gov.tw/") for s in sources)
    other = next(i for i in items(view) if i["rule_id"] != "minimum_wage")
    assert other["sources"] == []


def test_the_markdown_report_quotes_each_article():
    record = json.loads((SAMPLES / "lin_xiaomei.json").read_text(encoding="utf-8"))
    text = client.post("/api/check.md?lang=zh-TW", json=record).text
    assert quoted("勞動基準法第39條").splitlines()[0] in text
    assert "https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=N0030001&flno=39" in text
