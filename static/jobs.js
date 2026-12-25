// The engine's record holds one employer, so the form holds one company at a time. A job is one company's part of the
// form as typed: every box as text and every row of shifts, half-filled ones too. This file says which company a photo
// belongs to and what each part says. It never touches the page.
const FIELDS = ["relationship", "shift_system", "special_hours_arrangement", "responsibility_system",
  "overtime_consent", "pay_basis", "week_starts_on"];
const TEXT_BOXES = ["worker_name", "employer_name", "city", "period_start", "period_end", "agreed_wage",
  "agreed_monthly_hours", "gross_pay"];
const CHECK_BOXES = ["domestic_worker", "self_reported"];
const BLANK_RECORD = {
  employment: { relationship: "employee", shift_system: "unknown", special_hours_arrangement: "no",
    responsibility_system: "no", overtime_consent: "unknown", pay_basis: "hourly", week_starts_on: "unknown" },
  shifts: [],
};

const safeJson = (text) => { try { return JSON.parse(text); } catch { return null; } };
const shiftAsTyped = ({ date, start, end, break_minutes }) => ({ date: String(date ?? ""),
  start: String(start ?? "").slice(0, 5), end: String(end ?? "").slice(0, 5), break_minutes: String(break_minutes ?? 0) });
const shiftKey = (shift) => `${shift.date} ${shift.start} ${shift.end}`;
// A shift that ends before it starts runs into the next day. A time still missing overlaps nothing.
const hoursOf = ({ date, start, end }) => {
  const [from, to] = [start, end].map((time) => Date.parse(`${date}T${time}Z`));
  return { from, to: to > from ? to : to + 86400000 };
};
const overlap = (a, b) => hoursOf(a).from < hoursOf(b).to && hoursOf(b).from < hoursOf(a).to;
const paidIn = (slips) => slips.reduce((sum, slip) => sum + Number(slip.gross_pay), 0);

// `job` answers what the record leaves out.
function recordJob(record, job = {}) {
  const employment = record.employment ?? {};
  const name = (who) => (who?.name === "—" ? "" : who?.name);
  // The form has one box for what the payslips say, so several payslips go in as their sum. `slips` keeps their dates.
  const slips = record.payslips ?? [];
  const text = {
    worker_name: name(record.worker), employer_name: name(record.employer), city: record.city,
    period_start: record.period?.start, period_end: record.period?.end,
    agreed_wage: employment.agreed_wage, agreed_monthly_hours: employment.agreed_monthly_hours,
    gross_pay: slips.length ? paidIn(slips) : "",
  };
  const next = {
    domestic_worker: !!employment.domestic_worker, self_reported: slips.some((slip) => !!slip.self_reported), slips,
    rows: (record.shifts ?? []).map(shiftAsTyped), json: JSON.stringify(record, null, 2), jsonEdited: false,
  };
  for (const box of TEXT_BOXES) next[box] = String(text[box] ?? "");
  for (const field of FIELDS) next[field] = employment[field] || job[field] || "";
  return next;
}

function jobRecord(job) {
  const employment = { agreed_wage: Number(job.agreed_wage), domestic_worker: job.domestic_worker };
  for (const field of FIELDS) employment[field] = job[field];
  if (job.agreed_monthly_hours !== "") employment.agreed_monthly_hours = Number(job.agreed_monthly_hours);
  const period = { start: job.period_start, end: job.period_end };
  const shifts = job.rows.filter((row) => row.date && row.start && row.end)
    .map((row) => ({ ...row, break_minutes: Number(row.break_minutes || 0) }));
  const record = {
    worker: { name: job.worker_name || "—" },
    employer: { name: job.employer_name || "—" },
    city: job.city, employment, period, shifts, payslips: [],
  };
  const base = safeJson(job.json);
  if (base) {
    // Phone, address and the person in charge have no box in the form. They stay only with the name they came with.
    if (base.worker?.name === record.worker.name) record.worker = { ...base.worker };
    if (base.employer?.name === record.employer.name) record.employer = { ...base.employer };
  }
  if (job.gross_pay !== "") {
    record.payslips = [{ period, gross_pay: Number(job.gross_pay), self_reported: job.self_reported }];
  }
  return record;
}

// Whether the payslips are for other dates than the record, such as one week out of two. The form has one figure for all
// of its dates, and the engine refuses such a record.
function otherDates(record) {
  const parts = (record.payslips ?? []).map((slip) => slip.period);
  if (!parts.length || ![record.period, ...parts].every(dated)) return false;
  const day = (text) => Date.parse(text) / 86400000;
  let next = day(record.period.start);
  for (const part of parts.sort((a, b) => day(a.start) - day(b.start))) {
    if (day(part.start) !== next) return true;
    next = day(part.end) + 1;
  }
  return next !== day(record.period.end) + 1;
}

// Another company of the same worker, in the same place. The dates are a guess until the worker or a photo gives them.
function nextJob(job) {
  const { worker, city, period } = jobRecord(job);
  return { ...recordJob({ ...BLANK_RECORD, worker, city, period }), guessed: dated(period) };
}

// The dates of the shifts, once one of them is outside the dates nextJob guessed. Null when the dates on the form stand.
function periodFromShifts(job) {
  const { period } = jobRecord(job);
  const days = job.rows.map((row) => row.date).filter(Boolean).sort();
  if (!job.guessed || days.every((day) => covers({ period }, day))) return null;
  const [start, end] = [days[0], days[days.length - 1]];
  if (job.pay_basis !== "monthly") return { start, end };
  const [year, month] = end.split("-").map(Number);  // a monthly wage is for whole months
  return { start: `${start.slice(0, 8)}01`, end: `${end.slice(0, 8)}${new Date(year, month, 0).getDate()}` };
}

const isBlank = (job) => !job.employer_name && !Number(job.agreed_wage) && !job.agreed_monthly_hours
  && job.gross_pay === "" && !job.jsonEdited && !job.rows.some((row) => row.date || row.start || row.end);

// Where the example opens: over the company shown, or another one, that is blank or still has the example's company
// name. Any other company is what the worker typed, so the example then goes after the last one.
function sampleSpot(jobs, current, samples) {
  const free = (job) => isBlank(job) || samples.some((sample) => job.employer_name === sample.employer.name);
  return [current, ...jobs.keys()].find((n) => free(jobs[n])) ?? jobs.length;
}

// Names are printed with or without accents, in full-width letters, with other spacing. Only Latin accents are dropped:
// Thai vowel signs are marks too, and they tell words apart.
const plain = (name) => (name ?? "").normalize("NFKD").toLowerCase()
  .replace(/[\u0300-\u036f\s\p{P}\p{S}]/gu, "").replace(/đ/g, "d");

// One name may hold the other, such as the company's with its branch. One character is too little to tell.
function alike(a, b) {
  const [short, long] = [plain(a), plain(b)].sort((x, y) => x.length - y.length);
  return short === long ? short !== "" : short.length > 1 && long.includes(short);
}

// The schedule may give the worker's name in Chinese and the form in Vietnamese: that is not another worker.
const script = (name) => ["Han", "Thai", "Latin"].find((s) => new RegExp(`\\p{Script=${s}}`, "u").test(name));
const unlike = (a, b) => plain(a) !== "" && plain(b) !== "" && script(a) === script(b) && !alike(a, b);
const sameCompany = (a, b) => alike(a.employer_name, b.employer_name) && !unlike(a.worker_name, b.worker_name);

const draftDates = (draft) => [draft.pay_period_start, draft.pay_period_end, ...draft.shifts.map((s) => s.date)]
  .filter(Boolean);

// Whether the pay on the form is still that of the payslips. A figure typed over theirs is for the dates on the form.
const samePay = (job) => job.slips.length > 0 && paidIn(job.slips) === Number(job.gross_pay);

// The dates that the payslips print, once the worker has moved the dates on the form off every one of them. The year was
// misread, for example, and the pay is then for the dates on the form.
function movedOff(job) {
  const { period } = jobRecord(job);
  const printed = job.slips.map((slip) => slip.period).filter(dated);
  return printed.every((dates) => apart(dates, period)) ? printed : [];
}

// Whether the pay on the form is that of the payslips, for the dates that they print.
const fromSlips = (job) => samePay(job) && !movedOff(job).length;
const slipsOf = (job) => (fromSlips(job) ? job.slips : jobRecord(job).payslips);
const payPeriod = (draft) => ({ start: draft.pay_period_start, end: draft.pay_period_end });
// Where a date is missing nobody can tell.
const dated = (period) => Boolean(period?.start && period.end);
const apart = (a, b) => dated(a) && dated(b) && (a.end < b.start || b.end < a.start);
// Payslips for the two halves of a month may both print the day between them, such as the 15th.
const follows = (a, b) => dated(a) && dated(b) && a.start < a.end && b.start < b.end
  && (a.end === b.start || b.end === a.start);

const covers = ({ period }, date) => period.start <= date && date <= period.end;

// The dates of the shifts that no payslip covers, one range for each stretch between two payslips.
function unpaidDates(shifts, slips) {
  if (!slips.every(({ period }) => dated(period))) return [];
  const ranges = {};
  for (const date of shifts.map((shift) => shift.date).sort()) {
    if (slips.some((slip) => covers(slip, date))) continue;
    const before = slips.filter(({ period }) => period.end < date).length;
    ranges[before] = { start: ranges[before]?.start ?? date, end: date };
  }
  return Object.values(ranges);
}

// The stretches of a week or more without a shift on the form, in the dates that the pay is for. Pay for shifts that are
// missing there would count as pay for the ones listed. Someone who works one day a week has six days between.
function gapDates(shifts, periods) {
  if (!periods.every(({ start, end }) => Date.parse(start) <= Date.parse(end))) return [];
  const later = (date, days) => new Date(Date.parse(date) + days * 86400000).toISOString().slice(0, 10);
  const spans = [];
  for (const { start, end } of [...periods].sort((a, b) => Date.parse(a.start) - Date.parse(b.start))) {
    const last = spans[spans.length - 1];
    if (last && start <= later(last.end, 1)) last.end = end > last.end ? end : last.end;
    else spans.push({ start, end });
  }
  return spans.flatMap(({ start: from, end: to }) => {
    const worked = shifts.map(({ date }) => date).filter((date) => from <= date && date <= to).sort();
    const free = [];
    let start = from;
    for (const date of [...worked, later(to, 1)]) {
      if (date >= later(start, 7)) free.push({ from, to, start, end: later(date, -1) });
      start = later(date, 1);
    }
    return free;
  });
}

// What a check sends, the payslips that it leaves out, and the dates that it takes as not paid yet. An hourly wage is
// owed for the shifts listed, so a payslip for dates without a single one would count as pay for the others. A monthly
// wage is owed for the dates on the form, with or without shifts, so only a payslip `outside` them stays out. A day
// that two payslips share is for the one that has other days as well, or for both where neither has. A figure
// that the worker typed is his own. Without a payslip that counts, the pay is taken to be the agreed wage. `moved` is
// what the payslips print where the pay counts for the dates on the form instead: only the worker knows whether they were
// misread or are for another month. `gaps` is where the pay may be for shifts that are not on the form.
function checkRecord(job) {
  const record = jobRecord(job);
  const gaps = (slips) => gapDates(record.shifts,
    slips.every(({ period }) => dated(period)) ? slips.map(({ period }) => period) : [record.period]);
  if (!fromSlips(job)) {
    return { record, left: [], unpaid: [], moved: samePay(job) ? movedOff(job) : [], gaps: gaps(record.payslips) };
  }
  const outside = job.pay_basis !== "hourly";
  const { period } = record;
  const dates = record.shifts.map(({ date }) => date);
  const beside = (slip, test) => job.slips.some((other) => follows(other.period, slip.period) && test(other));
  // Only the first or the last day of the form is in the payslip.
  const edge = (slip) => slip.period.end === period.start || slip.period.start === period.end;
  const own = (slip) => (outside ? !apart(slip.period, period) && !edge(slip)
    : dates.some((date) => covers(slip, date) && !beside(slip, (other) => covers(other, date))));
  const counts = (slip) => (outside ? !apart(slip.period, period) && !(beside(slip, own) && edge(slip))
    : !dated(slip.period) || dates.some((date) => covers(slip, date)
      && !beside(slip, (other) => covers(other, date) && own(other))));
  const counted = job.slips.filter(counts);
  record.payslips = counted.length ? [{ ...record.payslips[0], gross_pay: paidIn(counted) }] : [];
  return { record, left: job.slips.filter((slip) => !counts(slip)).map((slip) => ({ ...slip, outside })),
           unpaid: counted.length ? unpaidDates(record.shifts, job.slips) : [], moved: [], gaps: gaps(counted) };
}

function addDraft(job, draft) {
  const next = { ...job, rows: job.rows.filter((row) => row.date || row.start || row.end) };
  // The same photo read twice must not list its shifts twice.
  const listed = new Set(next.rows.map(shiftKey));
  next.rows.push(...draft.shifts.map(shiftAsTyped).filter((shift) => !listed.has(shiftKey(shift))));
  next.worker_name = next.worker_name || (draft.worker_name ?? "");
  next.employer_name = next.employer_name || (draft.employer_name ?? "");
  if (draft.hourly_wage || draft.monthly_wage) {
    next.pay_basis = draft.hourly_wage ? "hourly" : "monthly";
    next.agreed_wage = String(draft.hourly_wage || draft.monthly_wage);
  }
  next.slips = slipsOf(job);
  if (draft.gross_pay != null) {
    // The payslip of another month comes on top. One for the same days takes the place of the one before.
    const period = payPeriod(draft);
    const others = next.slips.filter((slip) => apart(slip.period, period) || follows(slip.period, period));
    next.slips = [{ period, gross_pay: draft.gross_pay }, ...others];
    next.gross_pay = String(paidIn(next.slips));
    next.self_reported = others.length > 0 && job.self_reported;
  }
  // The period widens to hold every shift and pay period so far: a second photo may be the second half.
  const dates = [next.period_start, next.period_end, ...draftDates(draft),
    ...next.rows.filter((row) => row.start && row.end).map((row) => row.date)].filter(Boolean).sort();
  next.period_start = dates[0] ?? "";
  next.period_end = dates[dates.length - 1] ?? "";
  next.guessed = Boolean(job.guessed) && !draftDates(draft).length;
  return { ...next, json: JSON.stringify(jobRecord(next), null, 2), jsonEdited: false };
}

// The figures that a further photo of one company changed. Only the worker knows which one is right. `read` is the
// figure on the photo where the box now holds the sum of several payslips. `undated` means that the two payslips may be
// for the same days or not. Two months often pay the same, so that is said even where the figures are equal.
function replaced(before, after, draft) {
  const differs = (box) => before[box] !== after[box] && Number(before[box]) !== Number(after[box]);
  const change = (box, more) => ({ box, from: before[box], to: after[box], ...more });
  const changes = Number(before.agreed_wage) ? ["pay_basis", "agreed_wage"].filter(differs).map((box) => change(box)) : [];
  if (before.gross_pay === "" || draft.gross_pay == null) return changes;
  const periods = [payPeriod(draft), ...slipsOf(before).map((slip) => slip.period)];
  if (!periods.every(dated)) return [...changes, change("gross_pay", { undated: true })];
  if (!differs("gross_pay")) return changes;
  return [...changes, change("gross_pay", after.slips.length > 1 && { read: String(draft.gross_pay) })];
}

// `rule` says why the photo went where it did, and `choice` is the worker's own answer to that: "here", "new", or the
// place in the list of the company that it belongs to. `near` is the company that the photo was compared with. The jobs
// passed in are left as they were.
function placeDraft(jobs, current, draft, { samples = [], choice } = {}) {
  const here = jobs[current];
  const find = (test) => [current, ...jobs.keys()].find((n) => test(jobs[n]));
  const read = draft.shifts.map(shiftAsTyped);
  const lists = (rows, shift) => rows.some((row) => shiftKey(row) === shiftKey(shift));
  const addsShifts = read.some((shift) => !lists(here.rows, shift));
  // A company has one wage: with this photo added, the shifts already listed would be paid at the wage on the photo.
  const otherWage = (job) => replaced(job, addDraft(job, draft), draft).some(({ box }) => box !== "gross_pay");
  // Other hours on a day that is listed already. A photo that repeats a shift is of the same schedule.
  const otherHours = (job) => !read.some((shift) => lists(job.rows, shift))
    && jobRecord(job).shifts.some(({ date }) => read.some((shift) => shift.date === date));
  const named = (job) => sameCompany(job, draft) && plain(job.employer_name) === plain(draft.employer_name);
  // Of several companies with this name, the one whose wage and hours fit the photo comes first.
  const exact = find((job) => named(job) && !otherWage(job) && !otherHours(job)) ?? find(named);
  // A photo that does not name the company is known by its shifts when they are all at another company already.
  const repeated = (job) => !plain(draft.employer_name) && addsShifts && read.every((shift) => lists(job.rows, shift));
  const match = exact ?? find((job) => sameCompany(job, draft) || repeated(job));
  const namesake = find((job) => alike(job.employer_name, draft.employer_name));
  const told = Number.isInteger(choice) ? choice : undefined;
  const near = told ?? match ?? (plain(here.employer_name) ? namesake ?? current : current);

  const untouched = (sample) => JSON.stringify(jobRecord(here)) === JSON.stringify(jobRecord(recordJob(sample, here)));
  const isNews = plain(draft.employer_name) || addsShifts;
  const firstRule = () => {
    if (match !== undefined) {
      // The company shown was opened for something: a photo that does not fit its namesake is for this one.
      if (isBlank(here) && otherWage(jobs[match])) return "wage";
      if (isBlank(here) && otherHours(jobs[match])) return "day";
      // Shops of one chain print the same name, so a photo that does not fit may be split off from its namesake too.
      return exact === undefined || otherWage(jobs[match]) || otherHours(jobs[match]) ? "alike" : "same";
    }
    if (isBlank(here)) return "blank";
    if (isNews && samples.some(untouched)) return "sample";
    if (plain(draft.employer_name) && plain(here.employer_name)) return namesake === undefined ? "new" : "worker";
    if (addsShifts && jobRecord(here).shifts.length && otherWage(here)) return "wage";
    return otherHours(here) ? "day" : "here";
  };
  const rule = told === undefined ? choice ?? firstRule() : "here";

  const joins = ["same", "alike", "here"].includes(rule);
  let at = joins ? near : current;
  let into = rule === "sample" ? recordJob(BLANK_RECORD) : jobs[at];
  if (["new", "worker", "wage", "day"].includes(rule)) {
    const empty = [current, ...jobs.keys()].find((n) => n !== near && isBlank(jobs[n]));
    at = empty ?? jobs.length;
    into = jobs[empty] ?? nextJob(jobs[near]);
  }
  // What was carried over from another company yields to what the photo says, unless this company has used it already.
  if (!joins && unlike(into.worker_name, draft.worker_name)) into = { ...into, worker_name: "" };
  const unused = into.gross_pay === "" && !jobRecord(into).shifts.length;
  const carried = into.guessed || jobs.some((job, n) => n !== at && job.period_start === into.period_start
    && job.period_end === into.period_end);
  if (unused && carried && draftDates(draft).length) into = { ...into, period_start: "", period_end: "" };
  // Once the worker says that it is one company, the hours on the photo take the place of the ones that they overlap.
  const twice = joins && choice !== undefined
    ? into.rows.filter((row) => !lists(read, row) && read.some((shift) => overlap(row, shift))) : [];
  if (twice.length) into = { ...into, rows: into.rows.filter((row) => !twice.includes(row)) };
  const after = [...jobs];
  after[at] = addDraft(into, draft);
  const changes = joins ? replaced(jobs[at], after[at], draft) : [];
  if (twice.length) changes.push({ box: "shifts", count: twice.length });
  return { jobs: after, current: at, near, rule, changes };
}
