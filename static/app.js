const WEEKDAYS = ["unknown", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const FEEDBACK_UNDERSTOOD = ["clear", "partly", "unclear"];
const FEEDBACK_STUCK = ["hours", "wage", "holiday", "result", "next_step", "none"];
let strings = {};
let meta = null;
let lastStats = null;
let lang = localStorage.getItem("lang") || "zh-TW";

const $ = (id) => document.getElementById(id);
const tr = (key, params = {}) =>
  (strings[key] ?? key).replace(/\{(\w+)\}/g, (_, name) => params[name] ?? "");
const el = (tag, attrs = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else node.setAttribute(k, v);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
};

// **word** marks the highlighted words of a headline; a newline is a line break. Everything else stays text.
function richText(text) {
  const escaped = text.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  return escaped.replace(/\*\*(.+?)\*\*/g, "<mark>$1</mark>").replace(/\n/g, "<br>");
}

const fetchJson = async (path) => {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response.json();
};
// The page is blank and dead without these files, and a weak connection drops one now and then: ask once more.
const fetchTwice = (path) => fetchJson(path).catch(async () => {
  await new Promise((done) => setTimeout(done, 1000));
  return fetchJson(path);
});
const fetchStrings = () => fetchTwice(`/api/i18n/${lang}`);

async function loadStrings(loading = fetchStrings()) {
  strings = await loading;
  document.documentElement.lang = lang;
  document.querySelectorAll("[data-i18n]").forEach((node) => {
    const text = tr(node.dataset.i18n);
    if (node.hasAttribute("data-rich")) node.innerHTML = richText(text);
    else node.textContent = node.hasAttribute("data-strip-number") ? text.replace(/^\s*\d+[.．、]\s*/, "") : text;
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((node) => { node.placeholder = tr(node.dataset.i18nPlaceholder); });
  document.querySelectorAll("[data-i18n-label]").forEach((node) => { node.dataset.label = tr(node.dataset.i18nLabel); });
  document.querySelectorAll("select[data-options]").forEach((select) => {
    const current = select.value;
    select.replaceChildren(...select.dataset.values.split(",").map((value) =>
      el("option", { value, text: tr(`${select.dataset.options}.${value}`) })));
    if (current) select.value = current;
  });
  const week = $("week_starts_on");
  const currentWeek = week.value || "unknown";
  week.replaceChildren(...WEEKDAYS.map((d) => el("option", { value: d, text: tr(`ui.weekday.${d}`) })));
  week.value = currentWeek;
  const info = meta.languages.find((l) => l.code === lang);
  $("draft-banner").hidden = !info?.draft;
  $("draft-banner").textContent = tr("ui.draft_banner");
  updateShiftHours();
  renderStats();
  renderJobs();
  renderPlaced();
}

function renderStats() {
  $("stats-count").hidden = !lastStats;
  if (lastStats) $("stats-count").textContent = tr("ui.stats.count", { n: lastStats.checks.toLocaleString("en-US"), since: lastStats.since });
}

async function loadStats() {
  if (!meta.stats) return;
  const response = await fetch("/api/stats").catch(() => null);
  lastStats = response?.ok ? await response.json() : null;
  renderStats();
}

// Minutes from clocking in to clocking out, as the engine counts them: an end before the start runs past midnight.
// The same time twice is 0, a slip of the finger and not a shift.
function shiftSpan(row) {
  const value = (name) => row.querySelector(`[name=${name}]`).value;
  const [start, end] = [value("start"), value("end")];
  if (!start || !end) return null;
  const toMin = (t) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
  let span = toMin(end) - toMin(start);
  if (span < 0) span += 24 * 60;
  return span;
}

function shiftMinutes(row) {
  const span = shiftSpan(row);
  return span === null ? null : Math.max(0, span - Number(row.querySelector("[name=break_minutes]").value || 0));
}

const fmtHours = (minutes) => String(Math.round((minutes / 60) * 100) / 100);

function updateShiftHours() {
  if (!$("shift-total")) return;
  const rows = [...$("shift-rows").querySelectorAll("tr")];
  let total = 0, counted = 0;
  for (const row of rows) {
    const minutes = shiftMinutes(row);
    row.querySelector("td.hours").textContent = minutes === null ? "—" : fmtHours(minutes);
    if (minutes !== null && row.querySelector("[name=date]").value) { total += minutes; counted += 1; }
  }
  $("shift-total").textContent = counted ? tr("ui.shift.total", { count: counted, hours: fmtHours(total) }) : "";
}

function shiftRow(shift = { date: "", start: "", end: "", break_minutes: 0 }) {
  const input = (type, name, value, limits = {}) => el("input", { type, name, value: value ?? "", ...limits });
  const { min, max } = $("period_start");  // without them the year box takes six digits
  const remove = el("button", { type: "button", class: "link", "data-i18n": "ui.remove", text: tr("ui.remove") });
  const cell = (key, child) => el("td", { "data-label": tr(key), "data-i18n-label": key }, child);
  const row = el("tr", {},
    cell("ui.shift.date", input("date", "date", shift.date, { min, max })),
    cell("ui.shift.start", input("time", "start", shift.start)),
    cell("ui.shift.end", input("time", "end", shift.end)),
    cell("ui.shift.break", input("number", "break_minutes", shift.break_minutes ?? 0)),
    el("td", { class: "hours", "data-label": tr("ui.shift.hours"), "data-i18n-label": "ui.shift.hours" }),
    el("td", {}, remove));
  remove.addEventListener("click", () => { row.remove(); updateShiftHours(); formEdited(); });
  row.addEventListener("input", updateShiftHours);
  return row;
}

// The page shows one company at a time. Its boxes are the truth for that company, so `jobs` is brought up to date from
// them before anything reads it.
let jobs = [recordJob(BLANK_RECORD)];
let current = 0;
let jsonEdited = false;  // whether the JSON was changed after the form was

function readJob() {
  const job = { json: $("json").value, jsonEdited, slips: jobs[current].slips };
  for (const box of [...TEXT_BOXES, ...FIELDS]) job[box] = $(box).value;
  for (const box of CHECK_BOXES) job[box] = $(box).checked;
  job.rows = [...$("shift-rows").querySelectorAll("tr")].map((row) => Object.fromEntries(
    ["date", "start", "end", "break_minutes"].map((name) => [name, row.querySelector(`[name=${name}]`).value])));
  return job;
}

function allJobs() {
  jobs[current] = { ...readJob(), guessed: jobs[current].guessed };
  return jobs;
}

function showJob(n) {
  const job = jobs[n];
  current = n;
  for (const box of [...TEXT_BOXES, ...FIELDS]) $(box).value = job[box];
  for (const box of CHECK_BOXES) $(box).checked = job[box];
  $("shift-rows").replaceChildren(...job.rows.map(shiftRow));
  $("json").value = job.json;
  jsonEdited = job.jsonEdited;
  updateShiftHours();
  renderJobs();
}

const employerName = (n) => (n === current ? $("employer_name").value : jobs[n].employer_name).trim();
const jobLabel = (n, name = employerName(n)) =>
  tr(name && name !== "—" ? "ui.jobs.name" : "ui.jobs.unnamed", { n: n + 1, name });
const aboutJob = (n) => (jobs.length > 1 ? jobLabel(n) : "");

function renderJobs() {
  const count = jobs.length > 1 ? jobs.length : 0;
  const list = $("job-list");
  // The buttons stay in place, so the one just pressed keeps the focus.
  while (list.children.length > count) list.lastElementChild.remove();
  while (list.children.length < count) {
    const n = list.children.length;
    list.append(actionButton("", "chip", () => switchJob(n)));
  }
  [...list.children].forEach((chip, n) => {
    chip.textContent = jobLabel(n);
    chip.setAttribute("aria-current", String(n === current));
  });
  list.setAttribute("aria-label", tr("ui.jobs.list"));
  $("remove-job").hidden = !count;
  $("remove-ask").hidden = true;
  document.querySelectorAll(".job-now").forEach((node) => { node.textContent = aboutJob(current); });
}

function switchJob(n) {
  if (n === current) return;
  allJobs();
  showJob(n);
  showErrors([]);  // they were about the other company
}

function addJob() {
  jobs = [...allJobs(), nextJob(jobs[current])];
  showJob(jobs.length - 1);
  showErrors([]);
  settlePlaced();
  dropResult();
  $("employer_name").focus();
}

function askRemove() {
  if (isBlank(allJobs()[current])) return removeJob();
  const keep = actionButton(tr("ui.jobs.remove_no"), "secondary", () => {
    $("remove-ask").hidden = true;
    $("remove-job").focus();
  });
  $("remove-ask").replaceChildren(el("p", { text: tr("ui.jobs.remove_ask", { company: jobLabel(current) }) }),
    el("div", { class: "row" }, keep, actionButton(tr("ui.jobs.remove_yes"), "secondary", removeJob)));
  $("remove-ask").hidden = false;
  keep.focus();
}

function removeJob() {
  jobs = jobs.filter((_, n) => n !== current);
  showJob(Math.min(current, jobs.length - 1));
  showErrors([]);
  clearPlaced();
  dropResult();
  $("add-job").focus();
}

function fillForm(record) {
  jobs[current] = recordJob(record, readJob());
  showJob(current);
  clearPlaced();
  dropResult();
}

// The form was changed by hand: the JSON below it follows, so that a check never runs on what it said before.
function formEdited() {
  $("json").value = JSON.stringify(readForm(), null, 2);
  jsonEdited = false;
  renderJobs();
  settlePlaced();
  dropResult();
}

function readForm() {
  return jobRecord(readJob());
}

// The form in the worker's own language, checked before it is sent: the server refuses the same mistakes, but in
// English. A half-filled shift matters most, because readForm leaves it out and the amount would come out too low.
function formProblems() {
  const problems = [];
  const report = (input, key, params) => problems.push({ input, text: tr(`ui.check.${key}`, params) });
  if (!(Number($("agreed_wage").value) > 0)) report($("agreed_wage"), "no_wage");
  const [start, end] = [$("period_start").value, $("period_end").value];
  if (!start || !end) report(start ? $("period_end") : $("period_start"), "no_period");
  else if (end < start) report($("period_end"), "period_order");
  const shifts = [];
  [...$("shift-rows").querySelectorAll("tr")].forEach((row, index) => {
    const input = (name) => row.querySelector(`[name=${name}]`);
    const missing = ["date", "start", "end"].filter((name) => !input(name).value);
    if (missing.length === 3) return;
    const date = input("date").value;
    if (missing.length) return report(input(missing[0]), "shift_incomplete", { row: index + 1, date: date || "—" });
    if (shiftSpan(row) === 0) return report(input("end"), "shift_same", { row: index + 1, date });
    if (shiftMinutes(row) <= 0) return report(input("break_minutes"), "shift_break", { row: index + 1, date });
    if (start && end && start <= end && (date < start || date > end)) report(input("date"), "shift_outside", { row: index + 1, date });
    const from = Date.parse(`${date}T${input("start").value}Z`);
    shifts.push({ input: input("start"), row: index + 1, date, from, to: from + shiftSpan(row) * 60000 });
  });
  shifts.sort((a, b) => a.from - b.from).forEach((shift, i) => {
    const before = shifts[i - 1];
    if (before && shift.from < before.to) report(shift.input, "shift_overlap", { row: shift.row, date: shift.date, other: before.row });
  });
  return problems;
}

function showErrors(problems, about = "") {
  const box = $("errors");
  box.hidden = !problems.length;
  document.querySelectorAll("#form-mode [aria-invalid]").forEach((input) => input.removeAttribute("aria-invalid"));
  if (problems.length) $("result").hidden = true;  // an earlier result must not pass for this one
  box.replaceChildren(...(about ? [el("p", { text: about })] : []), el("strong", { text: tr("ui.error") }), el("ul", {}, ...problems.map((problem) => {
    const { input, text } = typeof problem === "string" ? { text: problem } : problem;
    if (!input) return el("li", { text });
    input.setAttribute("aria-invalid", "true");
    return el("li", {}, actionButton(text, "link", () => {
      input.scrollIntoView({ behavior: "smooth", block: "center" });
      input.focus({ preventScroll: true });
    }));
  })));
  if (problems.length) box.scrollIntoView({ behavior: "smooth", block: "center" });
}

const LAW_SINGLE = "https://law.moj.gov.tw/LawClass/LawSingle.aspx";
const escapeRegExp = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// 把文字裡的「法名＋第 N 條」與沿用前文的「第 N 條」轉成全國法規資料庫連結。
function linkLaws(text) {
  const laws = meta?.laws ?? {};
  const names = Object.keys(laws).sort((a, b) => b.length - a.length).map(escapeRegExp);
  const pattern = names.length
    ? new RegExp(`(?:(${names.join("|")})\\s*)?第\\s*(\\d+(?:-\\d+)?)\\s*條(?:\\s*第\\s*\\d+\\s*項)?`, "g")
    : /()第\s*(\d+(?:-\d+)?)\s*條(?:\s*第\s*\d+\s*項)?/g;
  const nodes = [];
  let last = 0;
  let current = laws["勞動基準法"] ?? "N0030001";
  for (const m of text.matchAll(pattern)) {
    if (m.index > last) nodes.push(text.slice(last, m.index));
    if (m[1]) current = laws[m[1]];
    nodes.push(el("a", {
      href: `${LAW_SINGLE}?pcode=${current}&flno=${m[2]}`,
      target: "_blank",
      rel: "noopener",
      text: m[0],
    }));
    last = m.index + m[0].length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

function citationDetails(c) {
  return el("details", { class: "law" },
    el("summary", {}, el("a", { href: c.url, target: "_blank", rel: "noopener", tabindex: "-1", text: c.label })),
    el("div", { class: "law-text", text: c.text }),
    el("div", { class: "law-meta" },
      el("a", { href: c.url, target: "_blank", rel: "noopener", text: tr("label.law_original") }),
      el("span", { text: tr("label.law_as_of", { date: c.as_of }) })));
}

function findingCard(item, index) {
  const citations = el("div", { class: "citations" },
    el("span", { class: "citations-label", text: `${tr("label.citations")}：` }),
    ...item.citations.map(citationDetails));
  const sources = item.sources?.length
    ? el("p", { class: "sources" }, `${tr("label.sources")}：`,
        ...item.sources.flatMap((s, i) => [i ? "、" : "", el("a", { href: s.url, target: "_blank", rel: "noopener", text: s.label })]))
    : null;
  const calcs = item.calcs.length
    ? el("table", { class: "calc" }, ...item.calcs.map((c) => el("tr", {}, el("td", {}, ...linkLaws(c.text)), el("td", { class: "num", text: `${c.amount} ${tr("label.ntd")}` }))))
    : null;
  const why = item.why_human.length
    ? el("div", { class: "why" }, el("strong", { text: tr("label.why_human") }), el("ul", {}, ...item.why_human.map((w) => el("li", {}, ...linkLaws(w)))))
    : null;
  return el("article", { class: `finding ${item.verdict}` },
    el("span", { class: "idx", text: String(index + 1).padStart(2, "0") }),
    el("div", { class: "finding-body" },
      el("header", {},
        el("div", {}, el("span", { class: "badge", text: tr(`verdict.${item.verdict}`) }), el("h4", { text: item.title })),
        item.amount ? el("span", { class: "amount", text: `${item.amount} ${tr("label.ntd")}` }) : null),
      el("p", {}, ...linkLaws(item.explanation)), why, calcs, citations, sources));
}

// English eyebrows are decoration only; the heading itself is translated.
const EYEBROW = { overview: "EVERY COMPANY", violations: "VIOLATIONS", needs_human: "NEEDS REVIEW", notes: "NOTES", claim: "THE MATH",
  disputes: "DISPUTED FACTS", evidence: "EVIDENCE", "not-checked": "NOT CHECKED", mediation: "MEDIATION DRAFT", referrals: "GET HELP" };

function section(id, title, ...children) {
  const key = id.replace(/^(?:[a-z]+-)?result-(?:\d+-)?/, "");
  return el("section", { class: "card result-part", id },
    el("div", { class: "part-head" }, el("p", { class: "eyebrow", text: EYEBROW[key] ?? "" }), el("h3", { text: title })),
    el("div", { class: "body" }, ...children));
}

// `company` tells the drafts apart when there are several. A file name cannot hold every character that a company's can.
function downloadDraft(view, company) {
  const blob = new Blob([view.mediation_draft], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const name = ["勞資爭議調解申請書草稿", company].filter(Boolean).join("_").replace(/[\\/:*?"<>|]/g, "");
  el("a", { href: url, download: `${name}.txt` }).click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

function actionButton(text, cls, onClick) {
  const button = el("button", { type: "button", class: cls, text });
  button.addEventListener("click", onClick);
  return button;
}

// The draft is always Traditional Chinese. Its 爭點整理 appendix is shown on its own, right after the amount.
const DISPUTE_MARK = "附件　爭點整理";

function splitDraft(draft) {
  const at = draft.indexOf(DISPUTE_MARK);
  if (at < 0) return { form: draft, disputes: null };
  const [appendix, ...rest] = draft.slice(at).split("\n\n");
  return { form: [draft.slice(0, at).trimEnd(), ...rest].join("\n\n"), disputes: appendix };
}

function disputeBlock(text) {
  const lines = text.split("\n");
  return el("div", { class: "disputes" }, ...lines.slice(1).map((line) => {
    const t = line.trim();
    if (/^[一二三四五]、/.test(t)) return el("h4", { text: t });
    const ask = t.startsWith("待確認：");
    return el("p", { class: ask ? "ask" : /^\d+\./.test(t) ? "item" : "detail", text: t });
  }));
}

const host = (url) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; } };

function lineShareUrl() {
  const url = location.origin + location.pathname;
  return `https://line.me/R/share?text=${encodeURIComponent(tr("ui.share.text", { url }))}`;
}

const isOwed = (claim) => claim.complete && !claim.settled;
const notOwed = (claim) => claim.settled_message ?? claim.message ?? tr("ui.result.none_owed");

function resultHero(view, company) {
  const claim = view.claim;
  const checked = wasChecked(view);
  const owes = isOwed(claim);
  const amount = owes
    ? el("p", { class: "owed" }, Number(claim.shortfall).toLocaleString("en-US"), el("small", { text: tr("label.ntd") }))
    : el("p", { class: "owed zero", text: notOwed(claim) });
  const stat = (key, count) => el("div", { class: `stat ${key}` }, el("i", { class: `dot ${key}` }), el("b", { text: String(count) }), el("span", { text: tr(`verdict.${key}`) }));
  return el("div", { class: "result-hero card" },
    el("div", { class: "hero-amount" },
      el("p", { class: "eyebrow", text: "YOUR RESULT" }),
      owes ? el("p", { class: "owed-label", text: tr("ui.result.owed") }) : null, amount,
      claim.break_note ? el("p", { class: "hint", text: claim.break_note }) : null,
      ...(view.left ?? []).map(({ period, gross_pay, outside }) => el("p", { class: "hint",
        text: tr(outside ? "ui.jobs.outside" : "ui.jobs.left_out",
          { start: period.start, end: period.end, amount: Number(gross_pay).toLocaleString("en-US") }) })),
      ...(claim.complete ? view.unpaid ?? [] : []).map((dates) => el("p", { class: "hint", text: tr("ui.jobs.unpaid", dates) })),
      ...(view.moved ?? []).map((dates) => el("p", { class: "hint", text: tr("ui.jobs.moved", dates) })),
      ...(claim.complete ? view.gaps ?? [] : []).map((dates) => el("p", { class: "hint", text: tr("ui.jobs.no_shifts", dates) })),
      el("p", { class: "who", text: `${view.worker} / ${view.employer}　${view.period.start} ~ ${view.period.end}` })),
    el("div", {},
      checked ? el("div", { class: "stats" }, stat("violation", view.violations.length), stat("needs_human", view.needs_human.length)) : null,
      el("div", { class: "result-actions" },
        checked ? actionButton(tr("ui.download_draft"), "primary", () => downloadDraft(view, company)) : null,
        actionButton(tr("ui.print"), "secondary", () => window.print()),
        el("a", { class: "share-line", href: lineShareUrl(), target: "_blank", rel: "noopener", text: tr("ui.share.line") }))));
}

// A domestic worker gets no draft: the act does not cover the job, so no rule was run.
const wasChecked = (view) => view.mediation_draft !== null;

// Picks one value from a row of buttons; a second tap on a toggle row clears it.
function choiceRow(values, label, onPick, toggle = false) {
  let picked = null;
  const buttons = values.map((value) => actionButton(label(value), "chip", () => {
    picked = toggle && picked === value ? null : value;
    buttons.forEach((b, i) => { b.classList.toggle("selected", values[i] === picked); b.setAttribute("aria-pressed", String(values[i] === picked)); });
    onPick(picked);
  }));
  return el("div", { class: "chip-row" }, ...buttons);
}

function feedbackCard() {
  const answer = {};
  const card = el("section", { class: "card feedback-card" });
  const send = actionButton(tr("ui.feedback.send"), "primary", async () => {
    send.disabled = true;
    await fetch("/api/feedback", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(answer) }).catch(() => {});
    card.replaceChildren(el("p", { class: "feedback-thanks", text: tr("ui.feedback.thanks") }));
  });
  send.disabled = true;
  card.append(
    el("p", { class: "eyebrow", text: "FEEDBACK" }),
    el("h3", { text: tr("ui.feedback.question") }),
    choiceRow(FEEDBACK_UNDERSTOOD, (v) => tr(`ui.feedback.${v}`), (v) => { answer.understood = v; send.disabled = false; }),
    el("p", { class: "hint", text: tr("ui.feedback.stuck_prompt") }),
    choiceRow(FEEDBACK_STUCK, (v) => tr(`ui.feedback.stuck.${v}`), (v) => { if (v) answer.stuck = v; else delete answer.stuck; }, true),
    el("div", { class: "row" }, send));
  return card;
}

// One company's report: the amount, links to the parts, and the parts. `prefix` starts every id in it.
function reportBlocks(view, prefix, company) {
  const id = (name) => `${prefix}-${name}`;
  const parts = [];
  for (const [key, title] of [["violations", "section.violations"], ["needs_human", "section.needs_human"], ["notes", "section.notes"]]) {
    if (view[key].length) parts.push(section(id(key), tr(title), ...view[key].map((item, i) => findingCard(item, i))));
  }
  const claim = view.claim;
  const checked = wasChecked(view);
  if (claim.agreed_unpaid) parts.unshift(section(id("agreed"), tr("claim.shortfall"), el("p", {}, ...linkLaws(claim.agreed_unpaid))));
  else if (checked && !view.violations.length && !view.needs_human.length) parts.push(section(id("violations"), tr("section.violations"), el("p", { text: tr("summary.none") })));
  if (claim.complete) {
    const rows = claim.lines.map((l) => el("tr", {}, el("td", {}, ...linkLaws(l.text)), el("td", { class: "num", text: `${l.amount} ${tr("label.ntd")}` })));
    rows.push(el("tr", { class: "total" }, el("td", { text: tr("claim.required") }), el("td", { class: "num", text: `${claim.required} ${tr("label.ntd")}` })));
    rows.push(el("tr", {}, el("td", { text: claim.paid_label }), el("td", { class: "num", text: `− ${claim.paid} ${tr("label.ntd")}` })));
    rows.push(el("tr", { class: "total big" }, el("td", { text: tr("claim.shortfall") }), el("td", { class: "num", text: `${Number(claim.shortfall).toLocaleString("en-US")} ${tr("label.ntd")}` })));
    parts.push(section(id("claim"), tr("section.claim"), el("table", { class: "calc" }, ...rows),
      claim.possible_extra ? el("p", { class: "hint", text: `${claim.possible_label}：${claim.possible_extra} ${tr("label.ntd")}` }) : null,
      claim.settled_message ? el("p", { text: claim.settled_message }) : null,
      el("p", { class: "hint" }, ...linkLaws(claim.rate_note)),
      claim.comp_leave ? el("p", { class: "hint" }, ...linkLaws(claim.comp_leave)) : null));
  } else if (checked) {
    parts.push(section(id("claim"), tr("section.claim"), el("p", { text: claim.message })));
  }
  const draft = checked ? splitDraft(view.mediation_draft) : null;
  if (draft?.disputes) parts.push(section(id("disputes"), tr("section.disputes"), disputeBlock(draft.disputes)));
  parts.push(section(id("evidence"), tr("section.evidence"), el("ul", { class: "checklist" },
    ...view.evidence.map((e) => el("li", {}, el("label", {}, el("input", { type: "checkbox" }), el("span", {}, ...linkLaws(e))))))));
  if (view.not_checked.length) parts.push(section(id("not-checked"), tr("section.not_checked"), el("ul", {}, ...view.not_checked.map((n) => el("li", {}, ...linkLaws(n))))));
  if (draft) parts.push(section(id("mediation"), tr("section.mediation"),
    lang === "zh-TW" ? null : el("p", { class: "hint", text: tr("ui.draft_in_chinese") }),
    el("pre", { class: "draft", text: draft.form }),
    actionButton(tr("ui.download_draft"), "secondary", () => downloadDraft(view, company))));
  parts.push(section(id("referrals"), tr("section.referrals"), el("ul", { class: "referrals" }, ...view.referrals.map((r) =>
    el("li", {}, el("span", { class: "tile", text: String(view.referrals.indexOf(r) + 1).padStart(2, "0") }),
      el("strong", { text: r.name }), el("p", { text: r.detail }),
      el("a", { href: r.url, target: "_blank", rel: "noopener" }, el("span", { text: host(r.url) }), el("i", { class: "go", text: "→" })))))));
  const jump = el("nav", { class: "jump" }, ...parts.map((p) =>
    el("a", { href: `#${p.id}`, text: p.querySelector("h3").textContent })));
  return [resultHero(view, company), jump, ...parts];
}

// `reports` has { n, view } for each company, n being its place on the form. A single one needs no overview or heading.
// The amounts are not added up: each goes into an application of its own.
function renderReports(reports, target = $("result"), scroll = true) {
  const jobId = (n) => `${target.id}-${n + 1}`;
  const blocks = reports.length === 1 ? reportBlocks(reports[0].view, target.id) : [
    section(`${target.id}-overview`, tr("ui.jobs.overview"),
      el("table", { class: "calc" },
        el("tr", {}, el("th", { text: tr("ui.employer_name") }), el("th", { class: "num", text: tr("ui.result.owed") })),
        ...reports.map(({ n, view }) => el("tr", {},
          el("td", {}, el("strong", { text: jobLabel(n, view.employer) }), el("br"),
            el("a", { href: `#${jobId(n)}`, text: tr("ui.jobs.report") })),
          isOwed(view.claim)
            ? el("td", { class: "num", text: `${Number(view.claim.shortfall).toLocaleString("en-US")} ${tr("label.ntd")}` })
            : el("td", { text: notOwed(view.claim) })))),
      el("p", { text: tr("ui.jobs.separate") })),
    ...reports.map(({ n, view }) => el("section", { class: "result-job", id: jobId(n) },
      el("h2", { text: jobLabel(n, view.employer) }),
      ...reportBlocks(view, jobId(n), view.employer === "—" ? String(n + 1) : view.employer))),
  ];
  if (meta.stats) blocks.push(feedbackCard());
  blocks.push(el("p", { class: "disclaimer" }, reports[0].view.disclaimer));
  blocks.forEach((block, i) => { block.classList.add("reveal"); block.style.setProperty("--i", Math.min(i, 8)); });
  target.replaceChildren(...blocks);
  target.hidden = false;
  if (scroll) target.scrollIntoView({ behavior: "smooth" });
}

function renderResult(view, target, scroll) {
  renderReports([{ view }], target, scroll);
}

const postCheck = (record, count) => fetch(`/api/check?lang=${encodeURIComponent(lang)}${count ? "" : "&count=false"}`, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(record),
});

let checked = null;  // what the result on the page is about: { n, record, said } for each company, `said` from checkRecord

// The data changed: the amount on the page, and a check still on its way, are about what it said before.
function dropResult() {
  checked = null;
  $("result").hidden = true;
}

function showPeriodFromShifts() {
  const period = periodFromShifts(allJobs()[current]);
  if (!period) return;
  $("period_start").value = period.start;
  $("period_end").value = period.end;
  $("json").value = JSON.stringify(readForm(), null, 2);
}

async function runCheck() {
  if ($("check").disabled) return;
  const shown = current;
  const filled = [...allJobs().keys()].filter((n) => !isBlank(jobs[n]));
  const asked = [];
  for (const n of filled.length ? filled : [shown]) {
    switchJob(n);
    const fromJson = jsonEdited && $("json").closest("details").open;
    if (!fromJson) showPeriodFromShifts();
    const { record, ...said } = fromJson ? { record: safeJson($("json").value) } : checkRecord(readJob());
    if (!record) return showErrors(["JSON"], aboutJob(n));
    const problems = fromJson ? [] : formProblems();
    if (problems.length) return showErrors(problems, aboutJob(n));
    // With no shift there is nothing to check; an empty result would read as "no problem found".
    if (!record.shifts?.length) return showErrors([tr("ui.check.no_shifts")], aboutJob(n));
    asked.push({ n, record, said });
  }
  switchJob(shown);
  $("check").disabled = $("remove-job").disabled = true;
  $("remove-ask").hidden = true;
  checked = asked;
  try {
    const reports = [];
    // One at a time: on the trial site each request shows its own waiting message. Together they are one check.
    for (const { n, record, said } of asked) {
      const response = await postCheck(record, !reports.length);
      const body = await response.json();
      if (checked !== asked) return showErrors([tr("ui.check.changed")]);
      if (response.status === 503) return showErrors([tr("ui.check.not_loaded")]);  // the trial site's engine
      if (response.status >= 500) throw new Error(String(body.detail));
      if (!response.ok) {
        switchJob(n);
        return showErrors(Array.isArray(body.detail) ? body.detail : [JSON.stringify(body.detail)], aboutJob(n));
      }
      reports.push({ n, view: { ...body, ...said } });
    }
    showErrors([]);
    const mine = asked.find(({ n }) => n === current);
    if (mine) $("json").value = JSON.stringify(mine.record, null, 2);
    renderReports(reports);
    loadStats();
  } catch (error) {
    console.error(error);
    showErrors([tr("ui.check.failed")]);
  } finally {
    $("check").disabled = $("remove-job").disabled = false;
  }
}

// The result follows the language menu. It is the same check read again, so it is not counted twice.
async function translateResult() {
  if (!checked || $("result").hidden) return;
  const [asked, language] = [checked, lang];
  const reports = [];
  for (const { n, record, said } of asked) {
    const response = await postCheck(record, false).catch(() => null);
    if (!response?.ok) return;
    reports.push({ n, view: { ...await response.json(), ...said } });
    if (asked !== checked || language !== lang || $("result").hidden) return;
  }
  renderReports(reports, $("result"), false);
}

// What the page says about where a photo went, and what the worker can answer.
const PLACED = { here: ["placed_here", "another"], alike: ["placed_here", "another"], same: ["placed_here", "another"],
  new: ["placed_new", "same"], worker: ["placed_worker", "same"], wage: ["placed_wage", "same"],
  day: ["placed_day", "same"], sample: ["sample_replaced"] };
const PLACED_LABELS = { pay_basis: "ui.pay_basis", agreed_wage: "ui.agreed_wage", gross_pay: "ui.paid_total" };
let placed = null;  // where the last photo went, and the form as it was before it

function applyDraft(draft, choice) {
  const answered = choice !== undefined;
  const before = answered ? placed.before : { jobs: [...allJobs()], current };
  const after = placeDraft(before.jobs, before.current, draft, { samples: [meta.sample, meta.sample_new_year], choice });
  jobs = after.jobs;
  showJob(after.current);
  showErrors([]);
  dropResult();
  const said = (list) => JSON.stringify(list.map(jobRecord));
  // A photo that adds nothing, such as the same one again, needs no notice.
  const news = answered || after.changes.length > 0 || said(before.jobs) !== said(after.jobs);
  placed = news
    ? { before, draft, answered, at: after.current, rule: after.rule, near: after.near, changes: after.changes } : null;
  renderPlaced();
  if (answered) $("upload-placed").querySelector("button")?.focus();
}

function renderPlaced() {
  if (!placed) return $("upload-placed").replaceChildren();
  const { before, draft, answered, at, rule, near, changes, settled } = placed;
  const [says, answer] = rule === "same" && jobs.length === 1 ? [] : PLACED[rule] ?? [];
  const value = (box, text) => (box === "pay_basis" ? tr(`ui.pay_basis.${text}`) : text);
  const lines = changes.map(({ box, from, to, read, undated, count }) => (count
    ? tr("ui.jobs.shifts_replaced", { n: count })
    : tr(undated ? "ui.jobs.undated" : read ? "ui.jobs.added_up" : "ui.jobs.changed",
      { label: tr(PLACED_LABELS[box]), old: value(box, from), new: value(box, to), read })));
  const company = (n) => aboutJob(n) || employerName(n) || jobLabel(n);
  // Without a name on the photo, it could belong to any of the companies.
  const unnamed = !plain(draft.employer_name) && before.jobs.length > 1 && rule !== "sample";
  if (unnamed && !answered && at === before.current) lines.unshift(tr("ui.jobs.placed_unnamed", { company: company(at) }));
  else if (says) lines.unshift(tr(`ui.jobs.${says}`, { company: company(near) }));
  const answers = answer ? [[tr(`ui.jobs.${answer}`), answer === "same" ? "here" : "new"]] : [];
  if (unnamed) {
    before.jobs.forEach((job, n) => {
      if (n !== at && n !== near && !isBlank(job)) answers.push([tr("ui.jobs.move_to", { company: company(n) }), n]);
    });
  }
  $("upload-placed").replaceChildren(...lines.map((text) => el("p", { text })), ...(settled ? []
    : answers.map(([text, choice]) => actionButton(text, "secondary", () => applyDraft(draft, choice)))));
}

// Placing the photo again starts from the form before it, so the offer ends once the worker has changed anything.
function settlePlaced() {
  if (placed) placed.settled = true;
  $("upload-placed").querySelectorAll("button").forEach((button) => button.remove());
}

function clearPlaced() {
  placed = null;
  renderPlaced();
}

function draftStatus(lead, draft) {
  const written = draft.unreadable.slice(0, draft.unreadable.length - draft.missed.length);  // by the model, as it read them
  return [
    lead,
    draft.shifts.length ? "" : tr("ui.upload.no_shifts"),
    draft.shifts.some((s) => s.break_minutes == null) ? tr("ui.upload.no_break") : "",
    draft.year_adjusted ? tr("ui.upload.year_adjusted") : "",
    ...written,
    ...draft.missed.map(({ key, ...parts }) => tr(key, parts)),
  ].filter(Boolean).join(" ");
}

function localDate() {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

function decodeBase64Url(input) {
  if (!/^[A-Za-z0-9_-]+={0,2}$/.test(input)) return null;
  const raw = input.replace(/=+$/, "");
  if (raw.length % 4 === 1) return null;
  const padded = raw.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (raw.length % 4)) % 4);
  try {
    const binary = atob(padded);
    const bytes = Uint8Array.from(binary, (c) => c.charCodeAt(0));
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return null;
  }
}

async function loadLineLink(link = location.hash) {
  if (!link.startsWith("#line=")) return;
  const text = decodeBase64Url(link.slice("#line=".length));
  // The schedule leaves the address once it is in the form or can never be. Until then a reload can try again.
  // The address may hold the next link by then, and that one stays.
  const waiting = () => location.hash === link;
  const clearAddress = () => { if (waiting()) history.replaceState(null, "", location.pathname + location.search); };
  if (text === null) { clearAddress(); $("upload-status").textContent = tr("ui.line.bad_link"); return; }
  try {
    const response = await fetch(`/api/draft?today=${encodeURIComponent(localDate())}`, {
      method: "POST", headers: { "Content-Type": "text/plain; charset=utf-8" }, body: text,
    });
    if (response.status >= 500) { $("upload-status").textContent = tr("ui.line.not_loaded"); return; }
    clearAddress();
    if (!response.ok) { $("upload-status").textContent = tr("ui.line.bad_link"); return; }
    const draft = await response.json();
    applyDraft(draft);
    $("upload-status").textContent = draftStatus(tr("ui.line.loaded"), draft);
    $("upload-card").scrollIntoView({ behavior: "smooth" });
  } catch {
    $("upload-status").textContent = tr(waiting() ? "ui.line.not_loaded" : "ui.line.bad_link");
  }
}

async function runExtract() {
  const file = $("photo").files[0];
  if (!file) return;
  clearPlaced();
  $("upload-status").textContent = tr("ui.upload.reading");
  const form = new FormData();
  form.append("file", file);
  $("extract").disabled = true;
  try {
    const response = await fetch("/api/extract", { method: "POST", body: form });
    const draft = await response.json();
    if (!response.ok) throw new Error(String(draft.detail));
    applyDraft(draft);
    $("upload-status").textContent = draftStatus(draft.shifts.length ? tr("ui.upload.done", { shifts: draft.shifts.length }) : "", draft);
  } catch (error) {
    $("upload-status").textContent = `${tr("ui.upload.failed")}（${error.message}）`;
  } finally {
    $("extract").disabled = false;
  }
}

async function init() {
  let words;
  try {
    [meta, words] = await Promise.all([fetchTwice("/api/meta"), fetchStrings()]);
  } catch (error) {
    $("load-failed").hidden = false;
    throw error;
  }
  $("lang").replaceChildren(...meta.languages.map((l) => el("option", { value: l.code, text: l.name })));
  $("lang").value = lang;
  await loadStrings(words);
  if (typeof meta.line_oa === "string" && meta.line_oa) {
    $("sample-new-year").insertAdjacentElement("afterend",
      el("a", { class: "line-oa", href: meta.line_oa, target: "_blank", rel: "noopener", "data-i18n": "ui.line_oa.add", text: tr("ui.line_oa.add") }));
  }
  loadStats();
  fillForm(BLANK_RECORD);
  if (!meta.gemini) { $("extract").disabled = true; $("upload-status").textContent = tr("ui.upload.no_key"); }
  $("lang").addEventListener("change", async (e) => {
    lang = e.target.value; localStorage.setItem("lang", lang); await loadStrings();
    showErrors([]);  // they were written in the language before
    window.onLangChange?.();
    await translateResult();
  });
  const loadSample = (record) => {
    const at = sampleSpot(allJobs(), current, [meta.sample, meta.sample_new_year]);
    if (at === jobs.length) jobs.push(recordJob(BLANK_RECORD));
    switchJob(at);
    fillForm(record);
    $("job-card").scrollIntoView({ behavior: "smooth" });
    $("job-card").classList.remove("flash"); void $("job-card").offsetWidth; $("job-card").classList.add("flash");
  };
  $("sample").addEventListener("click", () => loadSample(meta.sample));
  $("sample-new-year").addEventListener("click", () => loadSample(meta.sample_new_year));
  $("form-mode").addEventListener("input", (e) => {
    if ($("result").contains(e.target)) return;  // a box ticked in the report is not the worker's data
    e.target.removeAttribute("aria-invalid");
    if (e.target === $("period_start") || e.target === $("period_end")) jobs[current].guessed = false;
    if (e.target === $("json")) { jsonEdited = true; settlePlaced(); dropResult(); }
    else if (e.target !== $("photo")) formEdited();
  });
  // Some browsers change a focused number box when the page is scrolled over it, and the amount would change unseen.
  document.addEventListener("wheel", () => {
    if (document.activeElement?.type === "number") document.activeElement.blur();
  }, { passive: true });
  $("add-shift").addEventListener("click", () => $("shift-rows").append(shiftRow()));
  $("add-job").addEventListener("click", addJob);
  $("remove-job").addEventListener("click", askRemove);
  $("check").addEventListener("click", runCheck);
  $("extract").addEventListener("click", runExtract);
  watchSteps();
  window.initAgent?.();
  $("json").addEventListener("change", () => {
    const record = safeJson($("json").value);
    if (!record) return;
    const other = otherDates(record);
    fillForm(other ? { ...record, payslips: [] } : record);
    showErrors(other ? [{ input: $("gross_pay"), text: tr("ui.check.payslip_dates") }] : []);
  });
  const preset = new Map([["new-year", meta.sample_new_year], ["default", meta.sample]])
    .get(new URLSearchParams(location.search).get("sample"));
  if (preset) {
    fillForm(preset);
    await runCheck();
  }
  // A desktop browser may open the next LINE link in this tab, changing only the fragment. It joins the companies on
  // the form, after the link before it is read.
  let linkRead = loadLineLink();
  window.addEventListener("hashchange", () => {
    const link = location.hash;
    if (!link.startsWith("#line=")) return;
    setMode("form");
    linkRead = linkRead.then(() => loadLineLink(link));
  });
  await linkRead;
}

// The current step is the last one whose top has passed 40% of the window.
function watchSteps() {
  const links = [...document.querySelectorAll(".steps-nav a")];
  if (!links.length) return;
  let pending = false;
  const update = () => {
    pending = false;
    const line = window.innerHeight * 0.4;
    let current = links[0];
    for (const a of links) if ($(a.dataset.step).getBoundingClientRect().top <= line) current = a;
    links.forEach((a) => a.classList.toggle("current", a === current));
  };
  window.addEventListener("scroll", () => { if (!pending) { pending = true; requestAnimationFrame(update); } }, { passive: true });
  update();
}

init();
