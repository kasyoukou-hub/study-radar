"""Export deadlines as an iCalendar (.ics) file for Outlook, Google or phone calendars."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

from . import APP_NAME, __version__
from .models import Snapshot


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _utc(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _fold(line: str) -> list[str]:
    """RFC 5545: lines longer than 75 octets continue on the next line after a space."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > 75:
            out.append(cur.decode("utf-8"))
            cur = b" " + b
        else:
            cur += b
    out.append(cur.decode("utf-8"))
    return out


def render(snap: Snapshot, include_secondary: bool = False, now: int | None = None) -> str:
    now = now or int(time.time())
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:-//{APP_NAME}//{__version__}//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{APP_NAME} deadlines",
    ]
    for t in snap.tasks:
        if not t.due or (t.secondary and not include_secondary):
            continue
        c = snap.course(t.course_id)
        prefix = f"[{c.short}] " if c else ""
        desc = "\n".join(x for x in (c.name if c else "", t.note, t.url) if x)
        status = "" if t.actionable else "（Moodle 显示已无待办）"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{t.id.replace(':', '-')}@{APP_NAME}",
            f"DTSTAMP:{_utc(now)}",
            f"DTSTART:{_utc(t.due)}",
            f"DTEND:{_utc(t.due)}",
            f"SUMMARY:{_esc(prefix + t.title + status)}",
            f"DESCRIPTION:{_esc(desc)}",
        ]
        if t.url:
            lines.append(f"URL:{t.url}")
        if t.actionable:
            lines += [
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                "TRIGGER:-P1D",
                f"DESCRIPTION:{_esc(prefix + t.title)}",
                "END:VALARM",
            ]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    folded = [part for line in lines for part in _fold(line)]
    return "\r\n".join(folded) + "\r\n"


def write(snap: Snapshot, out_dir: Path, include_secondary: bool = False) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "Deadlines.ics"
    path.write_bytes(render(snap, include_secondary).encode("utf-8"))
    return path
