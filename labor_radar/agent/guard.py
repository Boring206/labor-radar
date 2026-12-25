"""Checks what the model says to the worker, before the worker reads it.

Every number must already be somewhere the engine or the worker put it. Before the report, an amount of
money must come from the facts or the worker's own words, and the model must not use words that judge
legality. The check reads numbers as people write them: digits, with 萬, 千, nghìn and the like as part of
the number, Chinese numerals from a hundred up, and the dates, clock times and 1.856 of the four languages.
The wording it knows is zh-TW. A reply in another language gets the number check and nothing else.
"""

import copy
import json
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

from labor_radar.agent.case import FIELDS, Case, materialize, source_of

LEGALITY_TERMS: dict[str, tuple[str, ...]] = {
    "verdict": ("違法", "非法", "不合法", "違反", "違規", "違背", "犯法", "觸法", "不合規", "不符合規定", "不符規定"),
    "debt": ("少給", "少付", "少拿", "短少", "積欠", "欠你", "欠了你", "被欠", "欠薪", "欠款"),
    "claim": ("應補", "可以請求", "可請求", "有權請求", "有權要求", "討回", "追討", "拿回", "要回(?![答覆應去家頭])"),
    "duty": ("依法應", "沒有依法", "未依法"),
}
"""Patterns matched after `_plain` folds the text. Each group is one way a reply can state a conclusion
that only the report may state."""
_JUDGING = re.compile("|".join(pattern for group in LEGALITY_TERMS.values() for pattern in group))
_SIMPLIFIED = str.maketrans("违规触给积应补请权讨钱来没", "違規觸給積應補請權討錢來沒")

# Only list numbering at a line start is free: a model numbers its questions, and the number says nothing.
# A digit right after the dot makes it a decimal, as in "4.5 小時".
_LIST_MARKER = re.compile(r"(?m)^[ \t]*(?:[1-5][.)、](?!\d)|[(（][1-5][)）])[ \t]*")

_SCALES = {"萬": 10_000, "万": 10_000, "千": 1_000, "百": 100, "億": 100_000_000, "亿": 100_000_000,
           "k": 1_000, "nghìn": 1_000, "ngàn": 1_000, "triệu": 1_000_000, "ribu": 1_000, "juta": 1_000_000,
           "พัน": 1_000, "หมื่น": 10_000, "แสน": 100_000, "ล้าน": 1_000_000}
_NUM = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,3}(?:\.\d{3})+(?!\d)|\d+(?:\.\d+)?)"
_UNIT = r"(?:[萬万千百億亿]|(?i:k(?![a-z])|nghìn|ngàn|triệu|ribu|juta)|พัน|หมื่น|แสน|ล้าน)"
_SCALED_PART = re.compile(rf"({_NUM})\s*({_UNIT})")
_ART_UNIT = {"條": "條", "条": "條", "項": "項", "项": "項", "款": "款"}

_HAN_DIGIT = {char: value for value, char in enumerate("零一二三四五六七八九")} | {"〇": 0, "兩": 2, "两": 2}
_HAN_UNIT = {"十": 10, "百": 100, "千": 1_000}
_HAN_START, _HAN_SMALL, _HAN_ANY = ("[一二兩两三四五六七八九十]", "[零〇一二兩两三四五六七八九十]", "[零〇一二兩两三四五六七八九十百千萬万]")
_HAN_NUMERAL = re.compile(f"{_HAN_START}{_HAN_ANY}*")
_HAN_FRACTION = re.compile(f"({_HAN_START}{_HAN_ANY}*)分之({_HAN_START}{_HAN_ANY}*)")
# Small numerals are mostly ordinary words (一個, 一塊, 兩題, 十分清楚), so in a sentence only these state a
# number: a hundred or more, money, and an article. The lengths are capped: the worker's text is searched too,
# and an open-ended pattern takes minutes on a long run of 一.
_HAN_STATED = re.compile(rf"{_HAN_START}{_HAN_SMALL}{{0,3}}[百千萬万]{_HAN_ANY}{{0,12}}"
                         rf"|(?!一[塊块]){_HAN_START}{_HAN_ANY}{{0,12}}(?=\s?[元塊块圓])"
                         rf"|(?<=第){_HAN_START}{_HAN_ANY}{{0,6}}(?=\s?[條条])|(?<=[條条]之){_HAN_START}")
_SUB_ARTICLE = re.compile(r"(第\s*\d{1,4})\s*([條条])\s*之\s*(\d{1,2})")

_MONTHS = {name: month for names in (
    "januari februari maret april mei juni juli agustus september oktober november desember",
    "jan feb mar apr mei jun jul agu sep okt nov des",
    "มกราคม กุมภาพันธ์ มีนาคม เมษายน พฤษภาคม มิถุนายน กรกฎาคม สิงหาคม กันยายน ตุลาคม พฤศจิกายน ธันวาคม",
    "ม.ค. ก.พ. มี.ค. เม.ย. พ.ค. มิ.ย. ก.ค. ส.ค. ก.ย. ต.ค. พ.ย. ธ.ค.",
) for month, name in enumerate(names.split(), 1)}
_MONTH_NAME = "(?i:" + "|".join(re.escape(n) + ("(?![a-z])" if n.isascii() else "") for n in sorted(_MONTHS, key=len, reverse=True)) + ")"
_HALF_DAY = {"凌晨": 0, "清晨": 0, "早上": 0, "上午": 0, "下午": 12, "傍晚": 12, "晚上": 12, "晚間": 12}
_END = r"(?!\d|[.,]\d)"
"""Ends a day, a month or an hour. Without it the start of a larger number is taken for one: 10月 8140元, tháng 30.000."""
_MONTH = rf"(?:1[0-2]|0?[1-9]){_END}(?!\s*{_UNIT})"
_TOKEN = re.compile(
    rf"""(?P<ymd>\d{{4}}(?:-\d{{1,2}}-\d{{1,2}}|/\d{{1,2}}/\d{{1,2}}|年\s*\d{{1,2}}\s*月\s*\d{{1,2}}{_END}\s*[日號号]?))
    |(?P<slashed>(?<![\d/.])\d{{1,2}}/\d{{1,2}}(?:/\d{{4}})?(?![\d/]))
    |(?P<md>\d{{1,2}}\s*月\s*\d{{1,2}}{_END}\s*[日號号]?)
    |(?P<dm>\d{{1,2}}\s*(?i:tháng)\s*{_MONTH})
    |(?P<named>\d{{1,2}}\s*{_MONTH_NAME})
    |(?P<month>\d{{1,2}}\s*月|(?i:tháng)\s*{_MONTH})
    |(?P<day>\d{{1,2}}\s*[日號号]|(?:(?i:ngày|tanggal)|วันที่)\s*\d{{1,2}}{_END}(?![/:]|\s*(?:(?i:tháng)|{_MONTH_NAME}|{_UNIT}))
        |\d{{1,2}}(?=\s*[-–]\s*\d{{1,2}}\s*(?:(?i:tháng)|{_MONTH_NAME})))
    |(?P<time>\d{{1,2}}:\d{{2}}(?::\d{{2}})?)
    |(?P<clock>(?:(?:{"|".join(_HALF_DAY)})\s*)?\d{{1,2}}\s*[點点](?:\s*半|\s*\d{{1,2}}\s*分)?|\d{{1,2}}\s*(?i:giờ|h(?![a-z]))(?:\s*\d{{2}}(?!\d))?|(?i:jam|pukul)\s*\d{{1,2}}{_END}(?!:))
    |(?P<art>第\s*\d{{1,4}}(?:-\d{{1,3}})?\s*[條条項项款]|(?<=[法例則])\s*\d{{1,4}}(?:-\d{{1,3}})?\s*[條条])
    |(?P<article>(?i:điều|pasal)\s*\d{{1,4}}(?:-\d{{1,3}})?|มาตรา\s*\d{{1,4}}(?:-\d{{1,3}})?)
    |(?P<clause>(?i:khoản|ayat)\s*\(?\d{{1,3}}\)?|วรรค\s*\d{{1,3}})
    |(?P<scaled>{_NUM}\s*{_UNIT}(?:\s*{_NUM}\s*{_UNIT})*(?:(?<=[萬万千百])\d(?![\d.,]))?)
    |(?P<num>{_NUM})""",
    re.X,
)
_DATED = {"ymd", "slashed", "md", "dm", "named", "month", "day", "time", "clock"}
_MONEY_AFTER = re.compile(r"\s*(?:[元塊块圓]|(?i:ntd|twd|đài tệ|dolar)|ดอลลาร์)")
_MONEY_BEFORE = re.compile(r"(?i:nt\$|ntd|twd|\$)\s*$")

Token = tuple


def _plain(text: str) -> str:
    """One spelling per word: full-width forms folded, spaces and invisible marks between characters
    dropped, and the simplified characters of the judging words mapped to traditional ones."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(c for c in text if not c.isspace() and unicodedata.category(c) != "Cf").translate(_SIMPLIFIED)


def _han_value(raw: str) -> int:
    """三萬二 is 32,000 and 兩百零五 is 205: a digit right after a unit counts in the next unit down, unless
    零 comes between."""
    total = section = digit = 0
    unit = 1
    for char in raw:
        if char in "萬万":
            total, section, digit, unit = (total + section + digit) * 10_000, 0, 0, 10_000
        elif char in _HAN_UNIT:
            unit = _HAN_UNIT[char]
            section, digit = section + (digit or 1) * unit, 0
        else:
            digit = digit * 10 + _HAN_DIGIT[char]
            unit = unit if _HAN_DIGIT[char] else 1
    return total + section + digit * max(unit // 10, 1)


def in_digits(text: str) -> str:
    """The text with every Chinese numeral as digits, for an article of law, where each one is a number:
    三分之一 is 1/3. A reply explains 四十小時 as 40 小時."""
    text = _HAN_FRACTION.sub(lambda m: f"{_han_value(m[2])}/{_han_value(m[1])}", text)
    return _HAN_NUMERAL.sub(lambda m: str(_han_value(m.group())), text)


def _decimal(raw: str) -> Decimal:
    try:
        return Decimal(raw.replace(",", "")).normalize()
    except InvalidOperation:
        return Decimal(0)


def _scaled(raw: str) -> Decimal:
    """2萬5千 is 25,000 and 1.9萬 is 19,000. A lone digit right after a Chinese unit counts in the next
    unit down, as people say it: 2萬5 is 25,000."""
    total, unit = Decimal(0), Decimal(1)
    for number, word in _SCALED_PART.findall(raw):
        unit = Decimal(_SCALES[word.lower()])
        total += _decimal(number) * unit
    if raw[-1].isdigit():
        total += Decimal(raw[-1]) * unit / 10
    return total.normalize()


def _date(month: int, day: int) -> tuple[Token, ...]:
    return (("md", month, day),) if month <= 12 and 1 <= day <= 31 else ()


def _clock(hour: int, minute: int, half: int | None) -> tuple[Token, ...]:
    """11 點 may be 11:00 or 23:00, and 晚上 11 點 is 23:00. 晚上 12 點 stays both."""
    if not 1 <= hour <= 12:
        hours = (hour,)
    elif half is None or hour == 12:
        hours = (hour, (hour + 12) % 24)
    else:
        hours = (hour + half,)
    return tuple(("time", f"{h:02d}:{minute:02d}") for h in hours)


def _number(raw: str) -> tuple[Token, ...]:
    """1.856 is a decimal or, in Vietnamese and Indonesian, 1,856. 17.00 may be a clock time."""
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
        whole = ("num", _decimal(raw.replace(".", "")))
        return (whole, ("num", _decimal(raw))) if raw.count(".") == 1 else (whole,)
    at = re.fullmatch(r"(\d{1,2})\.([0-5]\d)", raw)
    return ("num", _decimal(raw)), *((("time", f"{int(at[1]):02d}:{at[2]}"),) if at else ())


def _scan(text: str, lang: str = "zh-TW") -> Iterator[tuple[tuple[Token, ...], bool]]:
    """Each fact the text asserts, as every way a reader may take it, and whether it is written as an amount
    of money. 7/10 is July 10 in zh-TW and may be 7 October elsewhere. Only date and time parts, which the
    pattern caps at four digits, go through int()."""
    text = _HAN_STATED.sub(lambda m: str(_han_value(m.group())), unicodedata.normalize("NFKC", text))
    text = _LIST_MARKER.sub("", _SUB_ARTICLE.sub(r"\1-\3\2", text))
    for match in _TOKEN.finditer(text):
        kind, raw = match.lastgroup, match.group()
        digits = [int(d) for d in re.findall(r"\d+", raw)] if kind in _DATED else []
        plain = tuple(("num", Decimal(d)) for d in digits)
        if kind == "ymd":
            yield plain[:1], False
            yield (("md", digits[1], digits[2]),), False
        elif kind in ("slashed", "md", "dm"):
            month_first, day_first = _date(digits[0], digits[1]), _date(digits[1], digits[0])
            either = month_first if lang == "zh-TW" else month_first + day_first
            dates = {"md": month_first, "dm": day_first, "slashed": either}[kind]
            for readings in (dates,) if dates else (plain[:1], plain[1:2]):
                yield readings, False
            if len(digits) == 3:
                yield plain[2:], False
        elif kind == "named":
            yield _date(_MONTHS[re.sub(r"^\d+\s*", "", raw).lower()], digits[0]) or plain, False
        elif kind == "month":
            yield (("month", digits[0]),), False
        elif kind == "day":
            yield (("day", digits[0]), *plain), False
        elif kind == "time":
            yield (("time", f"{digits[0]:02d}:{digits[1]:02d}"),), False
        elif kind == "clock":
            minute, half = 30 if raw.endswith("半") else digits[1] if len(digits) > 1 else 0, _HALF_DAY.get(raw[:2])
            yield (*_clock(digits[0], minute, half), *(plain[:1] if half is None else ())), False
        elif kind in ("art", "article", "clause"):
            number = re.search(r"\d+(?:-\d+)?", raw).group()
            unit = _ART_UNIT[raw.rstrip()[-1]] if kind == "art" else "條" if kind == "article" else "項"
            yield (("art", number, unit),), False
        else:
            money = bool(_MONEY_AFTER.match(text, match.end())
                         or _MONEY_BEFORE.search(text, max(0, match.start() - 8), match.start()))
            yield (("num", _scaled(raw)),) if kind == "scaled" else _number(raw), money


def tokens(text: str, lang: str = "zh-TW") -> set[Token]:
    """The facts a text may be stating: dates as (month, day), times, article numbers, and plain numbers."""
    return {reading for readings, _ in _scan(text, lang) for reading in readings}


def describe(token: Token) -> str:
    kind = token[0]
    if kind == "md":
        return f"{token[1]}/{token[2]}"
    if kind in ("month", "day"):
        return f"{token[1]} {'月' if kind == 'month' else '日'}"
    if kind == "art":
        return f"第 {token[1]} {token[2]}"
    if kind == "num":
        shown = format(token[1], ",f")
        return shown if len(shown) <= 24 else shown[:24] + "…"
    return str(token[1])


@dataclass(frozen=True)
class Problem:
    kind: Literal["number", "amount", "term", "empty"]
    token: str
    message: str


EMPTY = Problem("empty", "", "回覆是空的。")


def _typed_facts(draft: dict) -> str:
    """The draft without names and addresses: free text read from a photo may say anything."""
    data = copy.deepcopy(draft)
    for path, spec in FIELDS.items():
        parent, _, leaf = path.rpartition(".")
        node = data.get(parent) if parent else data
        if spec.free_text and isinstance(node, dict):
            node.pop(leaf, None)
    return json.dumps(data, ensure_ascii=False)


def _worker_facts(case: Case) -> list[str]:
    """The draft holds only the sum of all the payslips, so each payslip and the pay that counts are added."""
    slips = [slip.model_dump_json() for slip in source_of(case, "payslips.gross_pay").slips]
    counted = [str(slip["gross_pay"]) for slip in materialize(case).get("payslips", [])]
    return [_typed_facts(case.draft), *slips, *counted, case.user_text()]


def _stated(texts: Iterable[str], lang: str) -> set[Token]:
    """What the texts state. A date states its month and its day too."""
    found = set().union(*(tokens(text, lang) for text in texts))
    dates = [token for token in found if token[0] == "md"]
    return found | {("month", month) for _, month, _ in dates} | {("day", day) for _, _, day in dates}


def grounding(case: Case, report: dict | None, extra: Iterable[str] = (), lang: str = "zh-TW") -> set[Token]:
    """Numbers the reply may use: the facts, what the worker typed, the report, and tool output the
    engine produced. The assistant's own earlier replies are left out on purpose."""
    return _stated([*_worker_facts(case), json.dumps(report, ensure_ascii=False) if report else "",
                    f"shifts: {len(case.draft.get('shifts', []))}", *extra], lang)


def check(text: str, case: Case, report: dict | None, extra: Iterable[str] = (), lang: str = "zh-TW") -> list[Problem]:
    """`report` is the engine's report on the current facts, or None while there is none. Only a report
    lets the reply judge legality or name an amount the worker did not give. `lang` is the reply's language."""
    known, owned = grounding(case, report, extra, lang), _stated(_worker_facts(case), lang)
    unknown, unowned = set(), set()
    for readings, money in _scan(text, lang):
        if known.isdisjoint(readings):
            unknown.add(readings[0])
        elif report is None and money and owned.isdisjoint(readings):
            unowned.add(readings[0])
    problems = [Problem("number", shown, f"回覆提到「{shown}」，但這個數字不在資料、工人說的話或報告裡。")
                for shown in map(describe, sorted(unknown, key=str))]
    if report is not None:
        return problems
    problems += [Problem("amount", shown, f"報告出來之前，回覆提到金額「{shown}」，但工人沒說過，資料表裡也沒有。")
                 for shown in map(describe, sorted(unowned, key=str))]
    for match in _JUDGING.finditer(_plain(text)):
        problems.append(Problem("term", match.group(), f"報告出來之前不能使用「{match.group()}」這類判斷合法性的字眼。"))
    return problems
