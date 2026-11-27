"""This week's materials for one course, as input for a study page the assistant writes."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from .config import Config
from .courses import materials_dir
from .models import Course, Snapshot
from .naming import long_path, safe_name
from .store import load_manifest
from .weeks import current_sections, learn_week_one

STUDY_DIR = "学习页"


def find_course(snap: Snapshot, query: str) -> Course | None:
    q = query.lower().strip()
    hits = [c for c in snap.courses if q in (c.code + " " + c.name).lower()]
    return hits[0] if len(hits) == 1 else None


def plan(snap: Snapshot, cfg: Config, course: Course, section: int | None = None, today: date | None = None) -> dict:
    today = today or date.today()
    if section is not None:
        numbers, how = [section], "手动指定"
    else:
        week_one = learn_week_one([c.sections for c in snap.courses], today)
        numbers, how = current_sections(course.sections, today, week_one)
    titles = {s["number"]: s["title"] for s in course.sections}
    manifest = load_manifest()
    items = []
    for m in snap.materials:
        if m.course_id != course.id or m.section_number not in numbers:
            continue
        entry = manifest.get(m.id) or {}
        files = []
        for f in entry.get("files", []):
            p = Path(entry.get("dir", "")) / f
            if os.path.exists(long_path(p)):
                files.append(str(p))
        items.append({"title": m.title, "kind": m.kind, "url": m.url, "files": files, "downloaded": bool(files) or not m.downloadable})
    label = "、".join(titles.get(n, str(n)) for n in numbers) or "（未找到本周栏目）"
    out_name = safe_name(f"{course.short} {titles.get(numbers[0], '') if numbers else ''}".strip(), course.short)[:120]
    folder, _ = materials_dir(cfg, course)
    return {
        "course": course.name,
        "short": course.short,
        "sections": numbers,
        "section_titles": label,
        "how": how,
        "items": items,
        "materials_folder": str(folder),
        "study_page": str(cfg.output / STUDY_DIR / f"{out_name}.md"),
    }
