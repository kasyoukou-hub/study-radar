"""This week's list (Markdown): what is due, what was announced, what changed."""

from __future__ import annotations

import os
import re
import time
from datetime import date
from pathlib import Path

from . import APP_NAME, __version__
from .models import Snapshot, Task
from .radar import code_of, open_tasks
from .store import Changes
from .timefmt import WEEKDAYS, fmt_dt, fmt_left, local, week_bounds
from .weeks import current_sections, learn_week_one


def _excerpt(body: str, limit: int = 160) -> str:
    text = " ".join(body.split())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _link(title: str, url: str) -> str:
    title = title.replace("[", "(").replace("]", ")")
    return f"[{title}]({url})" if url else title


def _file_link(path: Path, out_dir: Path) -> str:
    """Markdown link to a local file: relative to the list when it sits under the output
    folder, otherwise a file:// link."""
    name = path.name.replace("[", "(").replace("]", ")")
    try:
        target = path.relative_to(out_dir).as_posix()
    except ValueError:
        target = path.resolve().as_uri()
    return f"[{name}](<{target}>)"


def _plain(text: str) -> str:
    return re.sub(r"\W+", "", text.lower())


def this_week_materials(snap: Snapshot, out_dir: Path, manifest: dict, today: date) -> list[str]:
    """Lines listing each course's materials for the current week, linked to the local copies."""
    out: list[str] = []
    week_one = learn_week_one([c.sections for c in snap.courses], today)
    for c in snap.courses:
        numbers, _how = current_sections(c.sections, today, week_one)
        if not numbers:
            continue
        titles = {s["number"]: s["title"] for s in c.sections}
        items = [m for m in snap.materials if m.course_id == c.id and m.section_number in numbers]
        if not items:
            continue
        out.append(f"**{code_of(snap, c.id)}** {'、'.join(titles.get(n, '') for n in numbers)}")
        missing = 0
        for m in items:
            entry = manifest.get(m.id) or {}
            files = [Path(entry.get("dir", "")) / f for f in entry.get("files", [])]
            files = [p for p in files if os.path.exists(p)]
            if files:
                links = "，".join(_file_link(p, out_dir) for p in files)
                same = len(files) == 1 and _plain(files[0].stem) == _plain(m.title)
                out.append(f"- {links}" if same else f"- {m.title}：{links}")
            elif m.downloadable:
                missing += 1
                out.append(f"- {_link(m.title, m.url)}（还没下载）")
            else:
                out.append(f"- {_link(m.title, m.url)}")
        if missing:
            out.append(f"  有 {missing} 项还没下载：运行 sr.py download。")
        out.append("")
    return out


def _task_line(t: Task, snap: Snapshot, now: int) -> str:
    line = f"- **{code_of(snap, t.course_id)}** {_link(t.title, t.url)} — {fmt_dt(t.due)}（{fmt_left(t.due, now)}）"
    return line + (f"<br>\n  {t.note}" if t.note else "")


def render(snap: Snapshot, changes: Changes | None = None, now: int | None = None, out_dir: Path | None = None) -> str:
    now = now or int(time.time())
    start, end = week_bounds(now)
    next_end = end + 7 * 86400
    tasks = open_tasks(snap)
    overdue = [t for t in tasks if t.due and t.due < now]
    this_week = [t for t in tasks if t.due and now <= t.due < end]
    next_week = [t for t in tasks if t.due and end <= t.due < next_end]
    undated = [t for t in tasks if not t.due]

    s, e = local(start), local(end - 1)
    out = [f"# 本周清单（{s.month}月{s.day}日 – {e.month}月{e.day}日）", ""]
    out.append(f"数据采集于 {fmt_dt(snap.fetched_at)}。以 Moodle 页面为准。")
    out.append("")

    summary = f"本周还有 {len(this_week)} 项要交，下周 {len(next_week)} 项"
    if overdue:
        summary += f"，另有 {len(overdue)} 项已过截止日期但 Moodle 仍显示未完成"
    out += [f"**概况：**{summary}。", ""]

    if overdue:
        out += ["## 已过期、仍显示未完成", ""]
        out += [_task_line(t, snap, now) for t in sorted(overdue, key=lambda t: t.due)]
        out += ["", "这些可能已经交了但 Moodle 没更新，也可能真的漏了，请打开链接核对。", ""]

    out += ["## 本周要交", ""]
    if this_week:
        by_day: dict[int, list[Task]] = {}
        for t in sorted(this_week, key=lambda t: t.due):
            by_day.setdefault(local(t.due).weekday(), []).append(t)
        for wd, items in by_day.items():
            d = local(items[0].due)
            out.append(f"### {WEEKDAYS[wd]} {d.month}月{d.day}日")
            out += [_task_line(t, snap, now) for t in items]
            out.append("")
    else:
        out += ["本周没有到期的作业。", ""]

    done_week = [t for t in snap.tasks if not t.actionable and not t.secondary and t.due and start <= t.due < end]
    if done_week:
        out += ["## 本周到期、Moodle 显示已无待办", ""]
        out += [_task_line(t, snap, now) for t in sorted(done_week, key=lambda t: t.due)]
        out += ["", "通常表示已经提交；Turnitin 作业请以提交回执为准。", ""]

    out += ["## 下周预告", ""]
    out += [_task_line(t, snap, now) for t in sorted(next_week, key=lambda t: t.due)] or ["下周没有到期的作业。"]
    out.append("")

    later = [t for t in tasks if t.due and next_end <= t.due < now + 21 * 86400]
    if later:
        out += ["## 3 周内", ""]
        out += [_task_line(t, snap, now) for t in sorted(later, key=lambda t: t.due)]
        out.append("")

    if out_dir is not None:
        from .store import load_manifest

        lines = this_week_materials(snap, out_dir, load_manifest(), local(now).date())
        if lines:
            out += ["## 本周课件", ""] + lines

    recent = sorted(
        (a for a in snap.announcements if a.posted and a.posted >= now - 7 * 86400),
        key=lambda a: a.posted,
        reverse=True,
    )
    out += ["## 最近 7 天的公告", ""]
    if recent:
        for a in recent:
            out.append(f"- **{code_of(snap, a.course_id)}** {_link(a.title, a.url)} — {a.author}，{fmt_dt(a.posted)}")
            if a.body:
                out.append(f"  > {_excerpt(a.body)}")
    else:
        latest = max((a for a in snap.announcements if a.posted), key=lambda a: a.posted, default=None)
        out.append("最近 7 天没有新公告。")
        if latest:
            out.append(
                f"最近的一条：**{code_of(snap, latest.course_id)}** {_link(latest.title, latest.url)}（{fmt_dt(latest.posted)}）"
            )
    out.append("")

    if changes is not None:
        out += ["## 和上次同步相比", ""]
        if changes.first_run:
            out.append("这是第一次同步，下次开始会列出新增和改动。")
        elif changes.empty():
            out.append("没有变化。")
        else:
            for t in changes.new_tasks:
                out.append(f"- 新增截止：**{code_of(snap, t.course_id)}** {_link(t.title, t.url)} — {fmt_dt(t.due)}")
            for t, old in changes.moved_tasks:
                out.append(f"- 截止时间改了：**{code_of(snap, t.course_id)}** {t.title}：{fmt_dt(old)} → {fmt_dt(t.due)}")
            for t in changes.gone_tasks:
                out.append(f"- 不再显示为待办（多半已提交）：**{code_of(snap, t.course_id)}** {t.title}")
            for a in changes.new_announcements:
                out.append(f"- 新公告：**{code_of(snap, a.course_id)}** {_link(a.title, a.url)}")
            for m in changes.new_materials:
                out.append(f"- 新课件：**{code_of(snap, m.course_id)}** {_link(m.title, m.url)}（{m.section}）")
        out.append("")

    if undated:
        out += ["## 待确认（没有截止日期）", ""]
        out += [f"- **{code_of(snap, t.course_id)}** {_link(t.title, t.url)}" for t in undated]
        out.append("")

    secondary = [t for t in snap.tasks if t.secondary and t.due and now <= t.due < next_end]
    if secondary:
        out += ["## EC / 延期截止（只适用于获批延期的同学）", ""]
        out += [_task_line(t, snap, now) for t in sorted(secondary, key=lambda t: t.due)]
        out.append("")

    if snap.warnings:
        out += ["## 采集时的提示", ""] + [f"- {w}" for w in snap.warnings] + [""]

    out.append(f"<sub>{APP_NAME} {__version__}</sub>")
    return "\n".join(out) + "\n"


def write(snap: Snapshot, out_dir: Path, changes: Changes | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "本周清单.md"
    path.write_text(render(snap, changes, out_dir=out_dir), encoding="utf-8")
    return path
