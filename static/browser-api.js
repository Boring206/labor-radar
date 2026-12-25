// Static build only. Answers the page's /api/* requests inside the browser: the rule engine runs in
// Pyodide in a Web Worker, so a schedule and a wage never leave the device. Loaded before app.js.
// The site's files may live on a CDN apart from the page, so every path is resolved from this script.
(() => {
  const SITE = new URL("..", document.currentScript.src);
  const UNDERSTOOD = new Set(["clear", "partly", "unclear"]);
  const STUCK = new Set(["hours", "wage", "holiday", "result", "next_step", "none"]);
  const WAIT = {
    "zh-TW": "第一次要下載計算程式，網路慢時會久一點，請不要關掉…",
    vi: "Lần đầu cần tải chương trình tính toán. Mạng chậm thì sẽ lâu hơn một chút, xin đừng đóng trang này…",
    id: "Pertama kali perlu mengunduh program penghitung. Kalau jaringan lambat, akan sedikit lebih lama. Jangan tutup halaman ini…",
    th: "ครั้งแรกต้องดาวน์โหลดโปรแกรมคำนวณ ถ้าเน็ตช้าจะใช้เวลานานขึ้น กรุณาอย่าปิดหน้านี้…",
  };
  const realFetch = window.fetch.bind(window);
  const workerUrl = new URL("static/engine-worker.js?v=2", SITE);
  const workerSource = URL.createObjectURL(new Blob([`import "${workerUrl}";`], { type: "text/javascript" }));
  const pending = new Map();
  let worker = null;
  let ready = false;
  let nextId = 0;

  // A download that fails on a weak connection leaves a worker that can never answer: whoever is waiting is
  // told now, and the next check starts a fresh one.
  const giveUp = (error) => {
    worker?.terminate();
    worker = null;
    ready = false;
    for (const settle of pending.values()) settle({ error });
    pending.clear();
  };
  const startWorker = () => {
    worker = new Worker(workerSource, { type: "module" });
    worker.onerror = (event) => giveUp(event.message || "the check engine could not be loaded");
    worker.onmessage = ({ data }) => {
      if (data.broken) return giveUp(data.broken);
      if (data.ready) ready = true;
      const settle = pending.get(data.id);
      if (settle) { pending.delete(data.id); settle(data); }
    };
  };
  startWorker();
  const askWorker = (payload) => new Promise((settle) => {
    if (!worker) startWorker();
    const id = ++nextId;
    pending.set(id, settle);
    worker.postMessage({ id, ...payload });
  });
  const ask = (record, lang, markdown) => askWorker({ record, lang, markdown });
  const askDraft = (text, today) => askWorker({ kind: "draft", text, today });

  const toast = (lang) => {
    if (ready) return () => {};
    const note = Object.assign(document.createElement("div"), { textContent: WAIT[lang] ?? WAIT["zh-TW"] });
    note.setAttribute("role", "status");
    note.style.cssText = "position:fixed;left:50%;top:1rem;transform:translateX(-50%);z-index:9999;background:#034A9E;color:#fff;padding:.7rem 1.2rem;border-radius:999px;font-weight:700;box-shadow:0 6px 24px rgba(0,0,0,.2);width:max-content;max-width:90vw;text-align:center";
    document.body.append(note);
    return () => note.remove();
  };

  const respond = (status, body) => new Response(typeof body === "string" ? body : JSON.stringify(body), {
    status, headers: { "Content-Type": typeof body === "string" ? "text/plain; charset=utf-8" : "application/json" },
  });

  let metaPromise = null;
  const getMeta = () => (metaPromise ??= realFetch(new URL("api/meta.json", SITE))
    .then((r) => (r.ok ? r.json() : null))
    .catch(() => null)
    .then((meta) => { if (!meta) metaPromise = null; return meta; }));  // lost on the way: the next caller asks again

  const sendEvent = (statsUrl, event) => {
    realFetch(statsUrl, {
      method: "POST",
      mode: "no-cors",
      headers: { "Content-Type": "text/plain;charset=utf-8" },
      body: JSON.stringify(event),
    }).catch(() => {});
  };

  const parseFeedback = (raw) => {
    let data;
    try { data = JSON.parse(String(raw ?? "")); } catch { return null; }
    if (!data || typeof data !== "object" || Array.isArray(data)) return null;
    if (Object.keys(data).some((k) => k !== "understood" && k !== "stuck")) return null;
    if (!UNDERSTOOD.has(data.understood)) return null;
    if (data.stuck !== undefined && data.stuck !== null && !STUCK.has(data.stuck)) return null;
    const event = { event: "feedback", understood: data.understood };
    if (data.stuck) event.stuck = data.stuck;
    return event;
  };

  window.fetch = async (input, init = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url, location.href);
    if (url.origin !== location.origin || !url.pathname.startsWith("/api/")) return realFetch(input, init);
    const path = url.pathname;
    const method = (init.method || (typeof input !== "string" && input.method) || "GET").toUpperCase();
    if (path === "/api/meta") {
      const meta = await getMeta();
      return meta ? respond(200, meta) : respond(503, { detail: ["meta unavailable"] });
    }
    const i18n = path.match(/^\/api\/i18n\/([\w-]+)$/);
    if (i18n) {
      const catalog = await realFetch(new URL(`api/i18n/${i18n[1]}.json`, SITE));
      return catalog.ok ? catalog : realFetch(new URL("api/i18n/zh-TW.json", SITE));
    }
    if (path === "/api/check" || path === "/api/check.md") {
      const lang = url.searchParams.get("lang") || "zh-TW";
      const done = toast(lang);
      const answer = await ask(String(init.body), lang, path.endsWith(".md"));
      done();
      if (answer.error) return respond(ready ? 500 : 503, { detail: [answer.error] });  // 503: the engine never arrived
      const out = JSON.parse(answer.out);
      if (path === "/api/check" && out.status === 200 && url.searchParams.get("count") !== "false") {
        const meta = await getMeta();
        if (meta?.stats_url) sendEvent(meta.stats_url, { event: "check" });
      }
      return respond(out.status, out.body);
    }
    if (path === "/api/draft" && method === "POST") {
      const text = typeof init.body === "string" ? init.body : String(init.body ?? "");
      if (new TextEncoder().encode(text).length > 20000) return respond(413, { detail: ["draft is larger than 20,000 bytes"] });
      const done = toast(localStorage.getItem("lang") || "zh-TW");
      const answer = await askDraft(text, url.searchParams.get("today") || "");
      done();
      if (answer.error) return respond(503, { detail: [answer.error] });
      const out = JSON.parse(answer.out);
      return respond(out.status, out.body);
    }
    if (path === "/api/feedback" && method === "POST") {
      const meta = await getMeta();
      if (!meta?.stats_url) return respond(404, { detail: ["not available in the online trial"] });
      const event = parseFeedback(init.body);
      if (!event) return respond(422, { detail: ["invalid feedback"] });
      sendEvent(meta.stats_url, event);
      return new Response(null, { status: 204 });
    }
    if (path === "/api/stats" && method === "GET") {
      const meta = await getMeta();
      if (!meta?.stats_url) return respond(404, { detail: ["not available in the online trial"] });
      try {
        const res = await realFetch(meta.stats_url);
        if (!res.ok) return respond(503, { detail: ["stats unavailable"] });
        return respond(200, await res.json());
      } catch {
        return respond(503, { detail: ["stats unavailable"] });
      }
    }
    return respond(404, { detail: ["not available in the online trial"] });
  };
})();
