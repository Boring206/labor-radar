"""The online trial build: the page, precomputed answers, and an engine that answers like the server."""

import json
import subprocess
import zipfile

import pytest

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


def test_a_counter_address_turns_on_trial_counts_and_a_line_account_is_passed_through(tmp_path):
    site = tmp_path / "site"
    build_static.main(site, stats_url="https://script.google.com/macros/s/TEST/exec", line_oa="https://lin.ee/abc123")
    meta = json.loads((site / "api" / "meta.json").read_text(encoding="utf-8"))
    assert meta["stats"] is True
    assert meta["stats_url"] == "https://script.google.com/macros/s/TEST/exec"
    assert meta["line_oa"] == "https://lin.ee/abc123"
    assert (site / "static" / "stats.gs").exists() is False


def test_without_a_counter_address_the_trial_counts_nothing(tmp_path):
    site = tmp_path / "site"
    build_static.main(site)
    meta = json.loads((site / "api" / "meta.json").read_text(encoding="utf-8"))
    assert meta["stats"] is False and "stats_url" not in meta
    assert meta.get("line_oa") is None


def test_with_a_line_account_the_upload_card_tells_the_worker_to_send_the_photo_there(tmp_path):
    with_oa, without = tmp_path / "with", tmp_path / "without"
    build_static.main(with_oa, line_oa="https://line.me/R/ti/p/@test")
    build_static.main(without)
    for lang in ("zh-TW", "vi", "id", "th"):
        told = json.loads((with_oa / "api" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["ui.upload.no_key"]
        plain = json.loads((without / "api" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["ui.upload.no_key"]
        assert "LINE" in told and "LINE" not in plain, lang
        privacy = json.loads((with_oa / "api" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["ui.upload.privacy"]
        plain_privacy = json.loads((without / "api" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["ui.upload.privacy"]
        assert "Gemini" in privacy and "Gemini" not in plain_privacy, lang


def test_the_build_check_runs_the_zipped_engine_not_the_source_files(tmp_path):
    empty = tmp_path / "engine.zip"
    zipfile.ZipFile(empty, "w").close()
    record = json.loads((build_static.ROOT / "samples" / "lin_xiaomei.json").read_text(encoding="utf-8"))
    with pytest.raises((subprocess.CalledProcessError, SystemExit)):
        build_static.same_answers_as_the_server(empty, [record])
