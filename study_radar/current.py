"""Keep only this academic year's course content.

Courses are often copied from earlier years, and old sections stay behind: some still
visible (a "Week 6 - 24/02/2020" section next to this year's Week 6), others hidden
from students but with files left "available but not shown on the course page". Two
rules leave these out:

1. A section whose title carries a full date (with the year) from before the start of
   the course's academic year is old, and so is everything in it.
2. Files outside the sections students can see (Material.hidden) are not part of the
   course page and are left out.

Left-out materials are recorded in Snapshot.excluded so their earlier downloads can
be removed (see download.remove_excluded).
"""

from __future__ import annotations

import re
from datetime import date, datetime

from .models import Course, Snapshot
from .weeks import MONTHS, NUM_DATE

ACADEMIC_YEAR = re.compile(r"\b(20\d\d)\s*[/_-]\s*(\d\d)\b")
WORD_DATE_WITH_YEAR = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})\b")


def academic_year_start(course: Course, now: date) -> date:
    """1 August of the year in "2026/27" in the course name or code; without one,
    a year before today, so only clearly old sections are left out."""
    m = ACADEMIC_YEAR.search(f"{course.name} {course.code}")
    if m and int(m.group(2)) == (int(m.group(1)) + 1) % 100:
        return date(int(m.group(1)), 8, 1)
    try:
        return now.replace(year=now.year - 1)
    except ValueError:  # 29 February
        return now.replace(year=now.year - 1, day=28)


def dated_years(title: str) -> list[date]:
    """Full dates (day, month and year all written) in a section title."""
    out = []
    for m in NUM_DATE.finditer(title):
        d, mo, y = (int(x) for x in m.groups())
        y = y + 2000 if y < 100 else y
        try:
            out.append(date(y, mo, d))  # UK order: day/month/year
        except ValueError:
            pass
    for m in WORD_DATE_WITH_YEAR.finditer(title):
        mo = MONTHS.get(m.group(2).lower())
        if mo:
            try:
                out.append(date(int(m.group(3)), mo, int(m.group(1))))
            except ValueError:
                pass
    return out


def is_old_section(title: str, start: date) -> bool:
    dates = dated_years(title)
    return bool(dates) and max(dates) < start


def keep_current(snap: Snapshot) -> Snapshot:
    """Drop old sections and the materials in them, and materials not on the course page."""
    now = datetime.fromtimestamp(snap.fetched_at).date() if snap.fetched_at else date.today()
    old: dict[str, set] = {}
    for c in snap.courses:
        start = academic_year_start(c, now)
        old[c.id] = {s.get("number") for s in c.sections if is_old_section(s.get("title") or "", start)}
        c.sections = [s for s in c.sections if s.get("number") not in old[c.id]]
    keep, excluded = [], set(snap.excluded)
    for m in snap.materials:
        if m.hidden or (m.section_number is not None and m.section_number in old.get(m.course_id, set())):
            excluded.add(m.id)
        else:
            keep.append(m)
    snap.materials = keep
    snap.excluded = sorted(excluded)
    return snap
