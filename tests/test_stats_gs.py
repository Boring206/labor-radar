"""The Apps Script counter for the online trial keeps the same counts as the server's stats store,
and nothing else. Runs tools/static/stats.gs in Node with stand-ins for the Apps Script services."""

import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from labor_radar import stats

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "static" / "stats.gs"
HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const store = {};
const props = { getProperty: (k) => (k in store ? store[k] : null), setProperty: (k, v) => { store[k] = String(v); },
  setProperties: (o) => { for (const k in o) store[k] = String(o[k]); }, getProperties: () => ({ ...store }) };
const ctx = {
  PropertiesService: { getScriptProperties: () => props },
  LockService: { getScriptLock: () => ({ waitLock() {}, tryLock() { return true; }, releaseLock() {} }) },
  ContentService: { MimeType: { JSON: "application/json" },
    createTextOutput: (s) => ({ s, setMimeType(m) { this.m = m; return this; } }) },
  JSON, Date, Object, Array, String, Number, Math,
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const out = [];
for (const body of JSON.parse(fs.readFileSync(0, "utf8"))) {
  const r = body === null ? ctx.doGet({ parameter: {} }) : ctx.doPost({ postData: { contents: body, type: "text/plain" } });
  out.push({ body: JSON.parse(r.s), mime: r.m });
}
console.log(JSON.stringify({ out, store }));
"""


def run(*bodies):
    """None means a GET; a string is a POST body. Returns each JSON answer and the stored properties."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    done = subprocess.run([node, "-e", HARNESS, str(SCRIPT)], input=json.dumps(list(bodies)),
                          capture_output=True, text=True, encoding="utf-8", check=True)
    result = json.loads(done.stdout)
    assert all(r["mime"] == "application/json" for r in result["out"])
    return [r["body"] for r in result["out"]], result["store"]


def post(**event):
    return json.dumps(event)


def test_a_new_counter_reads_zero_in_the_shape_the_page_already_shows():
    (empty,), _ = run(None)
    assert empty == {"checks": 0, "feedback": dict.fromkeys(stats.UNDERSTOOD, 0),
                     "stuck": dict.fromkeys(stats.STUCK, 0), "since": date.today().isoformat()}


def test_checks_and_feedback_are_counted():
    answers, _ = run(post(event="check"), post(event="check"),
                     post(event="feedback", understood="clear", stuck="wage"),
                     post(event="feedback", understood="clear"), None)
    assert answers[:4] == [{"ok": True}] * 4
    final = answers[-1]
    assert final["checks"] == 2
    assert final["feedback"] == {"clear": 2, "partly": 0, "unclear": 0}
    assert final["stuck"]["wage"] == 1 and sum(final["stuck"].values()) == 1


@pytest.mark.parametrize("body", [
    "not json", json.dumps([1]), post(event="hack"), post(event="feedback", understood="maybe"),
    post(event="feedback", understood="clear", stuck="boss"), post(event="feedback"),
    post(event="check", name="林小美"), post(event="feedback", understood="clear", note="老闆很兇"),
])
def test_anything_else_is_refused_and_changes_nothing(body):
    answers, _ = run(body, None)
    assert answers[0] == {"ok": False}
    assert answers[1]["checks"] == 0 and sum(answers[1]["feedback"].values()) == 0


def test_only_counts_and_the_start_date_are_stored():
    _, store = run(post(event="check"), post(event="feedback", understood="partly", stuck="none"),
                   post(event="feedback", understood="clear", note="老闆很兇"))
    for key, value in store.items():
        assert value.isdigit() or value == date.today().isoformat(), (key, value)
    assert "老闆" not in json.dumps(store, ensure_ascii=False)
