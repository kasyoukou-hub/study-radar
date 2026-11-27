"""Work out which course section is "this week".

LMS "current section" flags are often stale, so in order:
1. a start date written in the section title ("week commencing 23rd November",
   "w/c 23 Nov", "23/11/2026");
2. a week number in the title ("Week 11", "Academic Weeks 13 and 14"), using the
   date of week 1 learned from other sections that have both a number and a date;
3. the LMS's own "current" flag.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta

MONTHS = {
    m: i
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ],
        start=1,
    )
    for m in names
}
WORD_DATE = re.compile(
    r"(?:w\s*/\s*c|week\s+commencing|week\s+beginning|commencing|beginning)\s*:?\s*"
    r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?(?:\s+(\d{4}))?",
    re.I,
)
NUM_DATE = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})\b")
WEEK_RANGE = re.compile(r"\bweeks?\s*(\d{1,2})\s*(?:and|&|-|–|to)\s*(\d{1,2})\b", re.I)
WEEK_ONE = re.compile(r"\bweek\s*(\d{1,2})\b", re.I)


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _with_year(day: int, month: int, today: date) -> date | None:
    """Pick the year that puts the date closest to today."""
    best = None
    for y in (today.year - 1, today.year, today.year + 1):
        try:
            d = date(y, month, day)
        except ValueError:
            continue
        if best is None or abs((d - today).days) < abs((best - today).days):
            best = d
    return best


def start_date(title: str, today: date) -> date | None:
    m = WORD_DATE.search(title)
    if m:
        month = MONTHS.get(m.group(2).lower())
        if month:
            day = int(m.group(1))
            if m.group(3):
                try:
                    return date(int(m.group(3)), month, day)
                except ValueError:
                    return None
            return _with_year(day, month, today)
    m = NUM_DATE.search(title)
    if m:
        d, mo, y = (int(x) for x in m.groups())
        y = y + 2000 if y < 100 else y
        try:
            return date(y, mo, d)  # UK order: day/month/year
        except ValueError:
            return None
    return None


def week_numbers(title: str) -> list[int]:
    m = WEEK_RANGE.search(title)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if 0 < a <= b <= a + 3:
            return list(range(a, b + 1))
    m = WEEK_ONE.search(title)
    return [int(m.group(1))] if m else []


def learn_week_one(all_sections: list[list[dict]], today: date) -> date | None:
    """Monday of teaching week 1, voted from sections that carry a number and a date."""
    votes: Counter = Counter()
    for sections in all_sections:
        for s in sections:
            d = start_date(s.get("title", ""), today)
            nums = week_numbers(s.get("title", ""))
            if d and len(nums) == 1:
                votes[_monday(d) - timedelta(weeks=nums[0] - 1)] += 1
    if not votes:
        return None
    week1, _ = votes.most_common(1)[0]
    return week1


def current_sections(sections: list[dict], today: date, week_one: date | None = None) -> tuple[list[int], str]:
    """Return (section numbers, how it was decided)."""
    dated = [(start_date(s.get("title", ""), today), s) for s in sections]
    dated = [(d, s) for d, s in dated if d]
    if dated:
        this = [s["number"] for d, s in dated if _monday(d) <= today < _monday(d) + timedelta(days=7)]
        if this:
            return this, "标题里的日期"
    if week_one:
        n = (today - week_one).days // 7 + 1
        hits = [s["number"] for s in sections if n in week_numbers(s.get("title", ""))]
        if hits:
            return hits, f"第 {n} 教学周（由其他栏目的日期推算）"
    flagged = [s["number"] for s in sections if s.get("current")]
    if flagged:
        return flagged, "Moodle 标记的当前栏目"
    return [], "无法判断"
