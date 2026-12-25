"""Compare the app with tools/oracle.py on generated rosters and list every difference.

Run: uv run python tools/oracle_diff.py [number of random rosters, 6000 by default] [seed]

Each difference is put in a class: the rule, and which side finds more. A class that rests on a declared reading of
the law is listed in READINGS with the reason, and is reported apart from the rest. The exit code is 1 when a
difference is left that no reading explains.
"""

import random
import sys
import time as clock
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from fractions import Fraction as F
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

import oracle  # noqa: E402

from labor_radar.engine import assess  # noqa: E402
from labor_radar.intake import IntakeError, parse_record  # noqa: E402
from labor_radar.rules.core import Verdict  # noqa: E402

READINGS: dict[str, str] = {
    "total owed: app less": "wages are paid in whole dollars, so the app does not count a gap under 1 dollar",
    "30-minute break: law says violated, app asks a human":
        "some break was recorded, but under 30 minutes; the app asks, since the record may have left a break out",
    "possible regular leave amount, every day worked over the new year":
        "nobody can tell which day was the regular leave day; each side names one, at the wage of a different year",
}


def roster(shifts, start, end, *, wage=200, slips=None, **job) -> dict:
    return {
        "worker": {"name": "甲"}, "employer": {"name": "乙"},
        "employment": {
            "pay_basis": "hourly", "agreed_wage": wage, "relationship": "employee", "domestic_worker": False,
            "shift_system": "rotating", "special_hours_arrangement": "no", "responsibility_system": "no",
            "overtime_consent": "no", "week_starts_on": "monday",
        } | job,
        "period": {"start": str(start), "end": str(end)},
        "shifts": [{"date": str(d), "start": s, "end": e, "break_minutes": b} for d, s, e, b in shifts],
        "payslips": [{"period": {"start": str(a), "end": str(b)}, "gross_pay": p} for a, b, p in slips or []],
    }


def days(start: date, count: int) -> list[date]:
    return [start + timedelta(days=i) for i in range(count)]


def _clock(minutes: int) -> str:
    return f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"


def _shift(day: date, start: int, worked: int, rest: int):
    return day, _clock(start), _clock(start + worked + rest), rest


def month_span(rng: random.Random) -> tuple[date, date]:
    first = date(2026, rng.randint(1, 12), 1) if rng.random() < 0.85 else date(2027, 1, 1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return first, last


def random_roster(rng: random.Random) -> dict:
    monthly = rng.random() < 0.35
    if monthly:
        start, end = month_span(rng)
        if rng.random() < 0.15 and end < date(2026, 11, 1):
            end = (end + timedelta(days=62)).replace(day=1) - timedelta(days=1)
    else:
        start = date(2026, 1, 1) + timedelta(days=rng.randrange(0, 380))
        end = min(start + timedelta(days=rng.choice((6, 6, 13, 13, 27, 30, 41))), date(2027, 1, 31))
    style = rng.choice(("day", "day", "evening", "night", "mixed", "split"))
    workdays = rng.choice((3, 4, 5, 5, 6, 6, 7))
    usual = rng.choice((3 * 60, 4 * 60, 5 * 60, 6 * 60, 7 * 60, 8 * 60, 8 * 60, 8 * 60))
    shifts, busy = [], None
    for day in days(start, (end - start).days + 1):
        if rng.random() > workdays / 7:
            continue
        worked = usual if rng.random() < 0.5 else rng.choice(
            (60, 90, 120, 121, 180, 240, 241, 300, 420, 450, 480, 481, 510, 540, 600, 601, 630, 660, 720, 721, 780))
        rest = rng.choice((0, 0, 0, 15, 30, 30, 60, 60, 90))
        begin = {"day": rng.randrange(6 * 60, 11 * 60, 30), "evening": rng.randrange(14 * 60, 19 * 60, 30),
                 "night": rng.randrange(20 * 60, 24 * 60, 30), "split": 9 * 60,
                 "mixed": rng.randrange(0, 24 * 60, 30)}[style]
        parts = [(begin, worked, rest)]
        if style == "split" and worked <= 480:
            parts = [(begin, worked // 2, 0), (begin + worked // 2 + rng.choice((60, 120, 180)), worked - worked // 2, 0)]
        for begin, worked, rest in parts:
            if not worked or worked + rest >= 24 * 60:
                continue
            opens = datetime.combine(day, datetime.min.time()) + timedelta(minutes=begin)
            if busy and opens < busy:
                continue
            busy = opens + timedelta(minutes=worked + rest)
            shifts.append(_shift(day, begin, worked, rest))
    if monthly:
        wage = rng.choice((14000, 20000, 25000, 28000, 28590, 29500, 30000, 30900, 36000, 42000, 45800))
        job = {"pay_basis": "monthly",
               "agreed_monthly_hours": rng.choice((None, None, 174, 174, 168, 160, 120, 80))}
    else:
        wage = rng.choice((150, 183, 185, 190, 196, 198, 200, 204, 205, 220, 250.5))
        job = {}
    raw = roster(shifts, start, end, wage=wage, **job,
                 week_starts_on=rng.choice((*oracle.WEEKDAYS, "unknown", "unknown", "unknown")),
                 overtime_consent=rng.choice(("yes", "no", "unknown")),
                 shift_system=rng.choice(("rotating", "rotating", "flexible", "fixed", "unknown")))
    if rng.random() < 0.4:
        due = oracle.judge(raw)
        paid = rng.choice((due.flat, due.entitled, due.entitled - 1, due.entitled + 500, due.flat - 300, F(0)))
        raw["payslips"] = [{"period": raw["period"], "gross_pay": round(float(max(F(0), paid)), 2)}]
    return raw


def boundary_rosters():
    """(name, roster). The cases named in the brief, one by one."""
    monday = date(2026, 11, 9)
    week = days(monday, 7)
    for worked in (239, 240, 241, 479, 480, 481, 599, 600, 601, 719, 720, 721):
        for rest in (0, 29, 30, 59, 60):
            yield f"one shift of {worked} min, break {rest}", roster([_shift(monday, 8 * 60, worked, rest)], monday, week[6])
    for sixth in (30, 60, 119, 120, 121, 180, 240, 479, 480, 481, 600, 720):
        for basis in ({}, {"pay_basis": "monthly", "wage": 36000, "agreed_monthly_hours": 174},
                      {"pay_basis": "monthly", "wage": 28590, "agreed_monthly_hours": 160}):
            span = (monday, week[6]) if not basis else (date(2026, 11, 1), date(2026, 11, 30))
            yield f"short rest-day shift {sixth} min", roster(
                [_shift(d, 9 * 60, 480, 60) for d in week[:5]] + [_shift(week[5], 9 * 60, sixth, 0)], *span, **basis)
    for start in (*oracle.WEEKDAYS, "unknown"):
        for run in range(5, 15):
            yield f"{run} days in a row, cycle from {start}", roster(
                [_shift(d, 9 * 60, 240, 0) for d in days(monday, run)], monday, monday + timedelta(days=20),
                week_starts_on=start)
        yield f"New Year week, cycle from {start}", roster(
            [_shift(d, 9 * 60, 300 + 10 * i, 0) for i, d in enumerate(days(date(2026, 12, 28), 7))],
            date(2026, 12, 21), date(2027, 1, 10), wage=196, week_starts_on=start)
    for hours in ((22, 480), (23, 420), (20, 600), (18, 480), (16, 480)):
        for wage in (196, 200, 205, 210):
            for day in (date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 1), date(2026, 10, 9), date(2026, 10, 10)):
                yield f"overnight from {hours[0]}:00 on {day}", roster(
                    [_shift(day, hours[0] * 60, hours[1], 0)], day - timedelta(days=3), day + timedelta(days=3), wage=wage)
    for holiday in sorted(h for h in oracle.HOLIDAYS if date(2026, 1, 1) <= h <= date(2027, 1, 1)):
        first = holiday - timedelta(days=holiday.weekday())
        for count in (1, 5, 6, 7):
            worked = [d for d in days(first, 7) if d == holiday or (d - first).days < count]
            for start in ("monday", "unknown"):
                yield f"holiday {holiday}, {len(worked)} days worked", roster(
                    [_shift(d, 9 * 60, 480 if d != holiday else 300, 0) for d in worked if d.year > 2025],
                    max(first, date(2026, 1, 1)), first + timedelta(days=6), week_starts_on=start)
    # (agreed hours a month, salary) on each side of the full and of the proportional monthly minimum wage.
    agreed = ((174, 28000), (174, 29500), (174, 36000), (None, 14000), (None, 28000), (None, 28590),
              (168, 28000), (168, 28590), (80, 13000), (80, 14000))
    for year, month in ((2026, 1), (2026, 5), (2026, 8), (2026, 11), (2027, 1)):
        first = date(year, month, 1)
        last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        for off, worked in (((5, 6), 480), ((5, 6), 600), ((6,), 480), ((6,), 600), ((), 480), ((), 600),
                            ((4, 5, 6), 480), ((5, 6), 240)):
            for hours, wage in agreed:
                yield f"{year}-{month:02d} monthly, off on {off}", roster(
                    [_shift(d, 9 * 60, worked, 60) for d in days(first, last.day) if d.weekday() not in off],
                    first, last, wage=wage, pay_basis="monthly", agreed_monthly_hours=hours, overtime_consent="yes")
    for gap in (8 * 60 - 1, 8 * 60, 11 * 60 - 1, 11 * 60, 11 * 60 + 1):
        yield f"gap of {gap} min", roster(
            [_shift(monday, 14 * 60, 480, 0), _shift(week[1], (22 * 60 + gap) % (24 * 60), 240, 0)], monday, week[6])
    split = [part for d in week[:4] for part in (_shift(d, 6 * 60, 240, 0), _shift(d, 17 * 60, 240, 0))]
    yield "same two parts every day", roster(split, monday, week[6])
    yield "two shifts in one day, 14 hours", roster(
        [_shift(monday, 6 * 60, 420, 0), _shift(monday, 15 * 60, 420, 0)], monday, week[6])
    yield "one shift only", roster([_shift(monday, 9 * 60, 180, 0)], monday, monday)
    yield "no shift at all", roster([], monday, week[6])


def app_view(raw: dict) -> dict:
    result = assess(parse_record(raw))
    amounts: dict[str, F] = defaultdict(F)
    for finding in result.claim.components:
        amounts[finding.rule_id] += finding.amount
    possible: dict[str, F] = defaultdict(F)
    for finding in result.claim.possible:
        possible[finding.rule_id] += finding.amount
    verdicts = defaultdict(set)
    for r in result.results:
        for f in r.findings:
            verdicts[r.rule.id].add(f.verdict)
    return {"amounts": amounts, "possible": possible, "verdicts": verdicts, "shortfall": result.claim.shortfall,
            "variants": {(r.rule.id, f.variant) for r in result.results for f in r.findings}}


def _compare(kind: str, app, law):
    if app != law:
        yield f"{kind}: app {'more' if app > law else 'less'}", f"app {float(app):.2f}, law {float(law):.2f}"


def _verdict(kind: str, said: set, violated: bool):
    if violated and Verdict.VIOLATION not in said:
        yield f"{kind}: law says violated, app {'asks a human' if Verdict.NEEDS_HUMAN in said else 'says nothing'}", ""
    if not violated and Verdict.VIOLATION in said:
        yield f"{kind}: app says violated, law does not", ""


def differences(raw: dict):
    app, law = app_view(raw), oracle.judge(raw)
    facts = law.facts
    job = raw["employment"]
    yield from _compare("minimum wage amount", app["amounts"]["minimum_wage"], law.minimum)
    yield from _compare("possible minimum wage amount", app["possible"].pop("minimum_wage", F(0)), law.possible_minimum)
    yield from _compare("overtime amount", app["amounts"]["overtime_pay"], law.overtime)
    yield from _compare("rest day amount", app["amounts"]["rest_day_pay"], law.rest)
    yield from _compare("holiday amount", app["amounts"]["holiday_pay"], law.holiday)
    owed = oracle.owed(raw, law)
    if app["shortfall"] != owed and not (app["shortfall"] == 0 and owed < 1):
        yield "total owed: app differs by a dollar or more", f"app {float(app['shortfall']):.2f}, law {float(owed):.2f}"
    else:
        yield from _compare("total owed", app["shortfall"], owed)
    period = raw["period"]
    if app["possible"]["regular_leave"] != law.leave and period["start"][:4] != period["end"][:4]:
        yield ("possible regular leave amount, every day worked over the new year",
               f"app {float(app['possible']['regular_leave']):.2f}, law {float(law.leave):.2f}")
        app["possible"]["regular_leave"] = law.leave
    yield from _compare("possible extra", sum(app["possible"].values(), F(0)), law.possible - law.possible_minimum)
    if facts["holiday_across_midnight"] and Verdict.NEEDS_HUMAN not in app["verdicts"]["holiday_pay"]:
        yield "overnight shift into or out of a holiday: app says nothing", ""
    yield from _compare("regular leave possible amount", app["possible"]["regular_leave"], law.leave)
    said = app["verdicts"]
    yield from _verdict("12 hours a day", said["daily_hours_cap"], facts["over_12"])
    yield from _verdict("seven days in a row", said["regular_leave"], facts["seven_in_a_row"])
    if facts["cycle_without_leave"] and Verdict.VIOLATION not in said["regular_leave"]:
        yield "a cycle without a regular leave day: app says nothing", ""
    capped = facts["over_54"] or (facts["over_46"] and job["overtime_consent"] == "no")
    yield from _verdict("monthly overtime cap", said["monthly_overtime_cap"], capped)
    if facts["over_46"] and not said["monthly_overtime_cap"]:
        yield "monthly overtime cap: over 46 hours, app says nothing", ""
    if facts["over_138"] and job["overtime_consent"] != "no" and not said["quarterly_overtime_cap"]:
        yield "three-month cap: over 138 hours, app says nothing", ""
    if job["shift_system"] == "rotating":
        yield from _verdict("11 hours between shifts", said["shift_rest"], facts["under_11"])
    if job["shift_system"] in ("fixed", "flexible"):
        yield from _verdict("30-minute break", said["rest_break"], facts["no_break"] or facts["break_too_short"])


def main() -> int:
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 6000
    rng = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 20261223)
    began, seen, refused = clock.perf_counter(), 0, 0
    classes: Counter[str] = Counter()
    examples: dict[str, list] = defaultdict(list)

    def cases():
        yield from boundary_rosters()
        for n in range(count):
            yield f"random {n}", random_roster(rng)

    for name, raw in cases():
        try:
            found = list(differences(raw))
        except IntakeError as error:
            refused += 1
            if refused <= 3:
                print("refused by the intake:", name, error)
            continue
        seen += 1
        for kind, detail in found:
            classes[kind] += 1
            examples[kind].append((len(raw["shifts"]), name, detail, raw))
    print(f"{seen} rosters compared, {refused} refused, {clock.perf_counter() - began:.1f} s")
    open_classes = 0
    for kind, number in classes.most_common():
        reading = READINGS.get(kind)
        open_classes += reading is None
        print(f"\n{number:6d}  {kind}" + (f"\n        reading: {reading}" if reading else ""))
        for _, name, detail, raw in sorted(examples[kind], key=lambda e: e[0])[:2]:
            job = raw["employment"]
            print(f"        {name}; {job['pay_basis']} {job['agreed_wage']}, "
                  f"agreed hours {job.get('agreed_monthly_hours')}, cycle {job['week_starts_on']}, "
                  f"{job['shift_system']}, consent {job['overtime_consent']}; {detail}")
            for s in raw["shifts"][:9]:
                print(f"          {s['date']} {date.fromisoformat(s['date']):%a} {s['start']}-{s['end']} break {s['break_minutes']}")
    print("\nno unexplained difference" if not open_classes else f"\n{open_classes} classes of difference without a reading")
    return 1 if open_classes else 0


if __name__ == "__main__":
    raise SystemExit(main())
