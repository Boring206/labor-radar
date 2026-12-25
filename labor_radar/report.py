"""Turn an Assessment into what the worker reads: localized, with citations and arithmetic."""

from labor_radar import fmt, paperwork, referrals
from labor_radar.engine import Assessment
from labor_radar.i18n import is_draft, resolve, t
from labor_radar.model import Employment, PayBasis
from labor_radar.rules import law, minimum_wage
from labor_radar.rules.core import (
    Applicability,
    Calc,
    Finding,
    Gate,
    Rule,
    Verdict,
    reason_key,
)

GENERAL_EVIDENCE = ("contract", "messages", "keep_copy")


def _calc(lang: str, calc: Calc) -> dict:
    return {"text": t(lang, calc.template, **calc.params), "amount": fmt.money(calc.amount)}


def _citation(c: law.Citation) -> dict:
    text, as_of = law.article_text(c)
    return {"label": c.label, "url": c.url, "text": text, "as_of": as_of}


def _sources(lang: str, assessment: Assessment, rule: Rule) -> list[dict]:
    if rule.id != "minimum_wage":
        return []
    hourly = assessment.record.employment.pay_basis is PayBasis.HOURLY
    key = "label.minimum_wage_hourly_source" if hourly else "label.minimum_wage_monthly_source"
    record = assessment.record
    days = sorted({*record.period.days(), *(s.end.date() for s in record.shifts)})
    rows = dict.fromkeys(row for day in days if (row := minimum_wage.in_force_on(day)) is not None)
    return [
        {
            "label": t(lang, key, since=fmt.day(r.effective_from), name=r.name,
                       amount=fmt.money(r.hourly if hourly else r.monthly)),
            "url": r.source,
        }
        for r in rows
    ]


def _item(lang: str, employment: Employment, assessment: Assessment, rule: Rule, finding: Finding) -> dict:
    return {
        "rule_id": rule.id,
        "title": t(lang, f"rule.{rule.id}.title"),
        "verdict": finding.verdict.value,
        "explanation": t(lang, f"rule.{rule.id}.{finding.variant}", **finding.params),
        "citations": [_citation(c) for c in rule.citations],
        "sources": _sources(lang, assessment, rule),
        "dates": [fmt.day(d) for d in finding.dates],
        "calcs": [_calc(lang, c) for c in finding.calcs],
        "amount": fmt.money(finding.amount) if finding.calcs else None,
        "why_human": [t(lang, reason_key(g, employment)) for g in finding.uncertain_gates],
    }


COMP_LEAVE_RULES = ("overtime_pay", "rest_day_pay")
"""The two a worker may choose to take as time off instead of pay (勞基法 §32-1)."""


NOT_CHECKED = ("out_of_range", "outside_effective")
"""Findings about dates that a rule, or the data behind it, does not reach."""


def _claim(lang: str, assessment: Assessment) -> dict:
    claim = assessment.claim
    if claim.required is None:
        key = "claim.domestic_worker" if assessment.record.employment.domestic_worker else "claim.incomplete"
        return {"complete": False, "message": t(lang, key)}
    slips = assessment.record.payslips
    paid_label = (
        "claim.paid_assumed" if claim.paid_assumed
        else "claim.paid_self" if all(s.self_reported for s in slips)
        else "claim.paid_payslip"
    )
    lines = [_calc(lang, claim.base)] + [_calc(lang, c) for f in claim.components for c in f.calcs]
    shortfall = claim.shortfall
    if claim.possible_shortfall:
        settled = t(lang, "claim.settled_possible", amount=fmt.money(claim.possible_shortfall))
    elif any(f.variant in NOT_CHECKED for r in assessment.results for f in r.findings):
        settled = t(lang, "claim.settled_not_checked")
    else:
        settled = t(lang, "claim.settled_assumed" if claim.paid_assumed else "claim.settled")
    varies = next((f for r in assessment.results for f in r.findings if f.variant == "week_start_varies_owed"), None)
    if varies:
        settled += t(lang, "claim.week_start_varies", amount=varies.params["most"])
    no_break = next((f for r in assessment.results for f in r.findings if f.variant == "no_break"), None)
    overtime = any(f.rule_id in COMP_LEAVE_RULES for f in (*claim.components, *claim.possible))
    return {
        "complete": True,
        "lines": lines,
        "required": fmt.money(claim.required),
        "paid_label": t(lang, paid_label),
        "paid": fmt.money(claim.paid),
        "shortfall": str(fmt.round_ntd(shortfall)),
        "break_note": t(lang, "claim.break_note", count=no_break.params["shifts"]) if shortfall and no_break else None,
        "settled": shortfall == 0,
        "settled_message": settled if shortfall == 0 else None,
        "agreed_unpaid": t(lang, "claim.agreed_unpaid" if assessment.covered else "claim.agreed_unpaid_contract",
                           agreed=fmt.money(claim.base.amount), paid=fmt.money(claim.paid))
        if claim.agreed_unpaid else None,
        "possible_extra": fmt.money(claim.possible_shortfall) if claim.possible_shortfall else None,
        "possible_label": t(lang, "claim.possible"),
        "rate_note": t(lang, "claim.rate_note_full_time_roster",
                       hours=fmt.hours(assessment.record.employment.agreed_monthly_hours))
        if assessment.ledger.full_time_by_roster else t(lang, "claim.rate_note"),
        "comp_leave": t(lang, "claim.comp_leave") if overtime else None,
    }


def _evidence(lang: str, assessment: Assessment) -> list[str]:
    keys: list[str] = []
    for result in assessment.results:
        if any(f.verdict is not Verdict.NOTE for f in result.findings):
            keys += [k for k in result.rule.evidence if k not in keys]
    keys += [k for k in GENERAL_EVIDENCE if k not in keys]
    return [t(lang, f"evidence.{k}") for k in keys]


def _notices(lang: str, assessment: Assessment) -> list[str]:
    seen: list[str] = []
    for result in assessment.results:
        for gate, status in result.gates.items():
            key = None
            if status is Applicability.NOT_APPLICABLE:
                key = f"gate.{gate.value}" if gate is Gate.DOMESTIC_WORKER else f"gate.{gate.value}.not_applicable"
            if key and key not in seen:
                seen.append(key)
    return [t(lang, k) for k in seen]


def render(assessment: Assessment, lang: str = "zh-TW") -> dict:
    lang = resolve(lang)
    employment = assessment.record.employment
    groups = {v: [_item(lang, employment, assessment, r, f) for r, f in assessment.findings(v)] for v in Verdict}
    claim = _claim(lang, assessment)
    record = assessment.record
    summary = [t(lang, "summary.counts", violations=len(groups[Verdict.VIOLATION]),
                 needs_human=len(groups[Verdict.NEEDS_HUMAN]))]
    if employment.domestic_worker:
        summary = [claim["message"]]
    elif claim["complete"] and not claim["settled"]:
        summary.append(t(lang, "summary.shortfall", amount=f"{int(claim['shortfall']):,}"))
        if claim["break_note"]:
            summary.append(claim["break_note"])
    return {
        "lang": lang,
        "draft_translation": is_draft(lang),
        "draft_banner": t(lang, "ui.draft_banner") if is_draft(lang) else None,
        "disclaimer": t(lang, "disclaimer.long"),
        "summary": summary,
        "worker": record.worker.name,
        "employer": record.employer.name,
        "period": {"start": fmt.day(record.period.start), "end": fmt.day(record.period.end)},
        "pay_basis": record.employment.pay_basis.value,
        "violations": groups[Verdict.VIOLATION],
        "needs_human": groups[Verdict.NEEDS_HUMAN],
        "notes": groups[Verdict.NOTE],
        "not_checked": _notices(lang, assessment),
        "claim": claim,
        "evidence": _evidence(lang, assessment),
        "mediation_draft": paperwork.mediation_draft(assessment),
        "referrals": referrals.for_city(lang, record.city),
    }


def to_markdown(view: dict) -> str:
    out = [f"# {t(view['lang'], 'section.summary')}：{view['worker']} / {view['employer']}",
           f"期間 {view['period']['start']} ~ {view['period']['end']}", ""]
    out += [f"- {line}" for line in view["summary"]] + [""]
    for key, section in (("violations", "section.violations"), ("needs_human", "section.needs_human"),
                         ("notes", "section.notes")):
        if not view[key]:
            continue
        out.append(f"## {t(view['lang'], section)}")
        for item in view[key]:
            out.append(f"### {item['title']}（{'、'.join(c['label'] for c in item['citations'])}）")
            out.append(item["explanation"])
            out += [f"- 為什麼要專人判斷：{w}" for w in item["why_human"]]
            out += [f"- {c['text']} = {c['amount']} 元" for c in item["calcs"]]
            for c in item["citations"]:
                out.append(f"- [{c['label']}]({c['url']})（{c['as_of']}）")
                out += [f"  > {line}" if line else "  >" for line in c["text"].splitlines()]
            for s in item.get("sources", []):
                out.append(f"- [{s['label']}]({s['url']})")
            out.append("")
    claim = view["claim"]
    out.append(f"## {t(view['lang'], 'section.claim')}")
    if claim["complete"]:
        out += [f"- {line['text']} = {line['amount']} 元" for line in claim["lines"]]
        out.append(f"- {t(view['lang'], 'claim.required')}：{claim['required']} 元")
        out.append(f"- {claim['paid_label']}：{claim['paid']} 元")
        out.append(f"- **{t(view['lang'], 'claim.shortfall')}：{int(claim['shortfall']):,} 元**")
        if claim["possible_extra"]:
            out.append(f"- {claim['possible_label']}：{claim['possible_extra']} 元")
        if claim["settled_message"]:
            out.append(f"- {claim['settled_message']}")
        out += [f"- {note}" for note in (claim["agreed_unpaid"], claim["rate_note"], claim["comp_leave"]) if note]
    else:
        out.append(claim["message"])
    out += ["", f"## {t(view['lang'], 'section.evidence')}"] + [f"- [ ] {e}" for e in view["evidence"]]
    if view["not_checked"]:
        out += ["", f"## {t(view['lang'], 'section.not_checked')}"] + [f"- {n}" for n in view["not_checked"]]
    if view["mediation_draft"]:
        out += ["", f"## {t(view['lang'], 'section.mediation')}", "```text", view["mediation_draft"], "```"]
    out += ["", f"## {t(view['lang'], 'section.referrals')}"]
    out += [f"- {r['name']}：{r['detail']}（{r['url']}）" for r in view["referrals"]]
    out += ["", f"> {view['disclaimer']}"]
    return "\n".join(out)

