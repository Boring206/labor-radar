// 匿名試用統計（Google Apps Script Web App）。只保存計數與起始日期，不存任何班表、姓名、金額、自由文字、IP 或單筆時間。
// 部署方式：在 script.google.com 建立專案貼上本檔，選擇 Deploy > New deployment > Web app，
// Execute as: Me，Who has access: Anyone；將產生的 /exec 網址傳給 build_static.py --stats-url。

var UNDERSTOOD = ["clear", "partly", "unclear"];
var STUCK = ["hours", "wage", "holiday", "result", "next_step", "none"];

function today() {
  var d = new Date();
  var m = d.getMonth() + 1;
  var day = d.getDate();
  return d.getFullYear() + "-" + (m < 10 ? "0" : "") + m + "-" + (day < 10 ? "0" : "") + day;
}

function jsonResponse(data) {
  return ContentService.createTextOutput(JSON.stringify(data))
    .setMimeType(ContentService.MimeType.JSON);
}

function readCount(props, key) {
  var raw = props.getProperty(key);
  return raw === null ? 0 : Number(raw);
}

function bump(props, key) {
  props.setProperty(key, String(readCount(props, key) + 1));
}

function parseEvent(raw) {
  if (typeof raw !== "string") return null;
  var data;
  try {
    data = JSON.parse(raw);
  } catch (err) {
    return null;
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) return null;
  var keys = Object.keys(data);
  if (data.event === "check") {
    return keys.length === 1 ? { event: "check" } : null;
  }
  if (data.event === "feedback") {
    for (var i = 0; i < keys.length; i++) {
      var k = keys[i];
      if (k !== "event" && k !== "understood" && k !== "stuck") return null;
    }
    if (UNDERSTOOD.indexOf(data.understood) < 0) return null;
    if (data.stuck !== undefined && data.stuck !== null && STUCK.indexOf(data.stuck) < 0) {
      return null;
    }
    return { event: "feedback", understood: data.understood, stuck: data.stuck || null };
  }
  return null;
}

function doGet(e) {
  var lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    var props = PropertiesService.getScriptProperties();
    var feedback = {};
    for (var i = 0; i < UNDERSTOOD.length; i++) {
      var u = UNDERSTOOD[i];
      feedback[u] = readCount(props, "feedback." + u);
    }
    var stuck = {};
    for (var j = 0; j < STUCK.length; j++) {
      var s = STUCK[j];
      stuck[s] = readCount(props, "stuck." + s);
    }
    return jsonResponse({
      checks: readCount(props, "checks"),
      feedback: feedback,
      stuck: stuck,
      since: props.getProperty("since") || today(),
    });
  } finally {
    lock.releaseLock();
  }
}

function doPost(e) {
  var raw = e && e.postData ? e.postData.contents : null;
  var event = parseEvent(raw);
  if (!event) return jsonResponse({ ok: false });

  var lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    var props = PropertiesService.getScriptProperties();
    if (!props.getProperty("since")) {
      props.setProperty("since", today());
    }
    if (event.event === "check") {
      bump(props, "checks");
    } else {
      bump(props, "feedback." + event.understood);
      if (event.stuck) {
        bump(props, "stuck." + event.stuck);
      }
    }
    return jsonResponse({ ok: true });
  } finally {
    lock.releaseLock();
  }
}
