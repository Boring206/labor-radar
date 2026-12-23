// 勞權雷達 LINE 官方帳號機器人（Google Apps Script Web App）。
// 請用 tools/build_line_bot.py 產生部署檔，不要直接編輯或填入任何真實金鑰。
// 不保存任何照片、訊息內容、模型輸出或金鑰，也不寫入屬性、快取或紀錄。

var SITE = __SITE__;
var DEFAULT_MODEL = __DEFAULT_MODEL__;
var PROMPT = __PROMPT__;
var RESPONSE_SCHEMA = __RESPONSE_SCHEMA__;
var MAX_LINK_LENGTH = 10000;
// LINE 的回覆代碼約一分鐘就失效，UrlFetchApp 預設卻會等六分鐘；讀太久就先回覆，不要讓勞工等不到任何訊息。
var GEMINI_TIMEOUT_SECONDS = 40;

function okResponse() {
  return ContentService.createTextOutput("OK").setMimeType(ContentService.MimeType.TEXT);
}

function parseJson(text) {
  try {
    return JSON.parse(text);
  } catch (err) {
    return null;
  }
}

function helpQuickReply() {
  return {
    items: [
      { type: "action", action: { type: "camera", label: "拍照" } },
      { type: "action", action: { type: "cameraRoll", label: "從相簿選" } }
    ]
  };
}

function replyLine(replyToken, lineToken, messages) {
  UrlFetchApp.fetch("https://api.line.me/v2/bot/message/reply", {
    method: "post",
    contentType: "application/json",
    headers: { Authorization: "Bearer " + lineToken },
    payload: JSON.stringify({ replyToken: replyToken, messages: messages }),
    muteHttpExceptions: true
  });
}

function replyFailure(replyToken, lineToken) {
  replyLine(replyToken, lineToken, [{
    type: "text",
    text: "這張照片讀不出來。請在光線充足的地方，讓整張班表入鏡再拍一次；也可以直接到網頁填：" + SITE,
    quickReply: helpQuickReply()
  }]);
}

// 照片沒有問題，是讀照片的服務或網路出錯：不要叫人重拍。
function replyBusy(replyToken, lineToken) {
  replyLine(replyToken, lineToken, [{
    type: "text",
    text: "讀照片的服務現在忙線，不是你的照片有問題。請過幾分鐘再傳一次；也可以直接到網頁填：" + SITE,
    quickReply: helpQuickReply()
  }]);
}

function startLoading(userId, lineToken) {
  try {
    UrlFetchApp.fetch("https://api.line.me/v2/bot/chat/loading/start", {
      method: "post",
      contentType: "application/json",
      headers: { Authorization: "Bearer " + lineToken },
      payload: JSON.stringify({ chatId: userId, loadingSeconds: 60 }),
      muteHttpExceptions: true
    });
  } catch (err) {
    // 載入動畫失敗不影響主要流程
  }
}

function fetchImageBase64(messageId, lineToken) {
  var url = "https://api-data.line.me/v2/bot/message/" + encodeURIComponent(messageId) + "/content";
  var res;
  try {
    res = UrlFetchApp.fetch(url, {
      method: "get",
      headers: { Authorization: "Bearer " + lineToken },
      muteHttpExceptions: true
    });
  } catch (err) {
    return null; // 網路逾時等例外：回覆失敗訊息，不要讓勞工等不到回覆
  }
  if (res.getResponseCode() !== 200) return null;
  return Utilities.base64Encode(res.getContent());
}

// 回傳 { busy: true } 代表服務或網路出錯；{ text } 是模型的回答，讀不出內容時是 null。
function callGemini(imageBase64, model, geminiKey) {
  var url = "https://generativelanguage.googleapis.com/v1beta/models/" + encodeURIComponent(model) + ":generateContent";
  var body = {
    contents: [{
      parts: [
        { text: PROMPT },
        { inline_data: { mime_type: "image/jpeg", data: imageBase64 } }
      ]
    }],
    generationConfig: {
      temperature: 0,
      responseMimeType: "application/json",
      responseSchema: RESPONSE_SCHEMA
    }
  };
  var res;
  try {
    res = UrlFetchApp.fetch(url, {
      method: "post",
      contentType: "application/json",
      headers: { "x-goog-api-key": geminiKey },
      payload: JSON.stringify(body),
      timeoutSeconds: GEMINI_TIMEOUT_SECONDS,
      muteHttpExceptions: true
    });
  } catch (err) {
    return { busy: true };
  }
  if (res.getResponseCode() !== 200) return { busy: true };
  var data = parseJson(res.getContentText());
  if (!data || !Array.isArray(data.candidates) || !data.candidates.length) return { text: null };
  var content = data.candidates[0].content;
  if (!content || !Array.isArray(content.parts) || !content.parts.length) return { text: null };
  var text = content.parts[0].text;
  return { text: typeof text === "string" ? text : null };
}

function handleImage(ev, props) {
  var lineToken = props.getProperty("LINE_TOKEN");
  var geminiKey = props.getProperty("GEMINI_API_KEY");
  var model = props.getProperty("GEMINI_MODEL") || DEFAULT_MODEL;
  if (!lineToken || !geminiKey) {
    if (lineToken) replyBusy(ev.replyToken, lineToken);
    return;
  }
  if (ev.source && ev.source.type === "user" && ev.source.userId) {
    startLoading(ev.source.userId, lineToken);
  }
  var imageBase64 = fetchImageBase64(ev.message.id, lineToken);
  if (!imageBase64) {
    replyBusy(ev.replyToken, lineToken);
    return;
  }
  var answer = callGemini(imageBase64, model, geminiKey);
  if (answer.busy) {
    replyBusy(ev.replyToken, lineToken);
    return;
  }
  var modelText = answer.text;
  if (!modelText) {
    replyFailure(ev.replyToken, lineToken);
    return;
  }
  var parsed = parseJson(modelText);
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed) || !Array.isArray(parsed.shifts)) {
    replyFailure(ev.replyToken, lineToken);
    return;
  }
  var link = SITE + "#line=" + Utilities.base64EncodeWebSafe(modelText, Utilities.Charset.UTF_8);
  if (link.length > MAX_LINK_LENGTH) {
    replyLine(ev.replyToken, lineToken, [{
      type: "text",
      text: "照片上的班太多，一個連結放不下。請一次拍一週或半個月，分別傳給我；每個連結會各自打開一份檢查。"
    }]);
    return;
  }
  var wageNote = (typeof parsed.hourly_wage === "number" && parsed.hourly_wage > 0)
    ? "，時薪 " + parsed.hourly_wage + " 元"
    : "";
  // A payslip often has only total hours; the check needs each shift's date and times.
  var summary = parsed.shifts.length
    ? "讀到 " + parsed.shifts.length + " 筆班次" + wageNote + "。點下面的按鈕，在網頁上確認內容後按「開始健檢」。"
    : "這張照片沒有每天的上班時間（薪資單通常只寫總時數）。"
      + (wageNote ? "讀到的時薪 " + parsed.hourly_wage + " 元已經放進連結。" : "")
      + "健檢要用每次上班的日期和時間：請再傳班表或打卡紀錄的照片，或點下面的按鈕，在網頁上補上每次上班的時間。";
  replyLine(ev.replyToken, lineToken, [
    { type: "text", text: summary },
    {
      type: "template",
      altText: "打開勞權雷達確認班表",
      template: {
        type: "buttons",
        text: "照片交給 Google Gemini 讀出班表，我們不保存照片。讀到的內容就在下面的連結裡，請不要轉傳。",
        actions: [{ type: "uri", label: "確認並檢查", uri: link }]
      }
    }
  ]);
}

function handleText(ev, props) {
  var lineToken = props.getProperty("LINE_TOKEN");
  if (!lineToken) return;
  var text = typeof ev.message.text === "string" ? ev.message.text : "";
  var replyMsg = text.indexOf("隱私") >= 0
    ? "照片只交給 Google Gemini，讀出日期、上下班和休息時間、時薪或月薪、應發金額、薪資期間、你的姓名和雇主名稱。我們不會保存照片，也不會保存讀到的內容；Google 會依它的條款短期留存紀錄。讀到的內容放在連結裡，只有你點開時才在你的手機上計算，所以請不要把連結轉傳給別人。傳照片前，可以先遮住身分證字號、銀行帳號這類用不到的個資。"
    : "把班表、打卡紀錄或薪資單拍照傳給我，我會讀出上班時間，幫你檢查薪水有沒有被少算。\n也可以直接到網頁填：" + SITE;
  replyLine(ev.replyToken, lineToken, [{
    type: "text",
    text: replyMsg,
    quickReply: helpQuickReply()
  }]);
}

// 貼圖、語音、影片、檔案和位置都讀不了。群組裡不回，免得每張貼圖都跳出來說話。
function handleOther(ev, props) {
  var lineToken = props.getProperty("LINE_TOKEN");
  if (!lineToken || !ev.source || ev.source.type !== "user") return;
  replyLine(ev.replyToken, lineToken, [{
    type: "text",
    text: "我目前只看得懂照片。班表或薪資單是 PDF 的話，請先截圖，再用照片傳給我；也可以直接到網頁填：" + SITE,
    quickReply: helpQuickReply()
  }]);
}

function doPost(e) {
  var props = PropertiesService.getScriptProperties();
  var webhookKey = props.getProperty("WEBHOOK_KEY");
  var key = e && e.parameter ? e.parameter.k : null;
  if (!webhookKey || key !== webhookKey) return okResponse();

  var raw = e && e.postData ? e.postData.contents : null;
  var body = parseJson(raw);
  if (!body || !Array.isArray(body.events)) return okResponse();

  for (var i = 0; i < body.events.length; i++) {
    var ev = body.events[i];
    if (!ev || (ev.deliveryContext && ev.deliveryContext.isRedelivery === true)) continue;
    if (ev.type !== "message" || !ev.message || !ev.replyToken) continue;
    if (ev.message.type === "image") {
      handleImage(ev, props);
    } else if (ev.message.type === "text") {
      handleText(ev, props);
    } else {
      handleOther(ev, props);
    }
  }
  return okResponse();
}
