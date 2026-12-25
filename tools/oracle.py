"""A second calculation of the same questions, written from the law and the ministry's own pages only.

It shares no code with labor_radar. It reads the raw JSON a user would send, so a mistake in the intake, in the
engine or in a rule shows up as a difference. When this file was written, labor_radar/engine.py and the modules under
labor_radar/rules had not been opened. The part for fewer than 174 agreed hours was added later, with those modules
already read. tools/oracle_diff.py compares the two.

Money and hours are Fractions. Nothing is rounded here.

Sources, all opened 2026-12-23:
  勞動基準法 (113-07-31)            https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=N0030001
  勞動基準法施行細則 (113-03-27)    https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=N0030002
  最低工資法 (112-12-27)            https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=N0030028
  紀念日及節日實施條例 (114-05-28)  https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=D0020095
  歷年最低工資                      https://www.mol.gov.tw/1607/28162/28166/28180/99861/28184/29016/
  加班費試算，月薪制和時薪制         https://calcr2.mol.gov.tw/Monthly  https://calcr2.mol.gov.tw/Daily
"""

from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from fractions import Fraction as F
from functools import cached_property
from itertools import groupby

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

MINIMUM = {
    # year: (monthly, hourly). 歷年最低工資; 最低工資法 14: 自次年一月一日實施.
    2024: (27470, 183),
    2025: (28590, 190),
    2026: (29500, 196),
    2027: (30900, 205),
}

HOLIDAYS = frozenset(
    date.fromisoformat(d)
    for d in """
    2024-01-01 2024-02-09 2024-02-10 2024-02-11 2024-02-12 2024-02-28 2024-04-04 2024-04-05 2024-05-01
    2024-06-10 2024-09-17 2024-10-10
    2025-01-01 2025-01-28 2025-01-29 2025-01-30 2025-01-31 2025-02-28 2025-04-03 2025-04-04 2025-05-01
    2025-05-31 2025-09-28 2025-10-06 2025-10-10 2025-10-25 2025-12-25
    2026-01-01 2026-02-15 2026-02-16 2026-02-17 2026-02-18 2026-02-19 2026-02-28 2026-04-04 2026-04-05
    2026-05-01 2026-06-19 2026-09-25 2026-09-28 2026-10-10 2026-10-25 2026-12-25
    2027-01-01 2027-02-04 2027-02-05 2027-02-06 2027-02-07 2027-02-08 2027-02-28 2027-04-04 2027-04-05
    2027-05-01 2027-06-09 2027-09-15 2027-09-28 2027-10-10 2027-10-25 2027-12-25
    """.split()
)
"""勞動基準法 37 I with 紀念日及節日實施條例 4 and 6 (in force 2025-05-30) and, before that, the repealed
紀念日及節日實施辦法 3, 4 and 5. Lunar dates are read off the official office calendars for 民國 113 to 116.
條例 6 I (1): 自農曆十二月末日之前一日至翌年一月三日，放假五日. 6 II: 兒童節與清明節同一日時，於前一日放假。
但逢星期四時，於後一日放假."""

VOTING_DAYS = frozenset({date(2026, 11, 28)})
"""勞動部 107-11-08 勞動條3字第1070131460號公告. Only a voter whose workday it is has the day off."""

FULL_TIME_MONTHLY_HOURS = 174
"""勞動部常見問答 7160: 一般勞工平均每月正常工時數 174 小時."""


@dataclass(frozen=True)
class Shift:
    start: datetime
    end: datetime
    break_minutes: int

    @property
    def workday(self) -> date:
        """施行細則 17: 正常工作時間跨越二曆日者，其工作時間應合併計算."""
        return self.start.date()

    @property
    def hours(self) -> F:
        return F(int((self.end - self.start).total_seconds()) // 60 - self.break_minutes, 60)

    @property
    def hours_after_midnight(self) -> F:
        """The least time that can have been worked after midnight, with the whole break placed there."""
        midnight = datetime.combine(self.workday + timedelta(days=1), time())
        minutes = max(0, int((self.end - midnight).total_seconds()) // 60 - self.break_minutes)
        return F(minutes, 60)


@dataclass(frozen=True)
class Day:
    date: date
    shifts: tuple[Shift, ...]

    @cached_property
    def hours(self) -> F:
        return sum((s.hours for s in self.shifts), F(0))

    @property
    def pattern(self) -> tuple:
        return tuple((s.start.time(), s.end.time()) for s in self.shifts)

    @property
    def holiday(self) -> bool:
        return self.date in HOLIDAYS


@dataclass(frozen=True)
class Record:
    hourly: bool
    wage: F
    monthly_hours: F | None
    start: date
    end: date
    week_start: int | None
    days: tuple[Day, ...]
    slips: tuple[tuple[date, date, F], ...]
    looks_full_time: bool = False

    @cached_property
    def split_holidays(self) -> frozenset[date]:
        """Holidays and voting days that an overnight shift enters or leaves at midnight. No statute says how such a
        shift is split, so the double pay for these days is left out of the amounts. For a voting day the ministry
        counts by the clock, 午前零時至午後十二時 (108-03-04 勞動條2字第1080130118號)."""
        special = HOLIDAYS | VOTING_DAYS
        return frozenset(
            day for d in self.days for s in d.shifts
            if s.end > datetime.combine(s.workday + timedelta(days=1), time())
            for day in (s.workday, s.workday + timedelta(days=1)) if day in special
        )

    @classmethod
    def from_json(cls, raw: dict) -> "Record":
        shifts = []
        for s in raw["shifts"]:
            day = date.fromisoformat(s["date"])
            begin = datetime.combine(day, time.fromisoformat(s["start"]))
            end = datetime.combine(day, time.fromisoformat(s["end"]))
            if end <= begin:
                end += timedelta(days=1)
            shifts.append(Shift(begin, end, s.get("break_minutes", 0)))
        shifts.sort(key=lambda s: s.start)
        # 施行細則 17: 正常工作時間跨越二曆日者，其工作時間應合併計算. A night shift noted as two rows that meet is one shift.
        for i in range(len(shifts) - 1, 0, -1):
            a, b = shifts[i - 1], shifts[i]
            if a.end == b.start and b.end - a.start <= timedelta(hours=24):
                shifts[i - 1:i + 1] = [Shift(a.start, b.end, a.break_minutes + b.break_minutes)]
        job = raw["employment"]
        week = job.get("week_starts_on", "unknown")
        hours = job.get("agreed_monthly_hours")
        return cls(
            hourly=job["pay_basis"] == "hourly",
            wage=F(str(job["agreed_wage"])),
            monthly_hours=None if hours is None else F(str(hours)),
            start=date.fromisoformat(raw["period"]["start"]),
            end=date.fromisoformat(raw["period"]["end"]),
            week_start=None if week == "unknown" else WEEKDAYS.index(week),
            days=tuple(Day(d, tuple(g)) for d, g in groupby(shifts, key=lambda s: s.workday)),
            slips=tuple(
                (date.fromisoformat(p["period"]["start"]), date.fromisoformat(p["period"]["end"]), F(str(p["gross_pay"])))
                for p in raw.get("payslips", [])
            ),
        )


def _part(hours: F, low: int, high: int | None = None) -> F:
    """How many of the day's hours fall after hour `low` and up to hour `high`."""
    top = hours if high is None else min(hours, F(high))
    return max(F(0), top - low)


def hourly_rate(record: Record, day: date) -> F:
    """平日每小時工資額, never below the minimum wage.

    最低工資法 5: 其議定之工資低於最低工資者，以本法所定之最低工資為其工資數額.
    Monthly pay: 勞動部常見問答 7119, 月薪 ÷ 30 ÷ 8.
    Monthly pay for fewer than 174 agreed hours has no official formula. The rate is taken over from
    tools/sources_extra.md, 引擎的計算慣例 5: the salary spread over those hours, with no floor, unless `_as_read` takes the
    job for full time. So the rate itself is not checked a second time, only the hours it is paid for.
    """
    monthly, hourly = MINIMUM[day.year]
    if record.hourly:
        return max(record.wage, F(hourly))
    if part_time_monthly(record):
        return record.wage / record.monthly_hours
    return max(record.wage, F(monthly)) / 240


def part_time_monthly(record: Record) -> bool:
    return (not record.hourly and not record.looks_full_time
            and record.monthly_hours is not None and record.monthly_hours < FULL_TIME_MONTHLY_HOURS)


def one_day(record: Record) -> F:
    """一日工資 of a monthly salary, 月薪 ÷ 30, in hours of `hourly_rate`."""
    return record.monthly_hours / 30 if part_time_monthly(record) else F(8)


# What is owed for one day on top of the flat pay. "Flat" is what an employer who only knows the agreed wage pays:
# for hourly pay the rate times the hours, for monthly pay the salary, which already covers the normal hours of
# workdays and one day's wage for the regular leave day, the rest day and holidays (39: 工資應由雇主照給).
# So the same statutory total leaves a different amount open in the two cases, by exactly one hourly wage per hour.


def overtime_extra(record: Record, hours: F) -> F:
    """24 I: 延長工作時間在二小時以內者，按平日每小時工資額加給三分之一以上；再延長工作時間在二小時以內者，加給三分之二以上.

    施行細則 20-1 (1): 每日工作時間超過八小時之部分. Past the 4th hour of overtime the article is silent; the second
    rate goes on, as the ministry says no lower rate may be agreed (105-11-10 news release, /1607/1632/2660/20773).
    """
    first, second = _part(hours, 8, 10), _part(hours, 10)
    premium = first / 3 + second * 2 / 3
    return premium if record.hourly else premium + first + second


def rest_day_extra(record: Record, hours: F) -> F:
    """24 II: 二小時以內者，另再加給一又三分之一以上；工作二小時後再繼續工作者，另再加給一又三分之二以上.

    The day's pay is 4/3, 5/3 and, from the 9th hour, 8/3 of the hourly wage. Both official calculators use these
    three numbers. For hourly pay they are the whole pay for the day and not an amount on top of the hourly wage:
      勞動部《商業服務業調適指引》 p.26: 時薪 150 元，第 6 天出勤 3 小時，「當日應給付之工資為 900 元」
        (four hours counted under the rule then in force: 150 x 4/3 x 2 + 150 x 5/3 x 2).
      臺中市政府勞工局《勞動基準法修正案常見問答集》 114-11-13: 時薪 198 元，1 小時 264 元 (198 x 4/3),
        3 小時「當日應給付之工資為 858 元」 (198 x 4/3 x 2 + 198 x 5/3), 10 小時 3,564 元 (198 x 18).
    The reason is in 勞動部常見問答 7170: an hourly wage of at least the minimum already contains the pay 照給 for
    the regular leave day and the rest day. An hourly worker paid flat for the day has had 1 of the 4/3.
    """
    total = _part(hours, 0, 2) * F(4, 3) + _part(hours, 2, 8) * F(5, 3) + _part(hours, 8) * F(8, 3)
    return total - hours if record.hourly else total


def holiday_extra(record: Record, hours: F) -> F:
    """39: 雇主經徵得勞工同意於休假日工作者，工資應加倍發給.

    勞動部常見問答 7154: 除當日工資照給外，再加發一日工資 ... 即使未滿8小時; 超過8小時部分，應依同法第24條規定辦理.
    For hourly pay one day's wage is the pay of the hours worked, up to 8: 96-11-01 news release, 應按平日工資數額給付
    兩倍之工資, and the hourly calculator.
    """
    if not hours:
        return F(0)
    return (min(hours, F(8)) if record.hourly else one_day(record)) + overtime_extra(record, hours)


def leave_day_extra(record: Record, hours: F) -> F:
    """102-01-09 勞動2字第1010090930號: 勞工已有於例假日出勤之事實，其當日出勤之工資，仍應加倍發給.

    The hours past 8 are not in here. The same ruling puts them under 24 I: 至該日工作時間超過 8 小時部分 ... 仍應依同法第
    24 條第 1 款及第 2 款規定計給延時工資. They are owed whether or not the day was the regular leave day."""
    return holiday_extra(record, min(hours, F(8)))


@dataclass
class Opinion:
    """Amounts are what a flat-paying employer still owes: the lowest that holds whichever days were the rest day and
    the regular leave day, since the roster does not say."""

    minimum: F = F(0)
    overtime: F = F(0)
    rest: F = F(0)
    leave: F = F(0)
    holiday: F = F(0)
    possible: F = F(0)
    """Pay for the regular leave day, for a holiday that may have been the rest day and for a voting day, and the
    monthly minimum wage when the record does not settle that the job is full time."""
    possible_minimum: F = F(0)
    """The minimum wage in `possible`."""
    entitled: F = F(0)
    """Everything certainly due for the period, base pay included."""
    flat: F = F(0)
    """What the agreed wage alone comes to, minimum wage ignored."""
    by_start: dict[int, tuple[F, F]] = field(default_factory=dict)
    """Week start -> (rest-day extra, regular-leave-day extra)."""
    facts: dict[str, bool] = field(default_factory=dict)
    overtime_hours: dict[tuple[int, int], F] = field(default_factory=dict)
    roles: dict[date, str] = field(default_factory=dict)


def _split_weeks(record: Record, start: int) -> list[list[Day]]:
    """施行細則 22-3: 例假，以每七日為一週期，依曆計算. Days outside the record are unknown and counted as days off,
    which can only lower the amount."""
    def first(day: Day) -> date:
        return day.date - timedelta(days=(day.date.weekday() - start) % 7)
    return [list(group) for _, group in groupby(record.days, key=first)]


def _unsettled_holidays(record: Record, week: list[Day], roles: dict[date, str]) -> set[date]:
    """The worked holidays of a week that may have been a day off. A week that lacks n days off has n of them; the ones
    with the highest pay are taken, so that what is left is owed whichever days they were."""
    missing = 2 - (7 - len(week))
    if missing <= 0:
        return set()
    ranked = sorted((d for d in week if d.holiday and d.date not in record.split_holidays),
                    key=lambda d: (holiday_extra(record, min(d.hours, F(8))) * hourly_rate(record, d.date), d.date))
    return {d.date for d in ranked[-missing:]} | {d.date for d in ranked if d.date in roles}


def _day_claim(record: Record, day: Day, role: str | None, short: bool) -> tuple[F, F]:
    """(owed for certain on top of the flat pay, owed only if a fact the roster does not show is confirmed).

    `short` marks a worked holiday that may have been a day off, which is the second kind. 施行細則 23-1 I: 休假遇本法第三十六條所定
    例假及休息日者，應予補假. 常見問答 7239: 補假當天性質即為國定假日. So if it was the rest day, the day is paid as a rest
    day and the holiday moves; only if it was a normal workday is it paid double.
    """
    rate = hourly_rate(record, day.date)
    base = rest_day_extra if role == "rest" else overtime_extra
    double = leave_day_extra(record, day.hours) if role == "leave" else F(0)
    if day.date in record.split_holidays:
        return base(record, day.hours) * rate, double * rate
    if day.holiday:
        extra = holiday_extra(record, min(day.hours, F(8)))
        return (base(record, day.hours) + (F(0) if short else extra)) * rate, (double + (extra if short else F(0))) * rate
    if day.date in VOTING_DAYS and role is None:
        # 勞動條2字第1080130118號: 應加給該工作時間之工資 ... 逾「原約定之正常工作時段」之部分，應依第 24 條第 1 項計給.
        return base(record, day.hours) * rate, min(day.hours, F(8)) * rate
    return base(record, day.hours) * rate, double * rate


def _roles(record: Record, week: list[Day]) -> dict[date, str]:
    """36 I: 勞工每七日中應有二日之休息，其中一日為例假，一日為休息日.

    With one day off the rest day was worked, with none the regular leave day too. Which day it was is for the parties
    to agree, so every worked day is tried as the rest day and the one that adds least is kept. The regular leave day
    is the one of the others that adds least, a holiday last, because its pay is only reported as possible.
    """
    missing = 2 - (7 - len(week))
    if missing <= 0:
        return {}
    def added(day: Day) -> F:
        return _day_claim(record, day, "rest", True)[0] - _day_claim(record, day, None, True)[0]
    rest = min(week, key=lambda d: (added(d), d.holiday, d.date))
    if missing == 1:
        return {rest.date: "rest"}
    leave = min((d for d in week if d is not rest), key=lambda d: (
        d.holiday, leave_day_extra(record, d.hours) * hourly_rate(record, d.date), d.hours, d.date))
    return {rest.date: "rest", leave.date: "leave"}


def _as_read(record: Record, start: int) -> Record:
    """引擎的計算慣例 5: 160 agreed hours or more, and a week with five full days besides the rest day and the regular leave
    day, is read as a full-time job whose hours were counted for one month. The line at 160 (four weeks of 40 hours) is this
    project's own, not the ministry's."""
    if record.hourly or record.monthly_hours is None or record.monthly_hours < 160:
        return record
    full_time = replace(record, looks_full_time=True)
    for week in _split_weeks(record, start):
        off = _roles(full_time, week)
        if len([d for d in week if d.date not in off and d.hours >= 8]) >= 5:
            return full_time
    return record


def _monthly_minimum(record: Record, roles: dict[date, str], start: int) -> tuple[F, F]:
    """(owed for certain, owed only if a fact the roster does not show is confirmed) to reach the monthly minimum wage.

    常見問答 7160: 所稱最低工資係以法定正常工作時間每週40小時之上限為計算基礎 ... ÷12個月=174小時.
    注意事項 陸、二(一): 按月計酬者，不得低於按工作時間比例計算之每月基本工資.
    174 hours settle it. With fewer hours, or none agreed, the proportional amount is what a part-time job is owed, and
    the record does not say that the job is part time. One week of 40 normal hours reaches the limit that the full
    amount is counted from, so then the whole gap may be owed. 引擎的計算慣例 10: with fewer than 160 agreed hours, a
    proportional gap comes first.
    """
    certain = possible = F(0)
    for year, month in _months(record):
        minimum = F(MINIMUM[year][0])
        gap = max(F(0), minimum - record.wage)
        weeks = [
            sum((min(d.hours, F(8)) for d in week
                 if (d.date.year, d.date.month) == (year, month) and d.date not in roles), F(0))
            for week in _split_weeks(record, start)
        ]
        hours = sum(weeks, F(0)) if record.monthly_hours is None else record.monthly_hours
        if hours >= FULL_TIME_MONTHLY_HOURS:
            certain += gap
            continue
        proportional = max(F(0), minimum * hours / FULL_TIME_MONTHLY_HOURS - record.wage)
        full_time = gap if max(weeks, default=F(0)) >= 40 else F(0)
        clearly_part_time = record.monthly_hours is not None and record.monthly_hours < 160
        possible += (proportional or full_time) if clearly_part_time else (full_time or proportional)
    return certain, possible


def judge(raw: dict) -> Opinion:
    record = Record.from_json(raw)
    out = Opinion()

    starts = range(7) if record.week_start is None else (record.week_start,)
    readings = {start: _as_read(record, start) for start in starts}
    plans, claims, minimums = {}, {}, {}
    for start, record in readings.items():
        roles, short = {}, set()
        for week in _split_weeks(record, start):
            found = _roles(record, week)
            roles |= found
            short |= _unsettled_holidays(record, week, found)
        parts = [_day_claim(record, d, roles.get(d.date), d.date in short) for d in record.days]
        plans[start] = roles, short
        minimums[start] = (F(0), F(0)) if record.hourly else _monthly_minimum(record, roles, start)
        certain, possible = minimums[start]
        claims[start] = sum((c for c, _ in parts), certain), sum((p for _, p in parts), possible)
        out.by_start[start] = (
            sum((rest_day_extra(record, d.hours) * hourly_rate(record, d.date)
                 for d in record.days if roles.get(d.date) == "rest"), F(0)),
            sum((leave_day_extra(record, d.hours) * hourly_rate(record, d.date)
                 for d in record.days if roles.get(d.date) == "leave"), F(0)),
        )
    chosen = min(starts, key=claims.__getitem__)
    record = readings[chosen]
    out.roles, short = plans[chosen]
    out.rest, out.leave = out.by_start[chosen]
    out.possible = claims[chosen][1]

    for day in record.days:
        rate = hourly_rate(record, day.date)
        role = out.roles.get(day.date)
        if day.holiday and day.date not in short and day.date not in record.split_holidays:
            out.holiday += holiday_extra(record, min(day.hours, F(8))) * rate
        if role != "rest":
            out.overtime += overtime_extra(record, day.hours) * rate
        month = (day.date.year, day.date.month)
        # 36 III: 於休息日工作之時間，計入第三十二條第二項所定延長工作時間總數. 常見問答 7221: 休假日 8 小時以內不計.
        counted = day.hours if role == "rest" else _part(day.hours, 8)
        out.overtime_hours[month] = out.overtime_hours.get(month, F(0)) + counted

    if record.hourly:
        for day in record.days:
            agreed, due = record.wage, F(0)
            for shift in day.shifts:
                late = shift.hours_after_midnight
                due += (shift.hours - late) * hourly_rate(record, day.date)
                due += late * hourly_rate(record, day.date + timedelta(days=1))
            out.flat += agreed * day.hours
            out.minimum += due - agreed * day.hours
    else:
        out.flat = record.wage * len(_months(record))
        out.minimum, out.possible_minimum = minimums[chosen]
    out.entitled = out.flat + out.minimum + out.overtime + out.rest + out.holiday

    out.facts = _facts(record, out)
    return out


def _months(record: Record) -> list[tuple[int, int]]:
    months, day = [], record.start.replace(day=1)
    while day <= record.end:
        months.append((day.year, day.month))
        day = (day + timedelta(days=32)).replace(day=1)
    return months


def _facts(record: Record, out: Opinion) -> dict[str, bool]:
    """What the articles ask about, answered from the hours alone."""
    shifts = [s for d in record.days for s in d.shifts]
    longest = run = 0
    previous = None
    for day in record.days:
        run = run + 1 if previous and day.date - previous == timedelta(days=1) else 1
        longest, previous = max(longest, run), day.date

    def every_start(test) -> bool:
        return all(test(out.by_start[s]) for s in out.by_start)

    zero_off = {
        start: any(len(week) == 7 for week in _split_weeks(record, start)) for start in out.by_start
    }
    quarters = []
    months = _months(record)
    for index in range(len(months) - 2):
        quarters.append(sum((out.overtime_hours.get(m, F(0)) for m in months[index:index + 3]), F(0)))
    changes = [
        (b.start - a.end, a, b)
        for a, b, x_pattern, y_pattern in (
            (x.shifts[-1], y.shifts[0], x.pattern, y.pattern) for x, y in zip(record.days, record.days[1:]))
        if x_pattern != y_pattern
    ]
    return {
        # 30 I: 每日不得超過八小時.
        "over_8": any(d.hours > 8 for d in record.days),
        # 32 II: 延長勞工之工作時間連同正常工作時間，一日不得超過十二小時.
        "over_12": any(d.hours > 12 for d in record.days),
        # 32 II: 一個月不得超過四十六小時 ... 五十四小時，每三個月不得超過一百三十八小時.
        "over_46": any(h > 46 for h in out.overtime_hours.values()),
        "over_54": any(h > 54 for h in out.overtime_hours.values()),
        "over_138": any(h > 138 for h in quarters),
        # 34 II: 更換班次時，至少應有連續十一小時之休息時間. The same parts at the same hours are the same shift, also
        # when the day has two parts.
        "under_11": any(gap < timedelta(hours=11) for gap, _, _ in changes),
        # 35: 繼續工作四小時，至少應有三十分鐘之休息. No 30 minutes at all in a shift of more than 4 hours.
        "no_break": any(s.hours > 4 and s.break_minutes < 30 for s in shifts),
        # n breaks of 30 minutes cut the shift into n + 1 pieces, and one piece has to be over 4 hours.
        "break_too_short": any(s.hours > 4 * (s.break_minutes // 30 + 1) for s in shifts),
        # 36 I and 施行細則 22-3: 不得使勞工連續工作逾六日.
        "seven_in_a_row": longest >= 7,
        "cycle_without_leave": all(zero_off.values()),
        "cycle_without_leave_for_some_start": any(zero_off.values()),
        "rest_day_worked": every_start(lambda pair: pair[0] > 0),
        "rest_day_worked_for_some_start": any(pair[0] > 0 for pair in out.by_start.values()),
        "holiday_worked": any(d.holiday for d in record.days),
        "holiday_across_midnight": bool(record.split_holidays),
        "voting_day_worked": any(d.date in VOTING_DAYS for d in record.days),
        "below_minimum": _below_minimum(record),
    }


def _below_minimum(record: Record) -> bool:
    if record.hourly:
        return any(record.wage < MINIMUM[y][1] for y in range(record.start.year, record.end.year + 1))
    return any(record.wage < MINIMUM[y][0] for y in range(record.start.year, record.end.year + 1))


def owed(raw: dict, out: Opinion | None = None) -> F:
    """The least the employer still owes for the whole period, the regular leave day left out.

    勞動基準法 22 II: 工資應全額直接給付勞工. With pay slips the gross pay is compared with everything due; without them
    the employer is taken to have paid the agreed wage for the hours worked."""
    out = out or judge(raw)
    paid = sum((p for _, _, p in Record.from_json(raw).slips), F(0)) if raw.get("payslips") else out.flat
    return max(F(0), out.entitled - paid)
