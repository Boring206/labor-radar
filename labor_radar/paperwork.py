"""A filled-in draft of the 勞資爭議調解申請書. Always Traditional Chinese: it is filed with a Taiwan 勞工局.

Fields follow 高雄市政府勞工局「勞資爭議調解申請書」115.10.29 新版 and 勞資爭議處理法 §10.
"""

from dataclasses import replace

from labor_radar import fmt, referrals
from labor_radar.engine import Assessment
from labor_radar.i18n import fill, t
from labor_radar.model import PayBasis
from labor_radar.rules.core import Gate, Verdict
from labor_radar.rules.registry import RULES

LANG = "zh-TW"
FORM_PAGE = "https://labor.kcg.gov.tw/cp.aspx?n=29690B60441433D1&s=1301B51BB7C67579"
"""The download page, not the PDF: each new edition of the form gets a new address and the old one stops working."""
MOL_TEMPLATE = "https://www.mol.gov.tw/media/d3tm2mx4/勞資爭議調解申請書.odt"
BLANK = "＿＿＿＿"

STORY = {
    ("minimum_wage", "hourly"): "雙方約定時薪 {agreed} 元，低於 {since} 起每小時{name} {minimum} 元。",
    ("minimum_wage", "monthly"): "{month} 約定月薪 {agreed} 元，低於每月{name} {minimum} 元。",
    ("minimum_wage", "part_time_hours_unknown"): "{month} 約定月薪 {agreed} 元，低於每月{name} {minimum} 元。雙方約定的每月正常工作時數待確認：如果是全職，每月少給 {gap} 元；如果是部分工時，{name}按工作時間比例計算，依班表估算為 {floor} 元。",
    ("minimum_wage", "full_time_roster"): "{month} 約定月薪 {agreed} 元，低於每月{name} {minimum} 元。約定每月正常工作時數填 {hours} 小時，但班表至少有一週正常工時達 40 小時；如果是全職，每月少給 {gap} 元。",
    ("minimum_wage", "part_time"): "{month} 約定月薪 {agreed} 元，約定每月正常工作時數 {hours} 小時。按全職每月 {full} 小時的比例計算，每月{name}是 {floor} 元，約定月薪低於這個金額。",
    ("minimum_wage", "partial_month"): "紀錄期間不是剛好幾個完整的月份，所以沒有比較約定月薪和每月最低工資。",
    ("minimum_wage", "out_of_range"): "紀錄有部分日期不在 {first} 至 {last} 之間，這些日子的最低工資沒有一起檢查。",
    ("overtime_pay", "hourly"): "{date} 工作 {hours} 小時，其中 {overtime} 小時為延長工作時間，請求依第 24 條第 1 項給付延長工時工資。",
    ("overtime_pay", "monthly"): "{date} 工作 {hours} 小時，其中 {overtime} 小時為延長工作時間，請求依第 24 條第 1 項給付延長工時工資。",
    ("daily_hours_cap", "over_12"): "{date} 工作 {hours} 小時，超過一日 12 小時之上限。",
    ("monthly_overtime_cap", "over_54"): "{month} 延長工作時間（含休息日出勤）共 {overtime} 小時，超過每月 54 小時之上限。",
    ("monthly_overtime_cap", "over_46"): "{month} 延長工作時間（含休息日出勤）共 {overtime} 小時，超過每月 46 小時之上限。",
    ("monthly_overtime_cap", "over_46_with_consent"): "{month} 延長工作時間（含休息日出勤）共 {overtime} 小時，超過 46 小時，沒有超過 54 小時。",
    ("monthly_overtime_cap", "over_46_consent_unknown"): "{month} 延長工作時間（含休息日出勤）共 {overtime} 小時，超過 46 小時，沒有超過 54 小時。",
    ("quarterly_overtime_cap", "over_138"): "{first} 至 {last} 三個月的延長工作時間（含休息日出勤）合計 {overtime} 小時，超過 138 小時。三個月是用日曆月份估算的。",
    ("quarterly_overtime_cap", "over_138_consent_unknown"): "{first} 至 {last} 三個月的延長工作時間（含休息日出勤）合計 {overtime} 小時，超過 138 小時。三個月是用日曆月份估算的。",
    ("shift_rest", "under_11"): "{end} 下班後，{start} 即排定上班，更換班次之間僅休息 {rest} 小時，未達連續 11 小時。",
    ("shift_rest", "under_8"): "{end} 下班後，{start} 即排定上班，更換班次之間僅休息 {rest} 小時，未達連續 8 小時。",
    ("rest_break", "no_break"): "{dates} 各日連續工作逾 4 小時（最長 {longest} 小時），班次紀錄未記載休息時間。",
    ("rest_break", "short_break"): "{dates} 各日有記載休息時間，但合計長度少於每工作 4 小時休息 30 分鐘。",
    ("regular_leave", "over_6"): "{first} 至 {last} 連續出勤 {days} 日，超過 6 日。",
    ("regular_leave", "worked_pay"): "{date} 所在之週 7 日都有出勤，沒有例假。以該日（出勤 {hours} 小時）作為例假出勤計算。",
    ("rest_day_pay", "inferred"): "{date} 所在之週休息不足 2 日，{date} 出勤 {hours} 小時應屬休息日工作，請求依第 24 條第 2 項給付休息日工資。",
    ("rest_day_pay", "inferred_assumed"): "以{weekday}為 7 日週期起日計算，{date} 所在之週休息不足 2 日，{date} 出勤 {hours} 小時應屬休息日工作，請求依第 24 條第 2 項給付休息日工資。",
    ("holiday_pay", "worked"): "{date}（{holiday}）出勤 {hours} 小時，請求依第 39 條加倍發給工資。",
    ("holiday_pay", "worked_short_week"): "{date}（{holiday}）出勤 {hours} 小時，該週休息不足 2 日。當日如為原定上班日，應依第 39 條加倍發給工資；如為休息日或例假，應另予補假（施行細則第 23-1 條）。",
    ("holiday_pay", "voting_day"): "{date}（{holiday}）出勤 {hours} 小時。這一天是有投票權的勞工才放假的日子。",
    ("holiday_pay", "crosses_midnight"): "有一個班次跨過午夜，碰到 {date}（{holiday}）這個國定假日。",
    ("holiday_pay", "voting_day_crosses_midnight"): "有一個班次跨過午夜，碰到 {date}（{holiday}）。這一天是有投票權的勞工才放假的日子。",
    ("holiday_pay", "off_day"): "{dates}（{holidays}）是國定假日，當天沒有上班。",
    ("holiday_pay", "off_day_monthly"): "{dates}（{holidays}）是國定假日，當天沒有上班。",
    ("holiday_pay", "off_voting_day"): "{date}（{holiday}）當天沒有上班。這一天是有投票權的勞工才放假的日子。",
    ("holiday_pay", "out_of_range"): "紀錄有部分日期不在 {start} 至 {end} 之間，這些日子有沒有國定假日，沒有一起檢查。",
}
for _kind in (("regular_leave", "worked_pay"), ("holiday_pay", "worked_short_week")):
    STORY[_kind[0], f"{_kind[1]}_assumed"] = "以{weekday}為 7 日週期起日計算，" + STORY[_kind]
STORY |= {(rule.id, "outside_effective"): "紀錄有部分日期早於 {since}，也就是現行規定開始適用的日子；這些日子沒有一起檢查。" for rule in RULES}


def _story(rule_id: str, finding) -> str:
    return fill(LANG, STORY[rule_id, finding.variant], finding.params)


def _workplace(typed: str) -> str:
    """The mediator reads Chinese. What the worker typed stays beside it, so the worker can check it."""
    city = referrals.city_name(typed)
    if not city or city[0] in typed.replace("台", "臺"):
        return _or_blank(typed)
    return f"{city}（{typed.strip()}）"


def _or_blank(text: str) -> str:
    return text or BLANK


DISPUTE = {
    Gate.RELATIONSHIP: "雙方是否為勞動基準法上的僱傭關係（申請人是否受對造人指揮監督）",
    Gate.RESPONSIBILITY_SYSTEM: "申請人是否為依勞動基準法第 84 條之 1 書面約定、並經核備的工作者",
    Gate.SPECIAL_HOURS: "雙方是否經工會或勞資會議同意，採用變形工時或調整例假",
    Gate.SHIFT_SYSTEM: "對造人是否實行輪班制，也就是定有數個班別、由勞工分組輪替"
                       "（勞動部《勞動基準法第34條修法說帖》）",
    Gate.BREAK_EXCEPTION: "工作是否屬輪班制或有連續性、緊急性，而可以在工作時間內另行調配休息"
                          "（勞動基準法第 35 條但書）",
}
FULL_OR_PART_TIME = "申請人是全職還是部分工時，以及約定的每月正常工作時數"
CAP_RAISED = ("對造人是否經工會同意（沒有工會的，經勞資會議同意），把每月延長工作時間的上限放寬到 54 小時"
              "（勞動基準法第 32 條第 2 項但書）")
QUARTER = "雙方約定的三個月起訖日期（勞動基準法施行細則第 22 條），照這個起訖日期計算是否仍超過 138 小時"
MAKE_UP_DAY = "當天是不是例假或休息日；如果是，有沒有另外補假（勞動基準法施行細則第 23-1 條）"
ASKS = {
    ("minimum_wage", "part_time"): ["對造人全職勞工的每月正常工作時數。全職時數少於 {full} 小時的，按比例計算的最低工資會更高"],
    ("minimum_wage", "part_time_hours_unknown"): [FULL_OR_PART_TIME],
    ("minimum_wage", "full_time_roster"): [FULL_OR_PART_TIME],
    ("minimum_wage", "partial_month"): ["約定月薪有沒有低於每月最低工資（要用完整的月份比較）"],
    ("minimum_wage", "out_of_range"): ["這些日子適用的最低工資（或基本工資）是多少，約定工資有沒有低於它"],
    ("monthly_overtime_cap", "over_46_with_consent"): [CAP_RAISED],
    ("monthly_overtime_cap", "over_46_consent_unknown"): [CAP_RAISED],
    ("quarterly_overtime_cap", "over_138"): [QUARTER],
    ("quarterly_overtime_cap", "over_138_consent_unknown"): [CAP_RAISED, QUARTER],
    ("rest_break", "short_break"): ["各日實際休息了幾次、每次多長，是否每繼續工作 4 小時至少休息 30 分鐘（勞動基準法第 35 條）"],
    ("regular_leave", "worked_pay"): ["該週的例假是哪一天，是否因天災、事變或突發事件停止例假（勞動基準法第 40 條），"
                                      "以及例假出勤的工資應否加倍發給"],
    ("holiday_pay", "worked_short_week"): ["當日是原定上班日，還是該週的休息日或例假"],
    ("holiday_pay", "voting_day"): ["申請人有沒有投票權，當日原本是不是工作日"],
    ("holiday_pay", "crosses_midnight"): ["跨過午夜的班次，哪些時數算國定假日出勤、工資應否加倍發給"],
    ("holiday_pay", "voting_day_crosses_midnight"): ["申請人有沒有投票權，以及跨過午夜的班次有哪些時數算在這一天"],
    ("holiday_pay", "off_day"): ["當天原本有沒有排班；原本要上班、因放假沒有上班的，工資有沒有照給（勞動基準法第 39 條）", MAKE_UP_DAY],
    ("holiday_pay", "off_day_monthly"): [MAKE_UP_DAY],
    ("holiday_pay", "off_voting_day"): ["申請人有沒有投票權，當天原本有沒有排班"],
    ("holiday_pay", "out_of_range"): ["這些日子有沒有國定假日，當天的出勤和工資怎麼算"],
    **{(rule.id, "outside_effective"): ["這些日子適用當時的哪些規定，有沒有違反"] for rule in RULES},
}
"""What stays open when the finding itself needs a person. A finding held back by a gate asks the gate's question."""


def _dispute_story(rule_id: str, finding) -> str:
    """The facts behind a needs_human finding, told like the violations in 四."""
    variant = finding.variant.removesuffix("_if_rotating")
    story = _story(rule_id, replace(finding, variant=variant))
    return story.replace("更換班次之間", "兩班之間") if variant != finding.variant else story


def disputes(assessment: Assessment) -> list[str]:
    """附件 爭點整理: why the requested amount is a floor, and which facts are still open.

    Empty when there is nothing to settle beyond the amount itself."""
    record = assessment.record
    claim = assessment.claim
    open_items = assessment.findings(Verdict.NEEDS_HUMAN)
    week_unknown = record.employment.week_starts_on is None
    if not (open_items or week_unknown or claim.paid_assumed):
        return []
    lines = ["附件　爭點整理（供調解人參考，不是申請書的正式欄位）", "一、請求金額怎麼算"]
    basis = []
    if claim.shortfall:
        parts = list(dict.fromkeys(t(LANG, f"rule.{f.rule_id}.title") for f in claim.components))
        if claim.paid is not None and claim.base is not None and claim.paid < claim.base.amount:
            parts.insert(0, "約定工資未付足的部分")
        held = "尚待確認的事項沒有算進去。" if open_items else ""
        basis.append(f"請求金額 {int(fmt.round_ntd(claim.shortfall)):,} 元只計入依班表和法條可以直接算出的項目："
                     f"{'、'.join(parts)}。{held}")
    if week_unknown:
        basis.append("申請人不清楚 7 日週期從星期幾起算，已就 7 種起算日分別計算，採金額最低的一種。")
    if claim.paid_assumed:
        basis.append("沒有薪資單，已領金額以約定工資推算。")
    lines += [f"  {i}. {text}" for i, text in enumerate(basis or ["尚無可以直接算出的金額。"], 1)]
    lines.append("二、尚待確認、會影響判斷的事實")
    if not open_items:
        lines.append("  無。")
    for i, (rule, finding) in enumerate(open_items, 1):
        asks = [DISPUTE[g] for g in finding.uncertain_gates] or [
            fill(LANG, ask, finding.params) for ask in ASKS[rule.id, finding.variant.removesuffix("_assumed")]]
        lines.append(f"  {i}. {t(LANG, f'rule.{rule.id}.title')}（{'、'.join(c.label for c in rule.citations)}）")
        lines.append(f"     事實：{_dispute_story(rule.id, finding)}")
        lines += [f"     待確認：{ask}" for ask in dict.fromkeys(asks)]
        amount, left = fmt.money(finding.amount), claim.possible_shortfall
        if finding.calcs and left == claim.possible_extra:
            effect = f"另可請求 {amount} 元。"
        elif finding.calcs and left:
            effect = (f"這一項是 {amount} 元。已領金額比上面算出的應領金額多，先抵掉多出的部分，"
                      f"所有項目都成立時最多另可請求 {fmt.money(left)} 元。")
        elif finding.calcs:
            effect = f"這一項是 {amount} 元，已領金額多出的部分足夠支付，不影響請求金額。"
        elif rule.pays:
            effect = "可能影響請求金額，影響多少要另外計算，目前沒有算進請求金額。"
        else:
            effect = "不影響請求金額，請雇主今後依法排班。"
        lines.append(f"     如經認定成立：{effect}")
    return lines


def _rate_basis(assessment: Assessment) -> str:
    """How the hourly amount of a monthly wage was found: the calculation lines only show the result."""
    ledger = assessment.ledger
    part_time = ledger.part_time_hours()
    if part_time is not None:
        return f"平日每小時工資額：月薪 ÷ 約定每月正常工作時數 {fmt.hours(part_time)} 小時。"
    typed = assessment.record.employment.agreed_monthly_hours
    reason = (f"約定每月正常工作時數填 {fmt.hours(typed)} 小時，但班表至少有一週正常工時達 40 小時，所以按全職計算。"
              if ledger.full_time_by_roster else "")
    return f"平日每小時工資額：月薪 ÷ 30 ÷ 8，月薪低於每月最低工資時用每月最低工資。{reason}"


def mediation_draft(assessment: Assessment) -> str | None:
    record = assessment.record
    e = record.employment
    if e.domestic_worker:
        return None
    wage_label = "時薪" if e.pay_basis is PayBasis.HOURLY else "月薪"
    violations = assessment.findings(Verdict.VIOLATION)
    claim = assessment.claim
    events = [f"{_story(rule.id, f)}（{'、'.join(c.label for c in rule.citations)}）" for rule, f in violations]
    if claim.agreed_unpaid:
        events.insert(0, f"約定工資應付 {fmt.money(claim.base.amount)} 元，雇主實付 {fmt.money(claim.paid)} 元，"
                         "約定的工資沒有全額給付" + ("（勞動基準法第 22 條第 2 項）。" if assessment.covered else "。"))
    story = [f"{i}. {event}" for i, event in enumerate(events or [BLANK], 1)]
    amount_lines: list[str] = []
    if claim.required is not None and claim.shortfall:
        amount_lines = [f"      {t(LANG, claim.base.template, **claim.base.params)} = {fmt.money(claim.base.amount)} 元"]
        calcs = [c for f in claim.components for c in f.calcs]
        amount_lines += [f"      {t(LANG, c.template, **c.params)} = {fmt.money(c.amount)} 元" for c in calcs]
        if e.pay_basis is PayBasis.MONTHLY and any("rate" in c.params for c in calcs):
            amount_lines.append(f"      {_rate_basis(assessment)}")
        amount_lines += [
            f"      依法至少應領 {fmt.money(claim.required)} 元 − 已領 {fmt.money(claim.paid)} 元"
            f" = {int(fmt.round_ntd(claim.shortfall)):,} 元",
        ]
    requested = f"{int(fmt.round_ntd(claim.shortfall)):,}" if claim.shortfall else BLANK
    ask_wages = claim.shortfall or claim.shortfall is None and any(f.calcs for _, f in violations)
    other = [rule.id for rule, f in violations if not f.calcs]
    lines = [
        t(LANG, "mediation.title"),
        f"參照表單：高雄市政府勞工局「勞資爭議調解申請書」（115.10.29 新版）{FORM_PAGE}",
        f"（勞動部範本 {MOL_TEMPLATE}）",
        "依據：勞資爭議處理法第 9 條、第 10 條、第 11 條",
        "",
        "一、當事人",
        f"  申請人：{record.worker.name}　性別：{BLANK}　年齡：{BLANK}　職業：{BLANK}",
        f"          住居所：{_or_blank(record.worker.address)}　電話：{_or_blank(record.worker.phone)}",
        f"          身分證統一號碼：{BLANK}",
        f"          身分別：□一般 □未成年 □新住民 □原住民 □外籍移工：{BLANK}（國籍） □身心障礙者",
        "  代理人：（沒有就不填）",
        f"  對造人：{record.employer.name}　地址：{_or_blank(record.employer.address)}",
        f"  代表人或負責人：{_or_blank(record.employer.representative)}",
        "",
        "二、選定調解方式（擇一，並由申請人簽名確認）",
        "  □ 1. 調解人（由勞工局委託的民間團體指派）",
        "  □ 2. 調解人（由勞工局指派）",
        "  □ 3. 調解委員會",
        "",
        "三、爭議概況",
        f"  爭議發生時間：{fmt.day(record.period.start)} 至 {fmt.day(record.period.end)}",
        "  爭議總人數：1 人",
        f"  勞務提供地：{_workplace(record.city)}",
        f"  勞動契約存續期間：{BLANK} 至 {BLANK}　□在職中",
        f"  雙方約定工資：{wage_label} {fmt.money(e.agreed_wage)} 元",
        "",
        "四、勞資爭議發生經過",
        *[f"  {line}" for line in story],
        "  ※本爭議案件是否係因美國對等關稅所致：□是 □否",
        "",
        "五、請求調解事項（可複選）",
        f"  {'■' if ask_wages else '□'} 工資（例：加班費）　請求金額：{requested} 元",
        "    計算方式：",
        *(amount_lines or [f"      {BLANK}"]),
        "    證據：□勞動契約　□薪資明細　□勞保資料　□出勤紀錄（LINE 或電子郵件紀錄等相關資料）"
        f"　□其他：班表 {BLANK}",
    ]
    if other:
        titles = "、".join(t(LANG, f"rule.{rule_id}.title") for rule_id in dict.fromkeys(other))
        lines.append(f"  ■ 其他請求事項：請雇主改善以下情形，今後依法排班：{titles}")
    lines += [
        "",
        "六、同意將地址、身分證統一號碼及電話提供給對造人：□同意　□不同意",
        "",
        f"申請人簽章：{BLANK}　撰寫人簽章：{BLANK}　日期：{BLANK}",
        "",
    ]
    appendix = disputes(assessment)
    if appendix:
        lines += [*appendix, ""]
    lines.append(t(LANG, "mediation.note"))
    return "\n".join(lines)
