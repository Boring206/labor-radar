"""Day-by-day facts every rule reads: hours, what kind of day it was, the wage floor.

A shift belongs to the day it starts. Days are grouped into 7-day cycles starting on
`week_start` (施行細則 §22-3: 以每七日為一週期，依曆計算); the start is agreed by the
parties, so when the worker does not know it the engine builds one ledger per weekday.
§36 I requires two rest days per cycle; when fewer were taken, the shortest worked day
is treated as the 休息日, which gives the smallest legal premium, and the next shortest as the 例假.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from enum import StrEnum
from fractions import Fraction
from functools import cached_property

from labor_radar.model import NTD, Hours, PayBasis, Shift, WorkRecord
from labor_radar.rules import holidays, minimum_wage
from labor_radar.rules.holidays import Holiday
from labor_radar.rules.minimum_wage import MinimumWage

NORMAL_DAY_HOURS = Hours(Fraction(8))
MONTHLY_WAGE_DAYS = 30
FULL_TIME_MONTHLY_HOURS = Hours(Fraction(174))
FULL_TIME_WEEKLY_HOURS = Hours(Fraction(40))  # 174 h a month is this week averaged over a year: (40 × 52 + 8) ÷ 12
FULL_TIME_FOUR_WEEKS = Hours(4 * FULL_TIME_WEEKLY_HOURS)  # what a month with 20 working days adds up to
REST_DAYS_PER_CYCLE = 2


class DayKind(StrEnum):
    OFF = "off"
    NORMAL = "normal"
    REST_DAY = "rest_day"
    REGULAR_LEAVE = "regular_leave"
    HOLIDAY = "holiday"


@dataclass(frozen=True)
class Day:
    day: date
    shifts: tuple[Shift, ...]
    kind: DayKind
    holiday: Holiday | None
    minimum: MinimumWage | None
    cycle: date
    """The first day of its 7-day cycle."""
    days_off_missing: int
    """How many of the cycle's two days off were worked, so how many of its worked days are the 休息日 or 例假."""

    @cached_property
    def hours(self) -> Hours:
        return Hours(sum((s.hours for s in self.shifts), Fraction(0)))

    @property
    def worked(self) -> bool:
        return self.kind is not DayKind.OFF


@dataclass(frozen=True)
class Ledger:
    record: WorkRecord
    days: tuple[Day, ...]
    week_start: int

    @property
    def week_start_known(self) -> bool:
        return self.record.employment.week_starts_on is not None

    @property
    def employment(self):
        return self.record.employment

    @cached_property
    def _worked(self) -> tuple[Day, ...]:
        return tuple(d for d in self.days if d.worked)

    def worked_days(self) -> tuple[Day, ...]:
        return self._worked

    def has_full_time_week(self, month: tuple[int, int] | None = None) -> bool:
        """Whether one 7-day cycle reaches 40 h of 正常工作時間, counting only the days of `month` when given.

        A month with 21 working days stops at 168 h, so a month's total cannot tell full time from part time."""
        weeks: dict[date, Fraction] = defaultdict(Fraction)
        for d in self.worked_days():
            if d.kind in (DayKind.NORMAL, DayKind.HOLIDAY) and month in (None, (d.day.year, d.day.month)):
                weeks[d.cycle] += min(d.hours, NORMAL_DAY_HOURS)
        return any(hours >= FULL_TIME_WEEKLY_HOURS for hours in weeks.values())

    @cached_property
    def full_time_by_roster(self) -> bool:
        """160 to 173 agreed hours with a 40-hour week on the roster: read as full time.

        Many full-timers type the hours of that one month, 168 or 160. The line at 160 is ours, not 勞動部's."""
        e = self.employment
        hours = e.agreed_monthly_hours
        return (e.pay_basis is PayBasis.MONTHLY and hours is not None
                and FULL_TIME_FOUR_WEEKS <= hours < FULL_TIME_MONTHLY_HOURS and self.has_full_time_week())

    def part_time_hours(self) -> Hours | None:
        """約定每月正常工作時數 of a monthly-paid worker who agreed to less than full time."""
        e = self.employment
        hours = e.agreed_monthly_hours
        if (e.pay_basis is PayBasis.MONTHLY and hours is not None and hours < FULL_TIME_MONTHLY_HOURS
                and not self.full_time_by_roster):
            return hours
        return None

    def normal_hours(self, year: int, month: int) -> Hours:
        """正常工作時間 recorded in one calendar month: up to 8 h a day, 休息日 and 例假 work left out."""
        return Hours(sum(
            (min(d.hours, NORMAL_DAY_HOURS) for d in self.worked_days()
             if (d.day.year, d.day.month) == (year, month) and d.kind in (DayKind.NORMAL, DayKind.HOLIDAY)),
            Fraction(0),
        ))

    def agreed_hourly(self) -> NTD:
        e = self.employment
        if e.pay_basis is PayBasis.HOURLY:
            return e.agreed_wage
        part_time = self.part_time_hours()
        if part_time is not None:
            return NTD(e.agreed_wage / part_time)
        return NTD(e.agreed_wage / MONTHLY_WAGE_DAYS / NORMAL_DAY_HOURS)

    def hourly_rate(self, day: Day) -> NTD:
        """平日每小時工資額, never below the minimum wage in force that day.

        A monthly-paid part-timer gets 月薪 ÷ 約定每月正常工作時數 with no floor: their floor
        is prorated by 勞動部 guidance, which the minimum wage rule reports as needs_human.
        """
        e = self.employment
        if day.minimum is None or self.part_time_hours() is not None:
            return self.agreed_hourly()
        if e.pay_basis is PayBasis.HOURLY:
            return NTD(max(e.agreed_wage, day.minimum.hourly))
        return NTD(max(e.agreed_wage, day.minimum.monthly) / MONTHLY_WAGE_DAYS / NORMAL_DAY_HOURS)

    def daily_wage(self, day: Day) -> NTD:
        """One day's wage: 平日每小時工資額 × 8, which is 月薪 ÷ 30 for full-time monthly pay."""
        if self.part_time_hours() is not None:
            return NTD(self.employment.agreed_wage / MONTHLY_WAGE_DAYS)
        return NTD(self.hourly_rate(day) * NORMAL_DAY_HOURS)

    def overtime_hours(self, day: Day) -> Hours:
        """延長工作時間: past 8 h on a day (施行細則 §20-1; on 休假日/例假 per 勞動部 函釋), every 休息日 hour."""
        match day.kind:
            case DayKind.NORMAL | DayKind.HOLIDAY | DayKind.REGULAR_LEAVE:
                return Hours(max(Fraction(0), day.hours - NORMAL_DAY_HOURS))
            case DayKind.REST_DAY:
                return day.hours
            case DayKind.OFF:
                return Hours(Fraction(0))


def _cycle_start(day: date, week_starts_on: int) -> date:
    return day - timedelta(days=(day.weekday() - week_starts_on) % 7)


def joined(shifts: Iterable[Shift]) -> tuple[Shift, ...]:
    """The shifts in order, with rows that meet end to start as one: a night shift is often written as one row before
    midnight and one after, and §17 of the 施行細則 counts it as one day's work."""
    out: list[Shift] = []
    for shift in sorted(shifts, key=lambda s: s.start):
        if out and out[-1].end == shift.start and shift.end - out[-1].start <= timedelta(days=1):
            last = out.pop()
            shift = Shift(last.start, shift.end, last.break_minutes + shift.break_minutes)
        out.append(shift)
    return tuple(out)


def build(record: WorkRecord, week_start: int | None = None) -> Ledger:
    """`week_start` overrides an unknown cycle start; a known one always wins."""
    record = replace(record, shifts=joined(record.shifts))
    known = record.employment.week_starts_on
    week_start = known if known is not None else (week_start or 0)
    shifts_by_day: dict[date, list[Shift]] = defaultdict(list)
    for shift in record.shifts:
        shifts_by_day[shift.workday].append(shift)

    kinds: dict[date, DayKind] = {}
    for day in record.period.days():
        if not shifts_by_day.get(day):
            kinds[day] = DayKind.OFF
        elif (holiday := holidays.on(day)) and not holiday.voters_only:
            kinds[day] = DayKind.HOLIDAY
        else:
            kinds[day] = DayKind.NORMAL

    def hours_on(day: date) -> Fraction:
        return sum((s.hours for s in shifts_by_day[day]), Fraction(0))

    days_off_missing: dict[date, int] = {}
    cycle_starts = sorted({_cycle_start(d, week_start) for d in kinds})
    for start in cycle_starts:
        cycle = [start + timedelta(days=i) for i in range(7)]
        known = [d for d in cycle if d in kinds]
        rest_taken = sum(1 for d in known if kinds[d] is DayKind.OFF) + (7 - len(known))
        missing = max(0, REST_DAYS_PER_CYCLE - rest_taken)
        if not missing:
            continue
        days_off_missing[start] = missing
        worked = [d for d in known if kinds[d] is not DayKind.OFF]
        rest_day = min(worked, key=lambda d: (hours_on(d), kinds[d] is DayKind.HOLIDAY, d))
        worked.remove(rest_day)
        if missing == REST_DAYS_PER_CYCLE:
            regular_leave = min(worked, key=lambda d: (kinds[d] is DayKind.HOLIDAY, hours_on(d), d))
            kinds[regular_leave] = DayKind.REGULAR_LEAVE
        kinds[rest_day] = DayKind.REST_DAY

    days = tuple(
        Day(
            day=day,
            shifts=tuple(shifts_by_day.get(day, ())),
            kind=kind,
            holiday=holidays.on(day),
            minimum=minimum_wage.in_force_on(day),
            cycle=_cycle_start(day, week_start),
            days_off_missing=days_off_missing.get(_cycle_start(day, week_start), 0),
        )
        for day, kind in kinds.items()
    )
    return Ledger(record=record, days=days, week_start=week_start)
