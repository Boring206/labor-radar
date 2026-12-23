"""The LINE bot is an Apps Script web app that LINE calls for every message. A photo goes to Gemini with
the prompt and schema the photo upload uses; the reply links to the online trial with Gemini's JSON in
the address fragment, so the schedule is parsed and checked on the worker's phone and stored nowhere.

tools/build_line_bot.py writes the script; this test runs it in Node with stand-ins for the Apps Script
services it may use, and plays LINE and Gemini."""

import base64
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from labor_radar import extraction

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://example.test/trial/"
PROPS = {"LINE_TOKEN": "line-token-secret", "GEMINI_API_KEY": "gemini-key-secret", "WEBHOOK_KEY": "hook-secret"}
IMAGE_B64 = base64.b64encode(b"\xff\xd8\xff\xe0 fictional schedule photo \x00\x01\xfe").decode()
MODEL_TEXT = json.dumps({
    "document_type": "schedule", "employer_name": "虛構咖啡", "hourly_wage": 196, "unreadable": [],
    "shifts": [{"date": "12-30", "start": "18:00", "end": "23:00"},
               {"date": "12-31", "start": "20:00", "end": "02:00"},
               {"date": "01-01", "start": "10:00", "end": "16:00"},
               {"date": "01-02", "start": "10:00", "end": "16:00"}],
}, ensure_ascii=False)
LINE_HOSTS = ("https://api.line.me/", "https://api-data.line.me/")
GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const calls = [], logs = [], forbidden = [];
const signed = (buf) => Array.from(buf).map((b) => (b > 127 ? b - 256 : b));
const unsigned = (bytes) => Buffer.from(bytes.map((b) => b & 255));
const answer = (code, text, bytes) => ({
  getResponseCode: () => code,
  getContentText: () => text,
  getContent: () => bytes || [],
  getBlob: () => ({ getBytes: () => bytes || [], getContentType: () => "image/jpeg" }),
  getHeaders: () => ({ "Content-Type": bytes ? "image/jpeg" : "application/json" }),
});
const props = {
  getProperty: (k) => (k in input.props ? input.props[k] : null),
  getProperties: () => ({ ...input.props }),
  setProperty: () => forbidden.push("setProperty"),
  setProperties: () => forbidden.push("setProperties"),
  deleteProperty: () => forbidden.push("deleteProperty"),
};
const ctx = {
  PropertiesService: { getScriptProperties: () => props },
  UrlFetchApp: {
    fetch: (url, params) => {
      calls.push({ url, params: params || {} });
      if (url.startsWith("https://api-data.line.me/v2/bot/message/")) return answer(200, "", signed(Buffer.from(input.image_b64, "base64")));
      if (url.startsWith("https://generativelanguage.googleapis.com/")) {
        const g = input.gemini;
        if (g.status === 0) throw new Error("Address unavailable");  // UrlFetchApp throws on a network failure
        return answer(g.status, JSON.stringify(g.status === 200 ? { candidates: [{ content: { parts: [{ text: g.text }] } }] } : { error: { code: g.status } }));
      }
      if (url === "https://api.line.me/v2/bot/chat/loading/start") return answer(202, "{}");
      if (url === "https://api.line.me/v2/bot/message/reply") return answer(200, "{}");
      return answer(404, "{}");
    },
  },
  Utilities: {
    Charset: { UTF_8: "UTF-8" },
    base64Encode: (data) => (typeof data === "string" ? Buffer.from(data, "utf8") : unsigned(data)).toString("base64"),
    base64EncodeWebSafe: (data) => (typeof data === "string" ? Buffer.from(data, "utf8") : unsigned(data)).toString("base64").replace(/\+/g, "-").replace(/\//g, "_"),
    newBlob: (data) => ({ getBytes: () => (typeof data === "string" ? signed(Buffer.from(data, "utf8")) : data), getDataAsString: () => (typeof data === "string" ? data : unsigned(data).toString("utf8")) }),
  },
  ContentService: {
    MimeType: { JSON: "application/json", TEXT: "text/plain" },
    createTextOutput: (s) => ({ s: s || "", setMimeType(m) { this.m = m; return this; } }),
  },
  CacheService: new Proxy({}, { get: () => () => { forbidden.push("CacheService"); return null; } }),
  console: { log: (...a) => logs.push(a.map(String).join(" ")), info: (...a) => logs.push(a.map(String).join(" ")),
             warn: (...a) => logs.push(a.map(String).join(" ")), error: (...a) => logs.push(a.map(String).join(" ")) },
  Logger: { log: (...a) => logs.push(a.map(String).join(" ")) },
  JSON, Date, Object, Array, String, Number, Math, RegExp, Error, encodeURIComponent, decodeURIComponent, parseInt, isNaN,
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const e = { parameter: input.k === null ? {} : { k: input.k }, postData: { contents: JSON.stringify(input.body), type: "application/json" } };
const out = ctx.doPost(e);
console.log(JSON.stringify({ calls, logs, forbidden, out: out ? out.s : null }));
"""


@pytest.fixture(scope="module")
def script(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("bot") / "line_bot.gs"
    subprocess.run([sys.executable, str(ROOT / "tools" / "build_line_bot.py"), str(out), "--site", SITE],
                   cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8")
    return out


def run(script: Path, events: list, k="hook-secret", props=PROPS, gemini=(200, MODEL_TEXT)) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    payload = {"props": props, "k": k, "image_b64": IMAGE_B64, "gemini": {"status": gemini[0], "text": gemini[1]},
               "body": {"destination": "Ubot", "events": events}}
    done = subprocess.run([node, "-e", HARNESS, str(script)], input=json.dumps(payload),
                          capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(done.stdout)


def event(message: dict | None = None, kind="message", source="user", redelivery=False) -> dict:
    e = {"type": kind, "mode": "active", "timestamp": 1766300000000, "webhookEventId": "01EV",
         "replyToken": "reply-token-1", "source": {"type": source, "userId": "U123"},
         "deliveryContext": {"isRedelivery": redelivery}}
    if source == "group":
        e["source"]["groupId"] = "C456"
    if message is not None:
        e["message"] = message
    return e


PHOTO = {"type": "image", "id": "m-42", "quoteToken": "q", "contentProvider": {"type": "line"}}


def headers(call) -> dict:
    return {k.lower(): v for k, v in (call["params"].get("headers") or {}).items()}


def payload(call) -> dict:
    return json.loads(call["params"]["payload"])


def replies(result) -> list[dict]:
    return [c for c in result["calls"] if c["url"] == "https://api.line.me/v2/bot/message/reply"]


def walk(node, key):
    """Every value stored under `key` anywhere in a JSON tree."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key:
                yield v
            yield from walk(v, key)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v, key)


def reply_text(result) -> str:
    return json.dumps([payload(c) for c in replies(result)], ensure_ascii=False)


def decode_fragment(uri: str) -> str:
    data = uri.split("#line=", 1)[1]
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8")


def assert_within_line_limits(result) -> None:
    for call in replies(result):
        body = payload(call)
        assert body["replyToken"] == "reply-token-1"
        assert 1 <= len(body["messages"]) <= 5
        assert headers(call)["authorization"] == "Bearer line-token-secret"
        for uri in walk(body, "uri"):
            assert len(uri) <= 10_000
        for label in walk(body, "label"):
            assert len(label) <= 20, label
        for alt in walk(body, "altText"):
            assert len(alt) <= 400
        for message in body["messages"]:
            if message["type"] == "text":
                assert len(message["text"]) <= 5000
            if message["type"] == "template" and message["template"]["type"] == "buttons":
                assert len(message["template"]["text"]) <= 160


def assert_nothing_kept_or_logged(result) -> None:
    assert result["forbidden"] == []
    logged = " ".join(result["logs"])
    for secret in (IMAGE_B64, "虛構咖啡", "line-token-secret", "gemini-key-secret", "hook-secret"):
        assert secret not in logged


def test_a_call_without_the_webhook_key_reaches_neither_line_nor_gemini(script):
    for k in (None, "wrong"):
        result = run(script, [event(PHOTO)], k=k)
        assert result["calls"] == [] and result["forbidden"] == []


def test_a_photo_goes_to_gemini_with_the_prompt_and_schema_the_photo_upload_uses(script):
    result = run(script, [event(PHOTO)])
    content = [c for c in result["calls"] if c["url"] == "https://api-data.line.me/v2/bot/message/m-42/content"]
    assert len(content) == 1 and headers(content[0])["authorization"] == "Bearer line-token-secret"
    gemini = [c for c in result["calls"] if c["url"].startswith("https://generativelanguage.googleapis.com/")]
    assert len(gemini) == 1
    assert gemini[0]["url"] == GEMINI.format(model=extraction.DEFAULT_MODEL)
    assert headers(gemini[0])["x-goog-api-key"] == "gemini-key-secret"
    assert payload(gemini[0]) == {
        "contents": [{"parts": [{"text": extraction.PROMPT},
                                {"inline_data": {"mime_type": "image/jpeg", "data": IMAGE_B64}}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                             "responseSchema": extraction.RESPONSE_SCHEMA},
    }
    assert result["calls"].index(content[0]) < result["calls"].index(gemini[0])


def test_the_reply_links_to_the_trial_with_geminis_json_in_the_fragment(script):
    result = run(script, [event(PHOTO)])
    assert result["calls"][-1]["url"] == "https://api.line.me/v2/bot/message/reply" and len(replies(result)) == 1
    links = [u for u in walk(payload(replies(result)[0]), "uri") if "#line=" in u]
    assert len(links) == 1 and links[0].startswith(SITE + "#line=")
    assert decode_fragment(links[0]) == MODEL_TEXT
    assert any("4" in t for t in walk(payload(replies(result)[0]), "text") if "#line=" not in t)
    assert_within_line_limits(result)
    assert_nothing_kept_or_logged(result)


def test_only_line_and_gemini_are_called_and_the_key_stays_out_of_addresses(script):
    result = run(script, [event(PHOTO)])
    for call in result["calls"]:
        assert call["url"].startswith(LINE_HOSTS + ("https://generativelanguage.googleapis.com/",)), call["url"]
        assert "secret" not in call["url"]


def test_another_model_can_be_set_in_the_script_properties(script):
    result = run(script, [event(PHOTO)], props=PROPS | {"GEMINI_MODEL": "gemini-test-model"})
    assert any(c["url"] == GEMINI.format(model="gemini-test-model") for c in result["calls"])


def test_the_waiting_animation_is_shown_in_a_one_to_one_chat_only(script):
    loading = "https://api.line.me/v2/bot/chat/loading/start"
    one = run(script, [event(PHOTO)])
    shown = [c for c in one["calls"] if c["url"] == loading]
    assert len(shown) == 1 and payload(shown[0])["chatId"] == "U123"
    assert 5 <= payload(shown[0])["loadingSeconds"] <= 60 and payload(shown[0])["loadingSeconds"] % 5 == 0
    group = run(script, [event(PHOTO, source="group")])
    assert not [c for c in group["calls"] if c["url"] == loading] and len(replies(group)) == 1


def test_when_gemini_fails_the_reply_says_so_and_points_to_the_form(script):
    for gemini in ((500, ""), (200, "抱歉，我無法判讀"), (200, "[1, 2]")):
        result = run(script, [event(PHOTO)], gemini=gemini)
        assert len(replies(result)) == 1, gemini
        assert "#line=" not in reply_text(result) and SITE in reply_text(result), gemini
        assert_within_line_limits(result)
        assert_nothing_kept_or_logged(result)


def test_a_busy_service_is_not_blamed_on_the_photo(script):
    for gemini in ((500, ""), (429, ""), (0, "")):
        said = reply_text(run(script, [event(PHOTO)], gemini=gemini))
        assert "忙線" in said and "再拍" not in said, gemini
    unreadable = reply_text(run(script, [event(PHOTO)], gemini=(200, "抱歉，我無法判讀")))
    assert "再拍" in unreadable and "忙線" not in unreadable


def test_gemini_is_given_less_time_than_the_reply_token_lives(script):
    [call] = [c for c in run(script, [event(PHOTO)])["calls"] if c["url"].startswith("https://generativelanguage")]
    assert call["params"]["timeoutSeconds"] <= 45


def test_anything_but_a_photo_or_text_is_told_what_to_send_in_a_one_to_one_chat(script):
    for message in ({"type": "sticker", "id": "s1", "packageId": "1", "stickerId": "1"},
                    {"type": "file", "id": "f1", "fileName": "班表.pdf", "fileSize": 100}, {"type": "audio", "id": "a1"}):
        result = run(script, [event(message)])
        assert len(replies(result)) == 1 and "照片" in reply_text(result) and "PDF" in reply_text(result)
        assert_within_line_limits(result)
        assert_nothing_kept_or_logged(result)
        assert run(script, [event(message, source="group")])["calls"] == []


def test_a_schedule_too_long_for_one_link_asks_for_smaller_photos(script):
    many = json.loads(MODEL_TEXT) | {"shifts": [{"date": f"{m:02d}-{d:02d}", "start": "09:00", "end": "18:00", "break_minutes": 60}
                                                for m in range(1, 13) for d in range(1, 29)]}
    result = run(script, [event(PHOTO)], gemini=(200, json.dumps(many, ensure_ascii=False)))
    assert len(replies(result)) == 1 and "#line=" not in reply_text(result)
    assert_within_line_limits(result)


def test_a_text_message_gets_help_with_camera_and_album_buttons(script):
    result = run(script, [event({"type": "text", "id": "t1", "text": "你好", "quoteToken": "q"})])
    assert [c["url"] for c in result["calls"]] == ["https://api.line.me/v2/bot/message/reply"]
    body = payload(replies(result)[0])
    actions = {a["type"] for a in walk(body, "action")}
    assert {"camera", "cameraRoll"} <= actions
    assert SITE in reply_text(result)
    assert_within_line_limits(result)


def test_asking_about_privacy_says_the_photo_is_not_kept(script):
    result = run(script, [event({"type": "text", "id": "t2", "text": "隱私", "quoteToken": "q"})])
    said = reply_text(result)
    assert "不會保存" in said and "Google" in said
    assert all(word in said for word in ("應發金額", "雇主名稱", "月薪"))
    assert_within_line_limits(result)


def test_redeliveries_other_events_and_lines_own_check_are_left_alone(script):
    assert run(script, [event(PHOTO, redelivery=True)])["calls"] == []
    assert run(script, [event(kind="follow")])["calls"] == []
    sticker = run(script, [event({"type": "sticker", "id": "s1", "packageId": "1", "stickerId": "1"})])
    assert all(c["url"] == "https://api.line.me/v2/bot/message/reply" for c in sticker["calls"])
    verify = run(script, [])
    assert verify["calls"] == [] and verify["out"] is not None


def test_a_payslip_without_daily_times_asks_for_them_and_still_links_the_wage(script):
    payslip = {"document_type": "payslip", "employer_name": "虛構便利商店", "shifts": [], "hourly_wage": 183,
               "gross_pay": 3020, "pay_period_start": "113/10/01", "pay_period_end": "113/10/31", "unreadable": []}
    text = json.dumps(payslip, ensure_ascii=False)
    result = run(script, [event(PHOTO)], gemini=(200, text))
    assert len(replies(result)) == 1
    links = [u for u in walk(payload(replies(result)[0]), "uri") if "#line=" in u]
    assert len(links) == 1 and decode_fragment(links[0]) == text
    said = " ".join(t for t in walk(payload(replies(result)[0]), "text") if "#line=" not in t)
    assert "0 筆" not in said and "183" in said
    assert "上班" in said and "打卡" in said and "補" in said
    assert_within_line_limits(result)
    assert_nothing_kept_or_logged(result)


def test_a_network_failure_on_the_way_to_gemini_still_gets_an_answer(script):
    result = run(script, [event(PHOTO)], gemini=(0, ""))
    assert len(replies(result)) == 1
    assert "#line=" not in reply_text(result) and SITE in reply_text(result)
    assert_nothing_kept_or_logged(result)


def test_the_reply_says_gemini_reads_the_photo_and_the_link_holds_what_it_read(script):
    said = reply_text(run(script, [event(PHOTO)]))
    assert "Gemini" in said and "不保存" in said and "轉傳" in said
    assert "只用來讀出日期和時間" not in said

