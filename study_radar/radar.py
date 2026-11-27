"""Deadline radar: one self-contained HTML page."""

from __future__ import annotations

import html
import time
from pathlib import Path

from . import APP_NAME, __version__
from .models import Snapshot, Task
from .timefmt import fmt_dt, fmt_left, urgency

LABELS = {
    "overdue": "已过期未完成",
    "critical": "48 小时内",
    "soon": "7 天内",
    "upcoming": "3 周内",
    "later": "更晚",
    "undated": "没有日期（待确认）",
}
CLASH_WINDOW = 72 * 3600  # tasks due within 72 h of each other count as a clash


def open_tasks(snap: Snapshot) -> list[Task]:
    """Tasks the student still has to act on, excluding extension-only deadlines."""
    return [t for t in snap.tasks if t.actionable and not t.secondary]


def code_of(snap: Snapshot, course_id: str) -> str:
    c = snap.course(course_id)
    return c.short if c else ""


def clashes(tasks: list[Task], now: int) -> list[list[Task]]:
    dated = sorted((t for t in tasks if t.due and t.due >= now), key=lambda t: t.due)
    groups: list[list[Task]] = []
    cur: list[Task] = []
    for t in dated:
        if cur and t.due - cur[0].due <= CLASH_WINDOW:
            cur.append(t)
        else:
            if len(cur) >= 2:
                groups.append(cur)
            cur = [t]
    if len(cur) >= 2:
        groups.append(cur)
    # only clashes involving at least two different courses are worth flagging
    return [g for g in groups if len({t.course_id for t in g}) >= 2]


def _e(s) -> str:
    return html.escape(str(s or ""))


def _task_row(t: Task, snap: Snapshot, now: int) -> str:
    code = code_of(snap, t.course_id)
    title = f'<a href="{_e(t.url)}" target="_blank" rel="noopener">{_e(t.title)}</a>' if t.url else _e(t.title)
    due_attr = f' data-due="{t.due}"' if t.due else ""
    return (
        f'<li class="task {urgency(t.due, now)}"{due_attr}>'
        f'<div class="when"><span class="left">{_e(fmt_left(t.due, now))}</span>'
        f'<span class="date">{_e(fmt_dt(t.due))}</span></div>'
        f'<div class="what"><div class="title">{title}</div>'
        f'<div class="meta">{_e(code)} · {_e(t.kind)}{" · " + _e(t.note) if t.note else ""}</div></div></li>'
    )


def render(snap: Snapshot, now: int | None = None) -> str:
    now = now or int(time.time())
    tasks = sorted(open_tasks(snap), key=lambda t: (t.due is None, t.due or 0))
    buckets: dict[str, list[Task]] = {k: [] for k in LABELS}
    for t in tasks:
        buckets[urgency(t.due, now)].append(t)

    upcoming = [t for t in tasks if t.due and t.due >= now]
    top = upcoming[0] if upcoming else None

    parts: list[str] = []
    counts = "".join(
        f'<div class="count {k}"><b>{len(buckets[k])}</b><span>{LABELS[k]}</span></div>'
        for k in ("overdue", "critical", "soon", "upcoming")
    )
    parts.append(f'<section class="counts">{counts}</section>')

    if top:
        c = snap.course(top.course_id)
        parts.append(
            f'<section class="top {urgency(top.due, now)}" data-due="{top.due}">'
            f'<div class="label">最急的一件</div><div class="title">{_e(top.title)}</div>'
            f'<div class="meta">{_e(c.name if c else "")}{" · " + _e(top.note) if top.note else ""}</div>'
            f'<div class="when"><span class="left">{_e(fmt_left(top.due, now))}</span> · {_e(fmt_dt(top.due))}</div></section>'
        )

    groups = clashes(tasks, now)
    if groups:
        items = []
        for g in groups:
            names = "；".join(f"<b>{_e(code_of(snap, t.course_id))}</b> {_e(t.title)}（{_e(fmt_dt(t.due, False))}）" for t in g)
            items.append(f"<li>{names}</li>")
        parts.append(f'<section class="box clash"><h2>撞期提醒（72 小时内多门课到期）</h2><ul>{"".join(items)}</ul></section>')

    # next item per course
    rows = []
    for c in snap.courses:
        nxt = next((t for t in upcoming if t.course_id == c.id), None)
        nxt_txt = (
            f'<span class="{urgency(nxt.due, now)}-text">{_e(fmt_left(nxt.due, now))}</span> {_e(nxt.title)}'
            if nxt
            else '<span class="muted">暂时没有待交的</span>'
        )
        rows.append(f"<tr><td><b>{_e(c.short)}</b><br><span class=\"muted\">{_e(c.name)}</span></td><td>{nxt_txt}</td></tr>")
    parts.append(f'<section class="box"><h2>每门课的下一件</h2><table>{"".join(rows)}</table></section>')

    for k in LABELS:
        if buckets[k]:
            lis = "".join(_task_row(t, snap, now) for t in buckets[k])
            parts.append(f'<section class="box"><h2>{LABELS[k]}</h2><ul class="tasks">{lis}</ul></section>')

    done = [t for t in snap.tasks if not t.actionable and not t.secondary and t.due and t.due >= now - 7 * 86400]
    if done:
        lis = "".join(_task_row(t, snap, now) for t in sorted(done, key=lambda t: t.due))
        parts.append(
            '<section class="box done"><h2>Moodle 显示已无待办（多半已提交，请自己核对）</h2>'
            f'<ul class="tasks">{lis}</ul></section>'
        )

    extra = [t for t in snap.tasks if t.secondary and t.due and t.due >= now]
    if extra:
        lis = "".join(_task_row(t, snap, now) for t in sorted(extra, key=lambda t: t.due))
        parts.append(
            '<details class="box"><summary><b>EC / 延期截止日期</b>（只适用于获批 Extenuating Circumstances 或迟交的同学，'
            f'{len(extra)} 项）</summary><ul class="tasks">{lis}</ul></details>'
        )

    if snap.warnings:
        w = "".join(f"<li>{_e(x)}</li>" for x in snap.warnings)
        parts.append(f'<section class="box warn"><h2>采集时的提示</h2><ul>{w}</ul></section>')

    body = "\n".join(parts)
    return TEMPLATE.format(
        body=body,
        generated=_e(fmt_dt(now)),
        fetched=_e(fmt_dt(snap.fetched_at)),
        base=_e(snap.base_url),
        app=_e(APP_NAME),
        version=_e(__version__),
    )


def write(snap: Snapshot, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "Deadline雷达.html"
    path.write_text(render(snap), encoding="utf-8")
    return path


TEMPLATE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Deadline 雷达</title>
<style>
:root {{ --bg:#f6f7f9; --card:#fff; --text:#1d2330; --muted:#6b7280; --line:#e5e7eb;
  --overdue:#7f1d1d; --critical:#dc2626; --soon:#ea580c; --upcoming:#2563eb; --later:#64748b; --undated:#a16207; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#111418; --card:#1a1f26; --text:#e5e7eb; --muted:#9ca3af; --line:#2a313b; }} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; font:15px/1.55 "Segoe UI","Microsoft YaHei",system-ui,sans-serif; background:var(--bg); color:var(--text); }}
main {{ max-width:880px; margin:0 auto; padding:28px 18px 60px; }}
h1 {{ font-size:24px; margin:0 0 4px; }}
h2 {{ font-size:16px; margin:0 0 12px; }}
.sub, .muted {{ color:var(--muted); }}
.sub {{ font-size:13px; margin-bottom:20px; }}
a {{ color:inherit; }}
.counts {{ display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin-bottom:14px; }}
.count {{ background:var(--card); border-radius:10px; padding:12px; border-top:4px solid var(--later); }}
.count b {{ display:block; font-size:26px; }} .count span {{ font-size:13px; color:var(--muted); }}
.count.overdue {{ border-color:var(--overdue); }} .count.critical {{ border-color:var(--critical); }}
.count.soon {{ border-color:var(--soon); }} .count.upcoming {{ border-color:var(--upcoming); }}
.box, .top {{ background:var(--card); border-radius:10px; padding:16px 18px; margin-bottom:14px; }}
.top {{ border-left:6px solid var(--later); }}
.top .label {{ font-size:12px; color:var(--muted); }} .top .title {{ font-size:19px; font-weight:600; }}
.top .when {{ margin-top:6px; }} .top .left {{ font-weight:700; }}
.clash {{ border-left:6px solid var(--soon); }} .done .task {{ opacity:.6; }} summary {{ cursor:pointer; }} .warn {{ border-left:6px solid var(--undated); }}
table {{ width:100%; border-collapse:collapse; }} td {{ padding:8px 6px; border-top:1px solid var(--line); vertical-align:top; }}
td:first-child {{ width:42%; }}
ul.tasks {{ list-style:none; margin:0; padding:0; }}
.task {{ display:flex; gap:14px; padding:10px 0 10px 12px; border-top:1px solid var(--line); border-left:4px solid var(--later); }}
.task .when {{ min-width:150px; }} .task .left {{ display:block; font-weight:700; }} .task .date {{ font-size:13px; color:var(--muted); }}
.task .meta, .top .meta {{ font-size:13px; color:var(--muted); }}
.overdue {{ border-left-color:var(--overdue)!important; }} .critical {{ border-left-color:var(--critical)!important; }}
.soon {{ border-left-color:var(--soon)!important; }} .upcoming {{ border-left-color:var(--upcoming)!important; }}
.undated {{ border-left-color:var(--undated)!important; }}
.overdue-text {{ color:var(--overdue); font-weight:700; }} .critical-text {{ color:var(--critical); font-weight:700; }}
.soon-text {{ color:var(--soon); font-weight:700; }} .upcoming-text {{ color:var(--upcoming); font-weight:700; }}
footer {{ font-size:12px; color:var(--muted); margin-top:24px; }}
@media (max-width:600px) {{ .counts {{ grid-template-columns:repeat(2,1fr); }} .task {{ flex-direction:column; gap:2px; }} }}
</style></head><body><main>
<h1>Deadline 雷达</h1>
<div class="sub">数据采集于 {fetched} · 页面生成于 {generated} · 倒计时按你打开页面的时间实时计算</div>
{body}
<footer>{app} {version} · 数据来自 {base}。以 Moodle 上的作业页为准；Moodle 不显示的截止日期（例如只写在课程手册里的）这里也看不到。</footer>
</main>
<script>
(function(){{
  function left(due){{
    var d = due - Math.floor(Date.now()/1000), a = Math.abs(d);
    if (d < 0) return a < 3600 ? '已过 '+Math.floor(a/60)+' 分钟' : a < 86400 ? '已过 '+Math.floor(a/3600)+' 小时' : '已过 '+Math.floor(a/86400)+' 天';
    if (d < 3600) return '还剩 '+Math.max(1,Math.floor(d/60))+' 分钟';
    if (d < 172800) return '还剩 '+Math.floor(d/3600)+' 小时';
    return '还剩 '+Math.floor(d/86400)+' 天';
  }}
  function tick(){{
    document.querySelectorAll('[data-due]').forEach(function(el){{
      var s = el.querySelector('.left'); if (s) s.textContent = left(+el.getAttribute('data-due'));
    }});
  }}
  tick(); setInterval(tick, 60000);
}})();
</script>
</body></html>
"""
