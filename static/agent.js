const PHASES = ["gather", "clarify", "confirm", "report"];
const agent = { epoch: 0, ...freshAgent() };

function freshAgent() {
  return { case: { draft: {}, provenance: {}, answered: [], confirmed: false, history: [], reported: false },
    last: null, turns: [], busy: false, pending: null, problem: null, reportTurn: 0, shownView: "", known: new Map() };
}

function setMode(mode) {
  const isAgent = mode === "agent";
  $("form-mode").hidden = isAgent;
  $("agent-mode").hidden = !isAgent;
  document.body.classList.toggle("wide", isAgent);
  for (const [tab, on] of [["tab-form", !isAgent], ["tab-agent", isAgent]]) {
    $(tab).classList.toggle("active", on);
    $(tab).setAttribute("aria-selected", String(on));
  }
  if (isAgent) renderAgent();
}

/* ---------- the conversation ---------- */

function bubble(role, text, extra = "", photo = null) {
  return el("div", { class: `bubble ${role} ${extra}`.trim() }, text, photo ? el("img", { src: photo, alt: "" }) : null);
}

function renderChat() {
  const log = $("chat-log");
  const history = agent.case.history;
  // The server keeps only the latest turns of a long conversation, so turns are matched from the end.
  const firstTurn = agent.turns.length - history.filter((turn) => turn.role === "assistant").length;
  const nodes = [bubble("assistant", tr("agent.greeting"))];
  let index = firstTurn;
  for (const turn of history) {
    if (turn.role === "user") nodes.push(bubble("user", turn.text, "", agent.turns[index]?.photo));
    else {
      const did = agent.turns[index];
      // The fixed text asks for the facts again. After a failed call the retry card says what to do instead.
      nodes.push(did?.failed ? null : bubble("assistant", turn.text), activity(did));
      index += 1;
    }
  }
  if (agent.pending) nodes.push(bubble("user", agent.pending.shown, "", agent.pending.photo));
  if (agent.busy) nodes.push(bubble("assistant", tr(agent.pending?.wait ?? "agent.thinking.check"), "pending"));
  if (agent.problem) nodes.push(bubble("assistant", agent.problem, "problem"));
  const next = agent.busy ? null : nextStep();
  if (next) nodes.push(next);
  log.replaceChildren(...nodes.filter(Boolean));
  if (!history.length && !agent.busy) return void (log.scrollTop = 0);
  // Show the newest reply from its first line. When a card below it asks for something, the whole card comes first:
  // its buttons must not end up behind the message box in a low window.
  const top = (node) => node.offsetTop - log.offsetTop - 12;
  const replies = log.querySelectorAll(".bubble.assistant");
  const newest = top(replies[replies.length - 1]);
  const asks = next && !next.classList.contains("follow");
  log.scrollTop = asks ? Math.min(top(next), Math.max(newest, log.scrollHeight - log.clientHeight)) : newest;
}

/* ---------- the next step: one card, chosen by the phase ---------- */

function nextStep() {
  const lastTurn = agent.turns[agent.turns.length - 1];
  if (!lastTurn) return starters();
  if (lastTurn.failed) return retryCard(lastTurn);
  if (agent.last.phase === "report" && !agent.last.report_view) return retryCard({ message: tr("agent.confirmed_message") });
  return { gather: () => null, clarify: questionCard, confirm: confirmCard, report: reportCard }[agent.last.phase]();
}

function card(...children) {
  return el("div", { class: "next" }, ...children);
}

function starters() {
  const starter = (key, cls, onClick) => {
    const button = actionButton("", cls, onClick);
    button.replaceChildren(el("span", { text: tr(key) }), el("small", { text: tr(`${key}.note`) }));
    return button;
  };
  return el("div", { class: "starters" },
    starter("agent.start.photo", "primary", () => $("chat-file").click()),
    starter("agent.start.text", "secondary", () => prefill(tr("agent.start.example"))));
}

function retryCard(turn) {
  return card(el("h4", { text: tr("agent.fallback.error") }), el("div", { class: "actions" },
    actionButton(tr("agent.retry"), "primary", () => sendTurn(turn.message, { message: turn.message }, turn.file)),
    actionButton(tr("agent.use_form"), "secondary", () => setMode("form"))));
}

function questionCard() {
  const { questions: [q], open } = agent.last.questions;
  const option = (value, label, cls = "") =>
    actionButton(label, `option ${cls}`.trim(), () => sendTurn(`${q.question} → ${label}`, { tap: { question: q.id, option: value } }));
  return card(el("p", { class: "tag", text: tr("agent.question.tag", { count: open }) }), el("h4", { text: q.question }),
    el("div", { class: "options" }, ...q.options.map((o) => option(o.value, o.label)), option("unknown", tr("ui.answer.unknown"), "skip")),
    el("details", {}, el("summary", { text: tr("agent.question.why") }), el("p", { text: q.what_changes })));
}

function confirmCard() {
  const fact = (path) => agent.last.facts.find((row) => row.path === path);
  const slip = fact("payslips.gross_pay");
  const recap = [[fact("employment.pay_basis").value, `${fact("employment.agreed_wage").value} ${tr("label.ntd")}`],
    [tr("fact.shifts"), tr("agent.recap.shifts", { count: shiftRows().length })],
    slip && !slip.missing ? [tr("agent.need.payslip"), `${slip.value} ${tr("label.ntd")}`] : null].filter(Boolean);
  const confirm = actionButton(tr("agent.confirm.button"), "primary", confirmFacts);
  confirm.id = "confirm";
  return card(el("h4", { text: tr("agent.confirm.title") }),
    el("dl", { class: "recap" }, ...recap.map(([name, value]) => el("div", {}, el("dt", { text: name }), el("dd", { text: value })))),
    el("div", { class: "actions" }, confirm,
      actionButton(tr("agent.confirm.see"), "secondary to-facts", () => $("facts-card").scrollIntoView({ behavior: "smooth" })),
      slip ? null : actionButton(tr("agent.confirm.payslip"), "chip", () => prefill(tr("agent.confirm.payslip.text")))),
    el("p", { class: "note", text: tr("agent.confirm.note") }));
}

// The amount shows once, on the turn that produced it. Later turns keep only the ways to go on.
function reportCard() {
  const view = agent.last.report_view;
  const ask = (key) => actionButton(tr(key), "chip", () => sendTurn(tr(key), { message: tr(key) }));
  const see = (cls) => actionButton(tr("agent.result.see"), cls, () => $("agent-result").scrollIntoView({ behavior: "smooth" }));
  const follow = ["agent.ask.why", "agent.ask.next", ...(view.violations.length || view.needs_human.length ? ["agent.ask.mediation"] : [])].map(ask);
  if (agent.turns.length !== agent.reportTurn) return el("div", { class: "next follow" }, el("div", { class: "actions" }, see("chip"), ...follow));
  const { claim } = view;
  const owes = claim.complete && !claim.settled;
  return card(owes ? el("p", { class: "tag", text: tr("ui.result.owed") }) : null,
    owes ? el("p", { class: "owed" }, Number(claim.shortfall).toLocaleString("en-US"), el("small", { text: tr("label.ntd") }))
      : el("p", { class: "owed zero", text: claim.settled_message ?? claim.message ?? tr("ui.result.none_owed") }),
    claim.break_note ? el("p", { class: "note", text: claim.break_note }) : null,
    wasChecked(view) ? el("p", { class: "counts", text: ["violations", "needs_human"].map((key) =>
      `${tr(key === "violations" ? "verdict.violation" : "verdict.needs_human")} ${view[key].length}`).join("　") }) : null,
    el("div", { class: "actions" }, see("primary"), ...follow));
}

/* ---------- what the agent did, under each reply ---------- */

function blockedCount(trace) {
  return trace.reduce((n, e) => n + (e.kind === "guard" ? 1 : e.rejected?.length || (e.kind === "tool" && !e.ok ? 1 : 0)), 0);
}

function activity(turn) {
  if (!turn?.trace.length) return null;
  const steps = [...new Set(turn.trace.filter((e) => e.kind === "tool").map((e) => tr(`agent.tool.${e.tool}`)))];
  const failed = turn.trace.find((e) => e.kind === "llm_error" || e.kind === "limit");
  if (failed) steps.push(tr(`agent.trace.${failed.kind}`));
  const blocked = blockedCount(turn.trace);
  if (blocked) steps.push(tr("agent.did.blocked", { count: blocked }));
  return el("details", { class: `did ${failed ? "failed" : ""}`.trim() },
    el("summary", { text: tr("agent.did", { steps: steps.join(" → ") }) }), ...turn.trace.map(traceEvent));
}

function traceEvent(event) {
  if (event.kind === "tool") {
    const head = el("div", { class: "head" }, el("span", { text: tr(`agent.tool.${event.tool}`) }), el("span", { class: "tool", text: event.tool }),
      el("span", { class: event.ok ? "ok" : "no", text: event.ok ? tr("agent.trace.ok") : tr("agent.trace.error") }));
    const rejected = (event.rejected ?? []).length
      ? el("ul", {}, ...event.rejected.map((r) => el("li", { class: "bad" },
        el("strong", { text: `${tr("agent.trace.rejected")}：` }), `${r.path} = ${r.value}　→　${r.error}`)))
      : null;
    return el("div", { class: `ev ${event.ok ? "" : "error"}`.trim() }, head,
      el("code", { text: event.args === "{}" ? "" : event.args }), rejected,
      event.ok ? null : el("code", { text: event.summary }));
  }
  if (event.kind === "guard") {
    const action = event.action === "rewritten" ? tr("agent.trace.rewrite") : tr("agent.trace.fallback");
    return el("div", { class: "ev guard" },
      el("div", { class: "head" }, el("span", { text: tr("agent.trace.guard") }), el("span", { class: "no", text: action })),
      el("ul", {}, ...event.problems.map((kind) => el("li", { class: "bad", text: tr(`agent.trace.problem.${kind}`) }))));
  }
  const key = event.kind === "llm_error" ? "agent.trace.llm_error" : "agent.trace.limit";
  return el("div", { class: "ev error" }, el("span", { class: "no", text: tr(key) }), event.message ? el("code", { text: event.message }) : null);
}

/* ---------- the facts ---------- */

// The server names a shift "shift:{date}T{start}", and the row that says none are known "shifts".
const isShift = (row) => row.path.startsWith("shift");
const shiftRows = () => (agent.last?.facts ?? []).filter((row) => isShift(row) && !row.missing);

function shortDate(iso) {
  const day = new Date(`${iso}T00:00`);
  return `${day.getMonth() + 1}/${day.getDate()} ${day.toLocaleDateString(lang, { weekday: "short" })}`;
}

function factRow(row, fresh) {
  const shift = isShift(row) ? row.value.match(/^(\d{4}-\d\d-\d\d) (.*)$/) : null;
  const name = shift ? tr("agent.facts.shift_on", { date: shift[1] }) : row.label;
  const edit = actionButton(tr("agent.facts.edit"), "link", () => prefill(tr("agent.facts.edit_text", { label: name })));
  edit.setAttribute("aria-label", `${tr("agent.facts.edit")} ${name}`);
  return el("div", { class: `fact ${fresh ? "fresh" : ""}`.trim() },
    shift ? null : el("span", { class: "name", text: row.label }),
    el("span", { class: "value", text: shift ? `${shortDate(shift[1])}　${shift[2]}` : row.value }),
    el("span", { class: `src ${row.source}`, text: tr(`agent.source.${row.source}`) }), edit,
    row.quote && row.quote !== row.value && !shift ? el("span", { class: "quote", text: `「${row.quote}」` }) : null);
}

function renderFacts() {
  const facts = agent.last?.facts ?? [];
  const phase = agent.last?.phase ?? "gather";
  const has = (path) => facts.some((row) => row.path === path && !row.missing);
  const shifts = shiftRows();
  const fresh = (row) => agent.known.get(row.path) !== row.value;
  const rows = facts.filter((row) => !isShift(row) && !row.missing);
  const period = (path) => rows.find((row) => row.path === path && row.source === "default");
  const said = rows.filter((row) => row.source !== "default");
  const defaults = rows.filter((row) => row.source === "default" && !row.path.startsWith("period."));
  const nodes = [];
  if (phase === "gather") {
    const need = (key, got, note) => el("li", { class: got ? "got" : "" }, el("i", { "aria-hidden": "true", text: got ? "✓" : "" }),
      el("span", {}, tr(key), note ? el("small", { text: note }) : null));
    nodes.push(el("p", { text: tr("agent.facts.needs") }), el("ul", { class: "needs" },
      need("agent.need.wage", has("employment.agreed_wage") && has("employment.pay_basis")),
      need("agent.need.shifts", shifts.length > 0),
      need("agent.need.payslip", has("payslips.gross_pay"), tr("agent.need.optional"))));
  }
  if (said.length) nodes.push(el("h4", { text: tr("agent.facts.job") }), ...said.map((row) => factRow(row, fresh(row))));
  if (shifts.length) {
    const [start, end] = [period("period.start"), period("period.end")];
    nodes.push(el("h4", {}, el("span", { text: tr("agent.recap.shifts", { count: shifts.length }) }),
      start && end ? el("span", { text: `${start.value} ~ ${end.value}` }) : null), ...shifts.map((row) => factRow(row, fresh(row))));
  }
  if ((said.length || shifts.length) && defaults.length) {
    const box = el("details", {}, el("summary", { text: tr("agent.facts.defaults", { count: defaults.length }) }), ...defaults.map((row) => factRow(row, false)));
    box.open = phase === "confirm";
    nodes.push(box);
  }
  const notAsked = agent.last?.questions?.not_asked ?? [];
  if (notAsked.length) nodes.push(el("details", {}, el("summary", { text: tr("agent.not_asked") }), el("ul", {}, ...notAsked.map((q) => el("li", { text: q.question })))));
  $("facts-body").replaceChildren(...nodes);
  agent.known = new Map(facts.map((row) => [row.path, row.value]));
}

/* ---------- the page ---------- */

function renderSteps() {
  const current = PHASES.indexOf(agent.last?.phase ?? "gather");
  $("agent-steps").replaceChildren(...PHASES.map((phase, i) => {
    const done = i < current || agent.last?.report_view;
    const item = el("li", { class: i === current ? "current" : done ? "done" : "" },
      el("i", { "aria-hidden": "true", text: done ? "✓" : String(i + 1) }), el("span", { text: tr(`agent.phase.${phase}`) }));
    if (i === current) item.setAttribute("aria-current", "step");
    return item;
  }));
}

function renderReport() {
  const view = agent.last?.report_view;
  $("agent-result").hidden = !view;
  // The same report comes back with every later turn. Drawing it again would clear the ticks on the evidence list.
  const key = view ? lang + JSON.stringify(view) : "";
  if (view && key !== agent.shownView) renderResult(view, $("agent-result"), false);
  agent.shownView = key;
}

function renderAgent() {
  $("chat-send").disabled = agent.busy;
  $("agent-reset").hidden = !agent.turns.length && !agent.busy;
  renderSteps();
  renderChat();
  renderFacts();
  renderReport();
}

function growInput() {
  const input = $("chat-input");
  input.style.height = "auto";
  input.style.height = `${input.scrollHeight}px`;
}

function setInput(text) {
  $("chat-input").value = text;
  growInput();
}

// Puts words in the message box for the worker to finish, after anything they have typed. Nothing is sent until they press send.
function prefill(text) {
  text = [$("chat-input").value.trim(), text].filter(Boolean).join("\n");
  setInput(text);
  $("chat-input").focus();
  $("chat-input").setSelectionRange(text.length, text.length);
}

function setFile(file) {
  const transfer = new DataTransfer();
  if (file) transfer.items.add(file);
  $("chat-file").files = transfer.files;
  showFile();
}

function showFile() {
  const file = $("chat-file").files[0];
  const preview = $("chat-file-preview");
  preview.hidden = !file;
  if (!file) return preview.replaceChildren();
  preview.replaceChildren(...[file.type.startsWith("image/") ? el("img", { src: URL.createObjectURL(file), alt: "" }) : null,
    el("span", { text: file.name }), actionButton(tr("agent.remove_file"), "link", () => setFile(null))].filter(Boolean));
  $("chat-input").focus();
}

function describeFailure(body, status) {
  if (status === 503) return tr("agent.no_key");
  const detail = Array.isArray(body?.detail) ? body.detail.join("; ") : body?.detail ?? status;
  return tr("agent.error", { message: typeof detail === "string" ? detail : JSON.stringify(detail) });
}

// The model broke down and the page has nothing better to show than a retry. It has when this turn brought the
// report, or when the model had dealt with the message already and the phase has a card of its own.
function unanswered(body) {
  if (!body.trace.some((e) => e.kind === "llm_error" || e.kind === "limit")) return false;
  const newReport = body.report_view && !agent.reportTurn;
  const dealtWith = body.trace.some((e) => e.kind === "tool" && e.ok && e.tool !== "read_document");
  return !newReport && !(dealtWith && ["clarify", "confirm"].includes(body.phase));
}

// A turn the worker typed, tapped or confirmed. Only a typed turn carries the selected file. A reply that
// arrives after 重新開始 belongs to the old conversation, so the epoch check drops it.
async function sendTurn(shown, input, file = null) {
  if (agent.busy) return false;
  const epoch = agent.epoch;
  agent.busy = true;
  agent.problem = null;
  const photo = file?.type.startsWith("image/") ? URL.createObjectURL(file) : null;
  agent.pending = { shown, photo, wait: file ? "agent.thinking.photo" : agent.case.confirmed && !agent.case.reported ? "agent.thinking.check" : "agent.thinking" };
  renderAgent();
  $("chat-card").scrollIntoView({ block: "nearest", behavior: "smooth" });
  const form = new FormData();
  form.append("payload", JSON.stringify({ case: agent.case, ...input, lang }));
  if (file) form.append("file", file);
  try {
    const response = await fetch("/api/agent/turn", { method: "POST", body: form });
    const body = await response.json().catch(() => null);
    if (epoch !== agent.epoch) return false;
    if (!response.ok) throw new Error(describeFailure(body, response.status));
    agent.case = body.case;
    agent.last = body;
    agent.turns.push({ message: shown, trace: body.trace, photo, file, failed: "message" in input && unanswered(body) });
    if (!body.report_view) agent.reportTurn = 0;
    else if (!agent.reportTurn) agent.reportTurn = agent.turns.length;
    return true;
  } catch (error) {
    if (epoch === agent.epoch) agent.problem = error.message;
    return false;
  } finally {
    if (epoch === agent.epoch) {
      agent.busy = false;
      agent.pending = null;
      renderAgent();
      // The button that was pressed is gone, so keyboard focus would fall back to the top of the page.
      if (document.activeElement === document.body) $("chat-log").focus({ preventScroll: true });
    }
  }
}

async function sendMessage(text) {
  const file = $("chat-file").files[0];
  text = (text ?? "").trim() || (file ? tr("agent.attached", { name: file.name }) : "");
  if (!text || agent.busy) return;
  const epoch = agent.epoch;
  setInput("");
  setFile(null);
  // A message that did not go through returns to the box, before anything typed since.
  if (!await sendTurn(text, { message: text }, file) && epoch === agent.epoch) {
    setInput([text, $("chat-input").value].filter(Boolean).join("\n"));
    if (file && !$("chat-file").files.length) setFile(file);
  }
}

async function confirmFacts() {
  if (agent.busy) return;
  const epoch = agent.epoch;
  agent.busy = true;
  agent.problem = null;
  renderAgent();
  let body = null;
  try {
    const response = await fetch(`/api/agent/confirm?lang=${encodeURIComponent(lang)}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ case: agent.case }),
    });
    body = await response.json().catch(() => null);
    if (!response.ok) throw new Error(describeFailure(body, response.status));
  } catch (error) {
    if (epoch === agent.epoch) agent.problem = error.message;
    body = null;
  } finally {
    if (epoch === agent.epoch) {
      agent.busy = false;
      renderAgent();
    }
  }
  if (!body || epoch !== agent.epoch) return;
  agent.case = body.case;
  agent.last = { ...agent.last, phase: body.phase, facts: body.facts };
  const text = tr("agent.confirmed_message");
  await sendTurn(text, { message: text });
}

function resetAgent() {
  Object.assign(agent, freshAgent(), { epoch: agent.epoch + 1 });
  setFile(null);
  setInput("");
  renderAgent();
  $("chat-input").focus();
}

function acceptDrops(card) {
  const box = $("chat-form");
  card.addEventListener("dragover", (e) => { e.preventDefault(); box.classList.add("drop"); });
  card.addEventListener("dragleave", () => box.classList.remove("drop"));
  const take = (e, files) => {
    const file = [...files].find((f) => f.type.startsWith("image/") || f.type === "application/pdf");
    if (file) { e.preventDefault(); setFile(file); }
  };
  card.addEventListener("drop", (e) => { e.preventDefault(); box.classList.remove("drop"); take(e, e.dataTransfer.files); });
  $("chat-input").addEventListener("paste", (e) => take(e, e.clipboardData.files));
}

window.initAgent = function () {
  if (!meta.agent) { $("tab-agent").disabled = true; $("tab-agent").title = tr("agent.no_key"); }
  for (const tab of document.querySelectorAll(".modes .mode")) tab.addEventListener("click", () => setMode(tab.dataset.mode));
  $("chat-form").addEventListener("submit", (e) => { e.preventDefault(); sendMessage($("chat-input").value); });
  $("chat-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendMessage($("chat-input").value); }
  });
  $("chat-input").addEventListener("input", growInput);
  $("chat-file").addEventListener("change", showFile);
  $("agent-reset").addEventListener("click", resetAgent);
  acceptDrops($("chat-card"));
  setMode(meta.agent && new URLSearchParams(location.search).get("mode") === "agent" ? "agent" : "form");
};

window.onLangChange = () => renderAgent();
