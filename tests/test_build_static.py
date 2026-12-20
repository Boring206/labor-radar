"""The online trial build: the page, precomputed answers, and an engine that answers like the server."""

import json
import zipfile

from tools import build_static


def test_the_static_build_holds_the_page_its_answers_and_the_engine_but_no_server_code(tmp_path):
    site = tmp_path / "site"
    build_static.main(site)
    page = (site / "index.html").read_text(encoding="utf-8")
    assert page.index("/static/browser-api.js") < page.index("/static/app.js")
    meta = json.loads((site / "api" / "meta.json").read_text(encoding="utf-8"))
    assert (meta["gemini"], meta["agent"], meta["stats"]) == (False, False, False)
    assert {p.stem for p in (site / "api" / "i18n").glob("*.json")} == {l["code"] for l in meta["languages"]}
    names = zipfile.ZipFile(site / "engine.zip").namelist()
    assert "labor_radar/engine.py" in names and "labor_radar/i18n/zh-TW.json" in names
    assert not [n for n in names if n.endswith(("web.py", "extraction.py")) or "/agent/" in n]
