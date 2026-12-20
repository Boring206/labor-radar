"""The page can point to the LINE Official Account and offers a share text that carries no personal data."""

from fastapi.testclient import TestClient

from labor_radar import web

client = TestClient(web.app)
LANGS = ["zh-TW", "vi", "id", "th"]


def test_meta_has_no_line_account_unless_one_is_configured(monkeypatch):
    monkeypatch.delenv("LABOR_RADAR_LINE_OA", raising=False)
    assert client.get("/api/meta").json()["line_oa"] is None
    monkeypatch.setenv("LABOR_RADAR_LINE_OA", "https://lin.ee/abc123")
    assert client.get("/api/meta").json()["line_oa"] == "https://lin.ee/abc123"


def test_every_language_has_the_share_and_line_account_wording():
    for lang in LANGS:
        catalog = client.get(f"/api/i18n/{lang}").json()
        for key in ("ui.share.line", "ui.share.text", "ui.line_oa.add"):
            assert catalog.get(key, "").strip(), (lang, key)
        assert catalog["ui.share.text"].count("{url}") == 1, lang
        for leak in ("{worker}", "{employer}", "{amount}", "{n}"):
            assert leak not in catalog["ui.share.text"], (lang, leak)
