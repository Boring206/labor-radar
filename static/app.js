const WEEKDAYS = ["unknown", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const FIELDS = ["relationship", "shift_system", "special_hours_arrangement", "responsibility_system",
  "overtime_consent", "pay_basis", "week_starts_on"];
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

const fetchStrings = async () => (await fetch(`/api/i18n/${lang}`)).json();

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
}

function renderStats() {
  $("stats-count").hidden = !lastStats;
  if (lastStats) $("stats-count").textContent = tr("ui.stats.count", { n: lastStats.checks.toLocaleString(), since: lastStats.since });
}

async function loadStats() {
  if (!meta.stats) return;
  const response = await fetch("/api/stats").catch(() => null);
  lastStats = response?.ok ? await response.json() : null;
  renderStats();
}

// Minutes from clocking in to clocking out, as the engine counts them: an end at or before the start runs past midnight.
function shiftSpan(row) {
  const value = (name) => row.querySelector(`[name=${name}]`).value;
  const [start, end] = [value("start"), value("end")];
  if (!start || !end) return null;
  const toMin = (t) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
  let span = toMin(end) - toMin(start);
  if (span <= 0) span += 24 * 60;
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
  const input = (type, name, value) => el("input", { type, name, value: value ?? "" });
  const remove = el("button", { type: "button", class: "link", "data-i18n": "ui.remove", text: tr("ui.remove") });
  const cell = (key, child) => el("td", { "data-label": tr(key), "data-i18n-label": key }, child);
  const row = el("tr", {},
    cell("ui.shift.date", input("date", "date", shift.date)),
    cell("ui.shift.start", input("time", "start", shift.start)),
    cell("ui.shift.end", input("time", "end", shift.end)),
    cell("ui.shift.break", input("number", "break_minutes", shift.break_minutes ?? 0)),
    el("td", { class: "hours", "data-label": tr("ui.shift.hours"), "data-i18n-label": "ui.shift.hours" }),
    el("td", {}, remove));
  remove.addEventListener("click", () => { row.remove(); updateShiftHours(); formEdited(); });
  row.addEventListener("input", updateShiftHours);
  return row;
}

function fillForm(record) {
  $("worker_name").value = record.worker?.name ?? "";
  $("employer_name").value = record.employer?.name ?? "";
  $("city").value = record.city ?? "";
  $("period_start").value = record.period?.start ?? "";
  $("period_end").value = record.period?.end ?? "";
  const job = record.employment ?? {};
  $("agreed_wage").value = job.agreed_wage ?? "";
  $("agreed_monthly_hours").value = job.agreed_monthly_hours ?? "";
  $("domestic_worker").checked = !!job.domestic_worker;
  for (const field of FIELDS) if (job[field]) $(field).value = job[field];
  $("shift-rows").replaceChildren(...(record.shifts ?? []).map(shiftRow));
  updateShiftHours();
  // The form has one box for what the payslips say, so several payslips go in as their sum.
  const slips = record.payslips ?? [];
  $("gross_pay").value = slips.length ? slips.reduce((sum, slip) => sum + Number(slip.gross_pay), 0) : "";
  $("self_reported").checked = slips.some((slip) => slip.self_reported);
  $("json").value = JSON.stringify(record, null, 2);
  jsonEdited = false;
}

let jsonEdited = false;  // whether the JSON was changed after the form was

// The form was changed by hand: the JSON below it follows, so that a check never runs on what it said before.
function formEdited() {
  $("json").value = JSON.stringify(readForm(), null, 2);
  jsonEdited = false;
}

function readForm() {
  const employment = { agreed_wage: Number($("agreed_wage").value), domestic_worker: $("domestic_worker").checked };
  for (const field of FIELDS) employment[field] = $(field).value;
  if ($("agreed_monthly_hours").value !== "") employment.agreed_monthly_hours = Number($("agreed_monthly_hours").value);
  const period = { start: $("period_start").value, end: $("period_end").value };
  const shifts = [...$("shift-rows").querySelectorAll("tr")].map((row) => {
    const value = (name) => row.querySelector(`[name=${name}]`).value;
    return { date: value("date"), start: value("start"), end: value("end"),
      break_minutes: Number(value("break_minutes") || 0) };
  }).filter((s) => s.date && s.start && s.end);
  const record = {
    worker: { name: $("worker_name").value || "—" },
    employer: { name: $("employer_name").value || "—" },
    city: $("city").value, employment, period, shifts, payslips: [],
  };
  const base = safeJson($("json").value);
  if (base) {
    // Phone, address and the person in charge have no box in the form. They stay only with the name they came with.
    if (base.worker?.name === record.worker.name) record.worker = { ...base.worker };
    if (base.employer?.name === record.employer.name) record.employer = { ...base.employer };
  }
  if ($("gross_pay").value !== "") {
    record.payslips = [{ period, gross_pay: Number($("gross_pay").value), self_reported: $("self_reported").checked }];
  }
  return record;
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

const safeJson = (text) => { try { return JSON.parse(text); } catch { return null; } };

function showErrors(problems) {
  const box = $("errors");
  box.hidden = !problems.length;
  document.querySelectorAll("#form-mode [aria-invalid]").forEach((input) => input.removeAttribute("aria-invalid"));
  if (problems.length) $("result").hidden = true;  // an earlier result must not pass for this one
  box.replaceChildren(el("strong", { text: tr("ui.error") }), el("ul", {}, ...problems.map((problem) => {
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
const EYEBROW = { violations: "VIOLATIONS", needs_human: "NEEDS REVIEW", notes: "NOTES", claim: "THE MATH",
  disputes: "DISPUTED FACTS", evidence: "EVIDENCE", "not-checked": "NOT CHECKED", mediation: "MEDIATION DRAFT", referrals: "GET HELP" };

function section(id, title, ...children) {
  const key = id.replace(/^[a-z]+-result-|^result-/, "");
  return el("section", { class: "card result-part", id },
    el("div", { class: "part-head" }, el("p", { class: "eyebrow", text: EYEBROW[key] ?? "" }), el("h3", { text: title })),
    el("div", { class: "body" }, ...children));
}

function downloadDraft(view) {
  const blob = new Blob([view.mediation_draft], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  el("a", { href: url, download: "勞資爭議調解申請書草稿.txt" }).click();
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

function resultHero(view) {
  const claim = view.claim;
  const checked = wasChecked(view);
  const owes = claim.complete && !claim.settled;
  const amount = owes
    ? el("p", { class: "owed" }, Number(claim.shortfall).toLocaleString(), el("small", { text: tr("label.ntd") }))
    : el("p", { class: "owed zero", text: claim.settled_message ?? claim.message ?? tr("ui.result.none_owed") });
  const stat = (key, count) => el("div", { class: `stat ${key}` }, el("i", { class: `dot ${key}` }), el("b", { text: String(count) }), el("span", { text: tr(`verdict.${key}`) }));
  return el("div", { class: "result-hero card" },
    el("div", { class: "hero-amount" },
      el("p", { class: "eyebrow", text: "YOUR RESULT" }),
      owes ? el("p", { class: "owed-label", text: tr("ui.result.owed") }) : null, amount,
      claim.break_note ? el("p", { class: "hint", text: claim.break_note }) : null,
      el("p", { class: "who", text: `${view.worker} / ${view.employer}　${view.period.start} ~ ${view.period.end}` })),
    el("div", {},
      checked ? el("div", { class: "stats" }, stat("violation", view.violations.length), stat("needs_human", view.needs_human.length)) : null,
      el("div", { class: "result-actions" },
        checked ? actionButton(tr("ui.download_draft"), "primary", () => downloadDraft(view)) : null,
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

function renderResult(view, target = $("result"), scroll = true) {
  const id = (name) => `${target.id}-${name}`;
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
    rows.push(el("tr", { class: "total big" }, el("td", { text: tr("claim.shortfall") }), el("td", { class: "num", text: `${Number(claim.shortfall).toLocaleString()} ${tr("label.ntd")}` })));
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
  if (draft) parts.push(section(id("mediation"), tr("section.mediation"), el("pre", { class: "draft", text: draft.form }),
    actionButton(tr("ui.download_draft"), "secondary", () => downloadDraft(view))));
  parts.push(section(id("referrals"), tr("section.referrals"), el("ul", { class: "referrals" }, ...view.referrals.map((r) =>
    el("li", {}, el("span", { class: "tile", text: String(view.referrals.indexOf(r) + 1).padStart(2, "0") }),
      el("strong", { text: r.name }), el("p", { text: r.detail }),
      el("a", { href: r.url, target: "_blank", rel: "noopener" }, el("span", { text: host(r.url) }), el("i", { class: "go", text: "→" })))))));
  const jump = el("nav", { class: "jump" }, ...parts.map((p) =>
    el("a", { href: `#${p.id}`, text: p.querySelector("h3").textContent })));
  const blocks = [resultHero(view), jump, ...parts, meta.stats ? feedbackCard() : null, el("p", { class: "disclaimer" }, view.disclaimer)].filter(Boolean);
  blocks.forEach((block, i) => { block.classList.add("reveal"); block.style.setProperty("--i", Math.min(i, 8)); });
  target.replaceChildren(...blocks);
  target.hidden = false;
  if (scroll) target.scrollIntoView({ behavior: "smooth" });
}

const postCheck = (record, count) => fetch(`/api/check?lang=${encodeURIComponent(lang)}${count ? "" : "&count=false"}`, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(record),
});

let checked = null;  // the record behind the result on the page

async function runCheck() {
  if ($("check").disabled) return;
  const fromJson = jsonEdited && $("json").closest("details").open;
  const record = fromJson ? safeJson($("json").value) : readForm();
  if (!record) return showErrors(["JSON"]);
  const problems = fromJson ? [] : formProblems();
  if (problems.length) return showErrors(problems);
  // With no shift there is nothing to check; an empty result would read as "no problem found".
  if (!record.shifts?.length) return showErrors([tr("ui.check.no_shifts")]);
  $("check").disabled = true;
  try {
    const response = await postCheck(record, true);
    const body = await response.json();
    if (response.status >= 500) throw new Error(String(body.detail));
    if (!response.ok) return showErrors(Array.isArray(body.detail) ? body.detail : [JSON.stringify(body.detail)]);
    showErrors([]);
    $("json").value = JSON.stringify(record, null, 2);
    checked = record;
    renderResult(body);
    loadStats();
  } catch (error) {
    console.error(error);
    showErrors([tr("ui.check.failed")]);
  } finally {
    $("check").disabled = false;
  }
}

// The result follows the language menu. It is the same check read again, so it is not counted twice.
async function translateResult() {
  if (!checked || $("result").hidden) return;
  const [record, asked] = [checked, lang];
  const response = await postCheck(record, false).catch(() => null);
  if (!response?.ok) return;
  const body = await response.json();
  if (record === checked && asked === lang && !$("result").hidden) renderResult(body, $("result"), false);
}

function applyDraft(draft) {
  const record = readForm();
  // The same photo read twice must not list its shifts twice.
  const known = new Set(record.shifts.map((s) => `${s.date} ${s.start} ${s.end}`));
  record.shifts = [...record.shifts, ...draft.shifts
    .map((s) => ({ ...s, start: s.start.slice(0, 5), end: s.end.slice(0, 5), break_minutes: s.break_minutes ?? 0 }))
    .filter((s) => !known.has(`${s.date} ${s.start} ${s.end}`))];
  if (draft.worker_name && draft.worker_name !== record.worker.name) record.worker = { name: draft.worker_name };
  if (draft.employer_name && draft.employer_name !== record.employer.name) record.employer = { name: draft.employer_name };
  if (draft.hourly_wage) { record.employment.pay_basis = "hourly"; record.employment.agreed_wage = draft.hourly_wage; }
  else if (draft.monthly_wage) { record.employment.pay_basis = "monthly"; record.employment.agreed_wage = draft.monthly_wage; }
  // The period widens to hold every shift and pay period so far: a second photo may be the second half.
  const dates = [record.period.start, record.period.end, draft.pay_period_start, draft.pay_period_end,
    ...record.shifts.map((s) => s.date)].filter(Boolean).sort();
  record.period.start = dates[0] || "";
  record.period.end = dates[dates.length - 1] || "";
  if (draft.gross_pay != null) record.payslips = [{ period: record.period, gross_pay: draft.gross_pay, self_reported: false }];
  fillForm(record);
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

async function loadLineLink() {
  if (!location.hash.startsWith("#line=")) return;
  const text = decodeBase64Url(location.hash.slice("#line=".length));
  // The schedule leaves the address once it is in the form or can never be. Until then a reload can try again.
  const clearAddress = () => history.replaceState(null, "", location.pathname + location.search);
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
    $("upload-status").textContent = tr(location.hash ? "ui.line.not_loaded" : "ui.line.bad_link");
  }
}

async function runExtract() {
  const file = $("photo").files[0];
  if (!file) return;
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
  // A desktop browser may open the next LINE link in this tab, changing only the fragment: start over as a new page would.
  window.addEventListener("hashchange", () => { if (location.hash.startsWith("#line=")) location.reload(); });
  const loading = fetchStrings();
  meta = await (await fetch("/api/meta")).json();
  $("lang").replaceChildren(...meta.languages.map((l) => el("option", { value: l.code, text: l.name })));
  $("lang").value = lang;
  await loadStrings(loading);
  if (typeof meta.line_oa === "string" && meta.line_oa) {
    $("sample-new-year").insertAdjacentElement("afterend",
      el("a", { class: "line-oa", href: meta.line_oa, target: "_blank", rel: "noopener", "data-i18n": "ui.line_oa.add", text: tr("ui.line_oa.add") }));
  }
  loadStats();
  fillForm({ employment: { relationship: "employee", shift_system: "unknown", special_hours_arrangement: "no",
    responsibility_system: "no", overtime_consent: "unknown", pay_basis: "hourly", week_starts_on: "unknown" }, shifts: [] });
  if (!meta.gemini) { $("extract").disabled = true; $("upload-status").textContent = tr("ui.upload.no_key"); }
  $("lang").addEventListener("change", async (e) => {
    lang = e.target.value; localStorage.setItem("lang", lang); await loadStrings();
    showErrors([]);  // they were written in the language before
    window.onLangChange?.();
    await translateResult();
  });
  const loadSample = (record) => {
    fillForm(record);
    $("job-card").scrollIntoView({ behavior: "smooth" });
    $("job-card").classList.remove("flash"); void $("job-card").offsetWidth; $("job-card").classList.add("flash");
  };
  $("sample").addEventListener("click", () => loadSample(meta.sample));
  $("sample-new-year").addEventListener("click", () => loadSample(meta.sample_new_year));
  $("form-mode").addEventListener("input", (e) => {
    e.target.removeAttribute("aria-invalid");
    if (e.target === $("json")) jsonEdited = true;
    else if (e.target !== $("photo")) formEdited();
  });
  $("add-shift").addEventListener("click", () => $("shift-rows").append(shiftRow()));
  $("check").addEventListener("click", runCheck);
  $("extract").addEventListener("click", runExtract);
  watchSteps();
  window.initAgent?.();
  $("json").addEventListener("change", () => { const r = safeJson($("json").value); if (r) fillForm(r); });
  const preset = new Map([["new-year", meta.sample_new_year], ["default", meta.sample]])
    .get(new URLSearchParams(location.search).get("sample"));
  if (preset) {
    fillForm(preset);
    await runCheck();
  }
  await loadLineLink();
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
