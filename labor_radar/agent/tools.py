"""The only way the model touches the case. Each tool states the phases it may run in.

A tool never raises on bad arguments. It returns {"error": ...} so the model can correct itself.
`ALLOWED` is the policy: the model is shown only the tools of the current phase, and a call to
any other tool is refused here too.
"""

import json
import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

from labor_radar import extraction, paperwork, referrals, report
from labor_radar.agent import guard, questions
from labor_radar.agent.case import (
    FIELDS,
    MAX_PAYSLIPS,
    MAX_SHIFTS,
    Case,
    Phase,
    Provenance,
    Source,
    Turn,
    facts_state,
    gaps,
    get_path,
    materialize,
    normalize_shift,
    payslips_without_shifts,
    put_path,
    shift_key,
    source_of,
)
from labor_radar.engine import assess
from labor_radar.i18n import CATALOGS, t
from labor_radar.intake import PaySlipIn, parse_record
from labor_radar.rules import law
from labor_radar.rules.registry import RULES

SOURCES = Path(law.__file__).parent / "sources.md"
MAX_FACTS = 40
MAX_SHIFTS_PER_FACT = 100
MAX_UNREADABLE = 10
VIEW_ITEMS = 3
VIEW_DATES = 10


@dataclass(frozen=True)
class Attachment:
    data: bytes = field(repr=False)
    mime: str
    name: str = ""


@dataclass(frozen=True)
class Grounded:
    text: str
    facts: dict | None
    """The facts the text was derived from, or None when it does not depend on them, like the law."""


@dataclass
class Ctx:
    lang: str
    attachment: Attachment | None = None
    today: date = field(default_factory=date.today)
    grounded: list[Grounded] = field(default_factory=list)
    """Text a tool produced from the engine or the law. The guard accepts its numbers."""
    refused: extraction.Draft | None = None
    """What the attached photo says when it was left out, so that it is not read again once the worker's answer lets
    it in."""
    start: Case | None = None
    """The case this message's data is compared with, and goes back to when that data may be another job's."""
    employer: str = ""
    """The employer this message is about: the one its photo names, until the worker's words name another."""
    same: Turn | None = None
    """The earlier message that was left out, once the worker has said it is from the same employer. Its words may be
    quoted too."""
    paid_before: bool = False
    """Whether a pay was stored before this message. A pay both typed and shown by the photo sent along is one pay."""

    def ground(self, text: str, case: Case | None = None) -> None:
        """Text derived from `case` vouches for its numbers only while those facts hold."""
        self.grounded.append(Grounded(text, facts_state(case) if case is not None else None))

    def grounding(self, case: Case) -> list[str]:
        facts = facts_state(case)
        return [g.text for g in self.grounded if g.facts is None or g.facts == facts]


Handler = Callable[[Case, dict, Ctx], tuple[Case, dict]]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict
    handler: Handler
    needs_attachment: bool = False

    @property
    def declaration(self) -> dict:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}


def _error(case: Case, message: str, **extra: Any) -> tuple[Case, dict]:
    return case, {"error": message, **extra}


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).casefold()


def _quote_problem(quote: Any, texts: list[str]) -> str | None:
    if not isinstance(quote, str) or not quote.strip():
        return "quote is required: copy the words of the worker's message that state this fact"
    if len(quote) > 300 or not any(_squash(quote) in _squash(text) for text in texts):
        return ("quote must be copied exactly from the message the worker just typed; do not paraphrase or "
                "translate it, and do not quote an earlier message or a tapped option")
    return None


def _bare(text: str) -> str:
    """The letters and digits only, so that spaces, punctuation and 臺 for 台 make no difference."""
    kept = (c for c in _squash(text) if unicodedata.category(c)[0] not in "PSZC")
    return "".join(kept).replace("臺", "台")


SAME_EMPLOYER = {_bare(catalog["agent.same_employer"]) for catalog in CATALOGS.values()}
DENIAL = r"(?:不|không|bukan|tidak|ไม่)(?:是|phải|là|ใช่)*"
TAKES_BACK = re.compile("不|錯|không|nhầm|sai|bukan|tidak|salah|ไม่|ผิด")
ANOTHER_JOB = re.compile(
    "(?:另外?[一那]?|還有一|第二)[份個](?:工作|打工|兼差|兼職)|(?:另外?[一那]?|第二)[家間]|(?<![特個分])別(?:的工作|[家間])"
    "|(?:côngviệc|việclàm|(?<!làm)việc|côngty|chỗlàm(?:việc)?)(?:khác|nữa|thứhai)"
    "|(?:pekerjaan|perusahaan|tempatkerja)(?:lain|kedua)|งานอื่น|อีกงาน|งานที่(?:สอง|2)|บริษัทอื่น|อีกบริษัท")
"""How a worker says that data is another job's. Matched on `_squash` text, so it holds no spaces."""
JOB_DATA = ("shifts", "payslips.gross_pay", "employment.agreed_wage")


def _says(text: str, words: str) -> bool:
    """The worker typed these words, and they are not a no: 不是同一家 holds 是同一家 too, and 是另一家 is a no."""
    text, words = _bare(text), _bare(words)
    return bool(words) and not re.match(DENIAL, words) and not ANOTHER_JOB.search(words) and any(
        not re.search(f"{DENIAL}$", text[:found.start()]) for found in re.finditer(re.escape(words), text))


def _agrees(text: str, quote: Any) -> bool:
    """The worker answers that it is the same employer. 不，是同一家 is a yes, so its last clause is read alone too."""
    clauses = [clause for part in re.split(r"[,，.。;；!！\n]", text) if (clause := _bare(part))]
    return bool({_bare(text), *clauses[-1:]} & SAME_EMPLOYER) or (isinstance(quote, str) and _says(text, quote))


def _another_job(case: Case) -> bool:
    return ANOTHER_JOB.search(_squash(case.typed_now())) is not None


def _has(case: Case, *paths: str) -> bool:
    return any(get_path(case.draft, path) not in (None, []) for path in paths)


def _sources(case: Case) -> list[Provenance]:
    """Where the stored shifts and payslip came from, with the employer each named. Before there are any, the wage
    goes with the employer on record."""
    keys = [shift_key(shift) for shift in case.draft.get("shifts", [])]
    if _has(case, "payslips.gross_pay"):
        keys.append("payslips.gross_pay")
    if not keys and _has(case, "employment.agreed_wage"):
        return [Provenance(source=source_of(case, "employer.name").source,
                           employer=get_path(case.draft, "employer.name") or "")]
    return [source_of(case, key) for key in keys]


def _employers(case: Case) -> set[str]:
    return {_bare(source.employer) for source in _sources(case)}


def _names_another(case: Case, name: str) -> bool:
    """A name inside the other may be one employer: 小明商行 and 小明商行信義店."""
    key, known = _bare(name), _employers(case)
    return bool(key) and key not in known and any(n and n not in key and key not in n for n in known)


def _known_same(case: Case, name: str, *, printed: bool) -> bool:
    """The stored data has a source that names this employer, or every source is a photo that names one. Only asked
    about a name that `_names_another` lets through, so those names hold each other."""
    key, sources = _bare(name), _sources(case)
    photos = bool(sources) and all(s.employer and s.source is Source.PHOTO for s in sources)
    return key in _employers(case) or (printed and bool(key) and photos)


def _more_shifts(start: Case, new: Case) -> bool:
    return len(new.draft.get("shifts", [])) > len(start.draft.get("shifts", []))


def _adds_work(start: Case, new: Case) -> bool:
    pay = get_path(new.draft, "payslips.gross_pay")
    return _more_shifts(start, new) or pay not in (None, get_path(start.draft, "payslips.gross_pay"))


def _in_doubt(start: Case, new: Case, name: str, wage: Any, *, printed: bool, another: bool) -> bool:
    """Whether what this message adds to `start` may be another job's. `another` means that the worker says so. One wage
    pays every shift, so once there are shifts two signs of three are enough: the employer is not known to be the same,
    shifts or a payslip are added, the wage differs."""
    key = _bare(name)
    if printed and key and key in _employers(start):
        return False
    if another and _has(start, *JOB_DATA) and new.draft != start.draft:
        return True
    adds, agreed = _adds_work(start, new), get_path(start.draft, "employment.agreed_wage")
    # While a question is open, data that names no employer may be either job's.
    if not key and (adds or wage not in (None, agreed)) and start.pending() is not None:
        return True
    other_wage = None not in (agreed, wage) and wage != agreed
    if _names_another(start, name):
        renamed = get_path(new.draft, "employer.name") != get_path(start.draft, "employer.name")
        return printed or adds or other_wage or renamed
    if not _has(start, "shifts"):
        return False
    # A wage or a pay typed without a name is about this employer. More shifts, or a photo, may not be.
    shown = bool(key) or printed or _more_shifts(start, new)
    unsure = shown and not _known_same(start, name, printed=printed)
    return unsure + adds + other_wage > 1


def _answer_problem(case: Case, name: str, args: dict, ctx: Ctx) -> str | None:
    """Why the worker's word that this is the same employer does not count yet, None once it does. It counts only
    after a reply asked, or the words that first mention another job could be taken as the answer. The worker may take
    it back, so the last yes or no they typed decides."""
    if ctx.same is not None:
        return None
    if (pending := case.pending()) is None:
        return "The worker was not asked about this in an earlier reply, so same_employer_quote cannot settle it yet."
    asked, typed = pending
    key, about = _bare(name), {_bare(asked.left_out), *_employers(case)} - {""}
    if key and key not in _bare(asked.typed) and not any(key in other or other in key for other in about):
        return f"The worker was asked about {asked.left_out or 'data that names no employer'}, not about {name}."
    for text in reversed(typed):
        if _agrees(text, args.get("same_employer_quote")):
            ctx.same = asked
            return None
        if TAKES_BACK.search(_squash(text)) or ANOTHER_JOB.search(_squash(text)):
            break
    return ("If the worker has answered that it is the same employer, call this tool again now with "
            "same_employer_quote, copied exactly from that answer.")


def _given(facts: list, path: str) -> set:
    """The different values one call gives for a field, without those the field refuses."""
    given = set()
    for fact in facts:
        if isinstance(fact, dict) and fact.get("path") == path:
            with suppress(ValueError):
                given.add(FIELDS[path].parse(fact.get("value")))
    return given


def _employer_meant(case: Case, facts: list, ctx: Ctx, another: bool) -> str:
    """The employer typed facts are about: the one this message names, the one the worker was just asked about, or the
    one they named before, as long as the stored data is from there. "" when that is not known, as for facts that the
    worker says are another job's."""
    named = ""
    for fact in facts:
        if isinstance(fact, dict) and fact.get("path") == "employer.name" and isinstance(fact.get("value"), str):
            named = ctx.employer = fact["value"].strip()[:100]
    if named or (ctx.employer and not another):
        return named or ctx.employer
    if pending := case.pending():
        # Only facts copied from the message that was left out are known to be about its employer.
        now = _squash(case.typed_now())
        copied = any(isinstance(fact, dict) and isinstance(fact.get("quote"), str) and _squash(fact["quote"]) not in now
                     for fact in facts)
        return (pending[0].left_out or "") if copied else ""
    said = get_path(case.draft, "employer.name") if not another and _said_by_worker(case, "employer.name") else ""
    known = _employers(ctx.start)
    return said if said and (not known or _bare(said) in known) else ""


def _unwritable(case: Case, lang: str, *names: str) -> str:
    stopped = [name for name in names if name and guard.check(name, case, None, (), lang)]
    return (f" Do not write {' or '.join(stopped)} in the reply, because the number in the name is stopped. "
            f"Call it the shop in this photo, or the shop checked here.") if stopped else ""


def _leave_out(name: str, unsettled: str, ctx: Ctx) -> tuple[Case, dict]:
    """Put the case back and ask. The mark on the message lets the worker's next words count as the answer."""
    case = ctx.start.model_copy(deep=True)
    for turn in case.history[-1:]:
        turn.left_out = name
    ctx.start = case
    known = next((s.employer for s in _sources(case) if s.employer), "") or get_path(case.draft, "employer.name") or ""
    message = (
        f"this was not stored, because it may be another job's: it {f'is about {name}' if name else 'names no employer'}, "
        f"and the data stored earlier {f'is from {known}' if known else 'names no employer'}. One conversation checks "
        f"one employer, because one wage is used for every shift. Facts from this message that are no longer in the "
        f"data table were taken out again, so do not say that they were noted. Ask what ask_worker says. The page adds "
        f"how to go on. {unsettled} Another job: the worker finishes this one here, prints the result and presses "
        f"「{t(ctx.lang, 'agent.new')}」, which clears this conversation, or fills in each employer in the "
        f"「{t(ctx.lang, 'agent.tab.form')}」 tab." + _unwritable(case, ctx.lang, name, known))
    return _error(case, message, ask_worker=[
        f"Ask whether {name or 'this data'} and {known or 'the data stored earlier'} are from one employer."])


def _answered(case: Case) -> None:
    """The answer lets in the data it was asked about and nothing after it."""
    for turn in case.history:
        turn.left_out = None


def _number_problem(path: str, value: Any, quote: str) -> str | None:
    """A number is the worker's only if the quoted words say that number."""
    if type(value) not in (int, float) or ("num", Decimal(str(value)).normalize()) in guard.tokens(quote):
        return None
    return f"{path} {value} is not in the quote; quote the worker's words that give this number"


def _add_shifts(case: Case, value: Any, provenance: Provenance) -> str | None:
    if not isinstance(value, list) or not value or len(value) > MAX_SHIFTS_PER_FACT:
        return f"value must be a list of 1 to {MAX_SHIFTS_PER_FACT} shifts like {{date, start, end, break_minutes}}"
    try:
        shifts = [normalize_shift(raw) for raw in value]
    except ValueError as error:
        return str(error)
    if problem := _too_many_shifts(case, shifts):
        return problem
    for shift in shifts:
        put_shift(case, shift, provenance)
    return None


def _too_many_shifts(case: Case, added: list[dict]) -> str | None:
    total = len({shift_key(s) for s in [*case.draft.get("shifts", []), *added]})
    if total > MAX_SHIFTS:
        return (f"a case holds at most {MAX_SHIFTS} shifts and this would make {total}; nothing from this list "
                "was stored. Ask the worker about one pay period at a time")
    return None


def put_shift(case: Case, shift: dict, provenance: Provenance) -> None:
    key = shift_key(shift)
    others = [s for s in case.draft.get("shifts", []) if shift_key(s) != key]
    case.draft["shifts"] = [*others, shift]
    case.provenance[key] = provenance


def _remove_shifts(case: Case, value: Any) -> str | None:
    if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
        return "value must be a list of dates written YYYY-MM-DD"
    kept = [s for s in case.draft.get("shifts", []) if s["date"] not in value]
    if len(kept) == len(case.draft.get("shifts", [])):
        return f"no shift is recorded on {', '.join(value)}"
    for shift in case.draft["shifts"]:
        if shift["date"] in value:
            case.provenance.pop(shift_key(shift), None)
    case.draft["shifts"] = kept
    return None


def _apply_fact(case: Case, item: Any, texts: list[str], employer: str) -> str | None:
    if not isinstance(item, dict):
        return "each fact must be an object with path, value and quote"
    path, value, quote = item.get("path"), item.get("value"), item.get("quote")
    if problem := _quote_problem(quote, texts):
        return problem
    provenance = Provenance(source=Source.USER, quote=quote.strip(), employer=employer)
    if path == "shifts":
        return _add_shifts(case, value, provenance)
    if path == "shifts.remove":
        return _remove_shifts(case, value)
    spec = FIELDS.get(path) if isinstance(path, str) else None
    if spec is None:
        return f"unknown path {path!r}; the paths are: {', '.join([*FIELDS, 'shifts', 'shifts.remove'])}"
    try:
        parsed = spec.parse(value)
    except ValueError as error:
        return f"{path} {error}"
    if problem := _number_problem(path, parsed, quote):
        return problem
    _store(case, path, parsed, provenance)
    return None


def _store(case: Case, path: str, value: Any, provenance: Provenance) -> None:
    put_path(case.draft, path, value)
    case.provenance[path] = provenance
    question = questions.BY_PATH.get(path)
    if question and question.id not in case.answered:
        case.answered.append(question.id)


def _settled(before: Case, after: Case) -> Case:
    return after.changed() if facts_state(before) != facts_state(after) else after


def apply_tap(case: Case, tap: questions.Tap, lang: str) -> tuple[Case, str]:
    """The worker's tapped answer, stored without the model and quoted in the option's words. Returns the
    case and the line the history records for the worker."""
    question = questions.BY_ID[tap.question]
    label = questions.option_label(lang, question, tap.option)
    tapped = case.model_copy(deep=True)
    _store(tapped, question.path, tap.option, Provenance(source=Source.USER, quote=label))
    return _settled(case, tapped), f"{questions.question_text(lang, question)} → {label}"


def _outcome(before: Case, after: Case, result: dict, lang: str) -> tuple[Case, dict]:
    """The result a fact-changing tool returns: what the case now holds and what is still open, so the
    model need not ask again."""
    after = _settled(before, after)
    result["phase"] = questions.phase(after).value
    if problems := gaps(after):
        result["gaps"] = problems
    else:
        result["questions"] = _unanswered(questions.describe(after, lang))
    return after, result | _not_counted(after)


def _not_counted(case: Case) -> dict:
    """The payslips left out of the pay, so that the model can tell the worker which ones."""
    told = [f"The payslip for {slip.period.start} to {slip.period.end}, {slip.gross_pay.normalize():f} NTD, is not counted "
            f"as pay, because no shift on those days is stored. Tell the worker." for slip in payslips_without_shifts(case)]
    return {"payslips_not_counted": told} if told else {}


def _unanswered(described: dict) -> list[dict]:
    """The open questions as the model reads them. How much an answer could change is the engine's finding: the
    worker sees it on the question card, the model sees nothing the engine found until the worker confirms."""
    return [{k: v for k, v in q.items() if k != "what_changes"} for q in described["questions"]]


def set_facts(case: Case, args: dict, ctx: Ctx) -> tuple[Case, dict]:
    facts = args.get("facts")
    if not isinstance(facts, list) or not 0 < len(facts) <= MAX_FACTS:
        return _error(case, f"facts must be a list of 1 to {MAX_FACTS} items {{path, value, quote}}")
    names = {_bare(name) for name in _given(facts, "employer.name")} - {""}
    if len(names) > 1 or len(_given(facts, "employment.agreed_wage")) > 1:
        return _error(case, "this call gives two employers or two wages, and one conversation checks one job. Nothing "
                            "was stored. If they are two jobs, send only the first job's facts, and tell the worker that "
                            "the other job was not stored. If it is one job, send one name and the wage paid now")
    another = _another_job(case) or args.get("another_job") in (True, "true")
    name = _employer_meant(case, facts, ctx, another)
    unsettled = _answer_problem(case, name, args, ctx)
    left_out = case.history[-1].left_out if case.history else None
    if unsettled and left_out is not None:
        return _leave_out(left_out or name, unsettled, ctx)
    texts = [case.typed_now(), *([ctx.same.typed] if ctx.same else [])]
    stored = next((source.employer for source in _sources(case)), "")
    employer = name or (stored if unsettled else "")
    new = case.model_copy(deep=True)
    applied, rejected = [], []
    # A changed shift arrives as a removal and an addition. Removing second would delete the new one too.
    for item in sorted(facts, key=lambda f: not (isinstance(f, dict) and f.get("path") == "shifts.remove")):
        path = item.get("path") if isinstance(item, dict) else None
        if problem := _apply_fact(new, item, texts, employer):
            value = item.get("value") if isinstance(item, dict) else item
            rejected.append({"path": path, "value": json.dumps(value, ensure_ascii=False)[:120], "error": problem})
        else:
            applied.append(path)
    result: dict[str, Any] = {"applied": applied, "rejected": rejected}
    if not applied:
        result["error"] = "no fact was stored"
        return case, result
    if unsettled and _in_doubt(ctx.start, new, name, get_path(new.draft, "employment.agreed_wage"), printed=False,
                               another=another):
        return _leave_out(name, unsettled, ctx)
    if unsettled is None:
        _answered(new)
    pay_from = [source_of(c, "payslips.gross_pay") for c in (case, new)]
    if ctx.paid_before and "payslips.gross_pay" in applied and pay_from[0] != pay_from[1]:
        result["ask_worker"] = ["This pay replaced the pay stored earlier. Unless the worker said that it was corrected or "
                                "is the total, ask whether it is for another month, and if so ask them to type the total "
                                "pay of all the months."]
    result["stored_as"] = {p: _label(new, p) for p in applied if p in questions.BY_PATH}
    after, result = _outcome(case, new, result, ctx.lang)
    if unsettled is None or not _has(ctx.start, "shifts"):
        ctx.start = after
    return after, result


def _label(case: Case, path: str) -> str:
    """The wording of the option a stored answer stands for, so the model can see whether it picked the right one."""
    question = questions.BY_PATH[path]
    return questions.option_label("zh-TW", question, get_path(case.draft, path))


def _said_by_worker(case: Case, path: str) -> bool:
    stated = case.provenance.get(path)
    return stated is not None and stated.source is Source.USER


def _photo_set(case: Case, values: dict[str, Any], photo: Provenance, conflicts: list, rejected: list) -> None:
    """Values a photo shows together, such as a pay type and its wage, are stored together or not at all.
    A value the registry refuses drops the group. If the worker said otherwise for any of them, the
    worker's values stay and the photo's become conflicts."""
    parsed = {}
    for path, value in values.items():
        try:
            parsed[path] = FIELDS[path].parse(value)
        except ValueError as error:
            rejected.append({"path": path, "value": json.dumps(value)[:120], "error": f"{path} {error}"})
            return
    differs = {path: value for path, value in parsed.items() if get_path(case.draft, path) != value}
    if any(_said_by_worker(case, path) for path in differs):
        conflicts += [{"path": path, "kept": get_path(case.draft, path), "photo": value} for path, value in differs.items()]
        return
    for path, value in differs.items():
        put_path(case.draft, path, value)
        case.provenance[path] = photo


def _adds_up(a: PaySlipIn, b: PaySlipIn) -> bool:
    """The two pay different days. Payslips for the two halves of a month may both print the day between them."""
    first, second = sorted((a.period, b.period), key=lambda period: (period.start, period.end))
    return first.end < second.start or first.start < first.end == second.start < second.end


def _payslips(kept: list[PaySlipIn], draft: extraction.Draft) -> list[PaySlipIn]:
    """`kept` and this payslip, which comes last. It takes the place of those that pay the same days, so that a payslip
    sent twice or corrected counts once. [] when its dates cannot be used."""
    try:
        this = PaySlipIn.model_validate({"period": {"start": draft.pay_period_start, "end": draft.pay_period_end},
                                         "gross_pay": draft.gross_pay})
    except ValueError:
        return []
    return [*(slip for slip in kept if _adds_up(slip, this)), this][-MAX_PAYSLIPS:]


def read_document(case: Case, args: dict, ctx: Ctx) -> tuple[Case, dict]:
    if ctx.attachment is None:
        return _error(case, "no file is attached to this message")
    draft = ctx.refused
    if draft is None:
        try:
            draft = extraction.extract(ctx.attachment.data, ctx.attachment.mime, ctx.today)
        except extraction.ExtractionError as error:
            return _error(case, str(error))
    name = (draft.employer_name or "").strip()[:100]
    unsettled = _answer_problem(case, name, args, ctx)
    photo = Provenance(source=Source.PHOTO, employer=name)
    new = case.model_copy(deep=True)
    conflicts: list = []
    rejected: list = []
    shifts = []
    for raw in draft.shifts:
        try:
            shifts.append(normalize_shift({"date": raw.date.isoformat(), "start": raw.start.strftime("%H:%M"),
                                           "end": raw.end.strftime("%H:%M"), "break_minutes": raw.break_minutes or 0}))
        except ValueError as error:
            rejected.append({"path": "shifts", "value": raw.date.isoformat(), "error": str(error)})
    if problem := _too_many_shifts(new, shifts):
        rejected.append({"path": "shifts", "value": f"{len(shifts)} shifts", "error": problem})
        shifts = []
    for shift in shifts:
        existing = new.provenance.get(shift_key(shift))
        if existing and existing.source is Source.USER:
            continue
        put_shift(new, shift, photo)
    wage = (("hourly", draft.hourly_wage) if draft.hourly_wage
            else ("monthly", draft.monthly_wage) if draft.monthly_wage else None)
    if wage:
        _photo_set(new, {"employment.pay_basis": wage[0], "employment.agreed_wage": wage[1]}, photo, conflicts, rejected)
    asks = []
    if draft.gross_pay is not None:
        kept = source_of(case, "payslips.gross_pay").slips
        slips, pay = _payslips(kept, draft), {"payslips.gross_pay": draft.gross_pay}
        days = [date.fromisoformat(shift["date"]) for shift in new.draft.get("shifts", [])]
        without_shifts = [slip.period for slip in slips
                          if not any(slip.period.start <= day <= slip.period.end for day in days)]
        # The dates of a pay stored without them do not matter once this payslip covers every shift.
        covers = bool(days and slips) and all(slips[-1].period.start <= day <= slips[-1].period.end for day in days)
        if get_path(case.draft, "payslips.gross_pay") is not None and not (kept and slips) and not covers:
            asks.append("Ask whether this payslip and the pay stored earlier are for different months. The dates do not "
                        "tell, and only one amount is stored. If they are, ask the worker to type the total pay of all "
                        "the months.")
        elif slips:
            pay = {"payslips.gross_pay": str(sum(slip.gross_pay for slip in slips)),
                   "period.start": min(slip.period.start for slip in slips).isoformat(),
                   "period.end": max(slip.period.end for slip in slips).isoformat()}
        _photo_set(new, pay, photo.model_copy(update={"slips": slips}), conflicts, rejected)
        idle = payslips_without_shifts(new)
        if idle or len(slips) > 1:
            counted = "is not counted, because" if idle else "is counted, but"
            asks += [f"Ask for the shifts from {period.start} to {period.end}. The pay of those days {counted} none of "
                     f"their shifts is stored." for period in without_shifts]
    named = {"worker.name": (draft.worker_name or "").strip()[:100],
             "employer.name": "" if _names_another(case, name) else name}
    for path, value in named.items():
        if value:
            _photo_set(new, {path: value}, photo, conflicts, rejected)
    if unsettled and _in_doubt(ctx.start, new, name, wage and wage[1], printed=True, another=_another_job(case)):
        ctx.refused = draft
        return _leave_out(name, unsettled, ctx)
    ctx.refused = None
    if unsettled is None:
        _answered(new)
    restart, said = t(ctx.lang, "agent.new"), get_path(case.draft, "employer.name") or ""
    if unsettled and not name and _has(case, "shifts", "payslips.gross_pay") and _adds_work(case, new):
        asks.append(f"Ask whether this photo and the data stored earlier are both from "
                    f"{get_path(new.draft, 'employer.name') or 'one employer'}. One of them names no employer, and "
                    f"they are now added together. If they are two jobs, tell the worker to press "
                    f"「{restart}」 and send one employer per conversation.")
    told = _has(case, "employer.name", "employment.agreed_wage", "payslips.gross_pay") and not _has(case, "shifts")
    if unsettled and name and told and _bare(name) != _bare(said) and not _known_same(case, name, printed=True):
        asks.append(f"Ask whether this photo is from the job the worker told you about earlier{said and f', {said}'}. "
                    f"The photo names {name}, and its data is now stored. If it is another job, tell the worker to "
                    f"press 「{restart}」 and send one employer per conversation." + _unwritable(new, ctx.lang, name, said))
    before, after = (get_path(c.draft, "employment.agreed_wage") for c in (case, new))
    if before not in (None, after):
        asks.append(f"Ask which wage is right. This photo says {after:g}, which replaced the wage stored earlier, and "
                    f"one wage is used for every shift.")
    result = {
        "document_type": draft.document_type,
        "shifts_in_document": len(draft.shifts),
        "hourly_wage": draft.hourly_wage, "monthly_wage": draft.monthly_wage, "gross_pay": draft.gross_pay,
        "unreadable": [u[:200] for u in draft.unreadable[:MAX_UNREADABLE]],
        "years_guessed_from_today": draft.year_adjusted,
        "conflicts": conflicts,
        "rejected": rejected,
        "reminder": "the worker's message may state facts the document does not show; store them with set_facts "
                    "before you reply",
    } | ({"ask_worker": asks} if asks else {})
    stored, result = _outcome(case, new, result, ctx.lang)
    ctx.start, ctx.employer = stored, name
    return stored, result


def next_questions(case: Case, args: dict, ctx: Ctx) -> tuple[Case, dict]:
    problems = gaps(case)
    result: dict[str, Any] = {"phase": questions.phase(case).value, "gaps": problems}
    if not problems:
        described = questions.describe(case, ctx.lang)
        result |= described | {"questions": _unanswered(described)}
        result["question_count"] = len(result["questions"])
    result["optional_missing"] = [p for p in ("payslips.gross_pay", "city") if get_path(case.draft, p) is None]
    result |= _not_counted(case)
    ctx.ground(json.dumps(result, ensure_ascii=False), case)
    return case, result


def _item(i: dict) -> dict:
    keep = {k: i[k] for k in ("rule_id", "title", "verdict", "explanation", "amount", "why_human")}
    dates = {"dates": i["dates"][:VIEW_DATES]} | ({"more_dates": len(i["dates"]) - VIEW_DATES}
                                                  if len(i["dates"]) > VIEW_DATES else {})
    return keep | dates | {"citations": [c["label"] for c in i["citations"]],
                           "calculation": [f"{c['text']} = {c['amount']}" for c in i["calcs"]]}


def _listed(items: list[dict]) -> tuple[list[dict], dict[str, int]]:
    """The first few findings of each rule, and how many more each rule has. The engine reports one finding
    per day, and the view goes into the model's prompt at every step."""
    shown: list[dict] = []
    more: Counter[str] = Counter()
    for item in items:
        if sum(s["rule_id"] == item["rule_id"] for s in shown) < VIEW_ITEMS:
            shown.append(_item(item))
        else:
            more[item["rule_id"]] += 1
    return shown, dict(more)


def compact_view(view: dict) -> dict:
    """What the model sees of a report: the findings, the claim and the citations, not the whole page."""
    claim = view["claim"]
    groups = {group: _listed(view[group]) for group in ("violations", "needs_human", "notes")}
    not_listed = {group: more for group, (_, more) in groups.items() if more}
    return {
        "summary": view["summary"],
        "violation_count": len(view["violations"]),
        **{group: shown for group, (shown, _) in groups.items()},
        **({"not_listed": not_listed} if not_listed else {}),
        "claim": ({k: claim[k] for k in ("complete", "required", "paid_label", "paid", "shortfall", "settled",
                                         "possible_extra", "rate_note")}
                  if claim["complete"] else {"complete": False, "message": claim["message"]}),
        "not_checked": view["not_checked"],
        "disclaimer": view["disclaimer"],
    }


def report_for(case: Case, lang: str) -> dict | None:
    """The report the model may cite: the engine's findings on the current facts, once run_check has shown
    them. Computed from the facts each time it is needed."""
    if not case.reported or questions.phase(case) is not Phase.REPORT:
        return None
    return compact_view(report.render(assess(parse_record(materialize(case))), lang)) | _not_counted(case)


def run_check(case: Case, args: dict, ctx: Ctx) -> tuple[Case, dict]:
    reported = case.model_copy(update={"reported": True})
    return reported, report_for(reported, ctx.lang)


@cache
def _law_text() -> dict[str, str]:
    """Quoted article text from sources.md, keyed by the heading, e.g. 勞動基準法第24條."""
    sections: dict[str, list[str]] = {}
    current = None
    for line in SOURCES.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            current = sections.setdefault(line[3:].strip(), [])
        elif current is not None and line.startswith(">"):
            current.append(line[1:].strip())
    return {heading: "\n".join(lines) for heading, lines in sections.items()}


def explain_rule(case: Case, args: dict, ctx: Ctx) -> tuple[Case, dict]:
    rules = {rule.id: rule for rule in RULES}
    rule = rules.get(args.get("rule_id")) if isinstance(args.get("rule_id"), str) else None
    if rule is None:
        return _error(case, f"rule_id must be one of: {', '.join(rules)}")
    articles = [{"label": c.label, "url": c.url, "text": _law_text().get(f"{c.law}第{c.flno}條", "")}
                for c in rule.citations]
    result = {"rule_id": rule.id, "title": t(ctx.lang, f"rule.{rule.id}.title"), "articles": articles}
    text = json.dumps(result, ensure_ascii=False)
    ctx.ground(text)
    ctx.ground(guard.in_digits(text))
    return case, result


def draft_mediation(case: Case, args: dict, ctx: Ctx) -> tuple[Case, dict]:
    view = report_for(case, ctx.lang)
    if view is None:
        return _error(case, "run_check first: there is no report yet")
    if not view["violation_count"]:
        return _error(case, "the report found no item to put in an application, so there is nothing to draft")
    text = paperwork.mediation_draft(assess(parse_record(materialize(case))))
    ctx.ground(text, case)
    return case, {"mediation_draft": text, "note": "the page shows this draft under the report; do not paste it again"}


def find_help(case: Case, args: dict, ctx: Ctx) -> tuple[Case, dict]:
    city = args.get("city", "")
    if not isinstance(city, str) or len(city) > 20:
        return _error(case, "city must be a short place name such as 高雄市")
    result = {"referrals": referrals.for_city(ctx.lang, city.strip())}
    ctx.ground(json.dumps(result, ensure_ascii=False))
    return case, result


def _object(properties: dict, required: tuple[str, ...] = ()) -> dict:
    return {"type": "OBJECT", "properties": properties, "required": list(required)}


_PATHS = [*FIELDS, "shifts", "shifts.remove"]
_VALUE_GUIDE = " ".join(
    f"{q.path} ({questions.question_text('zh-TW', q)}) " + ", ".join(
        f"{o} = {questions.option_label('zh-TW', q, o)}" for o in (*q.options, "unknown")) + "."
    for q in questions.QUESTIONS)
_SAME_EMPLOYER = {"same_employer_quote": {
    "type": "STRING",
    "description": "only when an earlier reply asked whether this is the same employer and the worker has since said "
                   "that it is: those words, copied exactly. Never the words that first mention another job"}}
TOOLS: dict[str, Tool] = {tool.name: tool for tool in (
    Tool("read_document",
         "Read the schedule, clock record or payslip photo attached to this message and add what it shows to "
         "the facts. It only transcribes. Call it once when a file is attached. One conversation checks one "
         "employer, so a document that may be another job's is not stored until the worker has answered.",
         _object(_SAME_EMPLOYER), read_document, needs_attachment=True),
    Tool("set_facts",
         "Store facts the worker stated in this message. One conversation checks one employer: never store another "
         "job's wage or shifts. When the message names the shop, send employer.name in the same call. It is the name "
         "of the shop or company, not a kind of shop such as 超商. "
         "quote must be copied exactly from the worker's words "
         "in this message, and for a number it must contain that number. Once the worker has said that data left out "
         "earlier is from the same employer, quote that earlier message to store it. Enum "
         "fields accept only their listed values. A shift is {date: YYYY-MM-DD, start: HH:MM, end: HH:MM, "
         "break_minutes}; an end earlier than the start means the shift ends the next day. For path "
         "'shifts' value is a list of shifts to add; for 'shifts.remove' it is a list of dates. To change a shift's time, send both: "
         "'shifts.remove' with its date and 'shifts' with the new shift. Use the value "
         "'unknown' when the worker says they do not know. Pick the option whose wording matches what the "
         "worker said, not the one that sounds closest to a legal term. "
         "Other values: employment.pay_basis hourly|monthly; employment.agreed_wage a number in NTD; "
         "employment.domestic_worker true|false; payslips.gross_pay the pay before deductions, all months together. "
         + _VALUE_GUIDE,
         _object({"facts": {"type": "ARRAY", "items": _object({
             "path": {"type": "STRING", "enum": _PATHS},
             "value": {"description": "a string, number, boolean or list, as the path requires"},
             "quote": {"type": "STRING", "description": "the worker's own words, copied exactly"},
         }, ("path", "value", "quote"))},
        "another_job": {"type": "BOOLEAN", "description": "true when the worker says these facts are from another job, "
                        "such as 另一份工作. Not for a raise, a corrected wage or another shift of the same job"},
        **_SAME_EMPLOYER}, ("facts",)), set_facts),
    Tool("next_questions",
         "List what is still missing and the questions whose answer would change the result. The page "
         "shows the first one with its options as buttons.", _object({}), next_questions),
    Tool("run_check",
         "Run the rule engine on the confirmed facts and return the findings, the amounts and the citations.",
         _object({}), run_check),
    Tool("explain_rule", "Return the article text behind one rule of the report.",
         _object({"rule_id": {"type": "STRING", "enum": [r.id for r in RULES]}}, ("rule_id",)), explain_rule),
    Tool("draft_mediation",
         "Fill in the 勞資爭議調解申請書 from the report. Only after run_check found at least one item.",
         _object({}), draft_mediation),
    Tool("find_help", "Return the hotlines and offices the worker can contact.",
         _object({"city": {"type": "STRING", "description": "the worker's city, if known"}}), find_help),
)}

ALLOWED: dict[Phase, tuple[str, ...]] = {
    Phase.GATHER: ("read_document", "set_facts", "next_questions"),
    Phase.CLARIFY: ("read_document", "set_facts", "next_questions"),
    Phase.CONFIRM: ("read_document", "set_facts", "next_questions"),
    Phase.REPORT: ("read_document", "set_facts", "run_check", "explain_rule", "draft_mediation", "find_help"),
}


def available(case: Case, ctx: Ctx) -> list[Tool]:
    return [TOOLS[name] for name in ALLOWED[questions.phase(case)]
            if ctx.attachment is not None or not TOOLS[name].needs_attachment]


def call(case: Case, name: str, args: Any, ctx: Ctx) -> tuple[Case, dict]:
    tool = TOOLS.get(name)
    if tool is None:
        return _error(case, f"unknown tool {name!r}")
    phase = questions.phase(case)
    if name not in ALLOWED[phase]:
        return _error(case, f"{name} is not available in the {phase.value} phase; available now: "
                            f"{', '.join(ALLOWED[phase])}")
    if not isinstance(args, dict):
        return _error(case, "arguments must be an object")
    if ctx.start is None:
        ctx.start, ctx.paid_before = case, get_path(case.draft, "payslips.gross_pay") is not None
    try:
        return tool.handler(case, args, ctx)
    except Exception as error:  # what the model or a photo sends must never end the turn with a 500
        return _error(case, f"{name} could not use this input ({type(error).__name__}); nothing was changed")
