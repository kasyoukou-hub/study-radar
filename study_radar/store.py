"""Snapshot storage and the "what changed since last sync" diff."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .config import data_dir
from .models import Announcement, Material, Snapshot, Task


def _path(name: str):
    return data_dir() / name


def save_snapshot(snap: Snapshot) -> None:
    d = data_dir()
    d.mkdir(parents=True, exist_ok=True)
    cur = _path("snapshot.json")
    if cur.exists():
        cur.replace(_path("snapshot.prev.json"))
    cur.write_text(json.dumps(snap.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")


def load_snapshot(previous: bool = False) -> Snapshot | None:
    p = _path("snapshot.prev.json" if previous else "snapshot.json")
    if not p.exists():
        return None
    return Snapshot.from_dict(json.loads(p.read_text(encoding="utf-8")))


def load_manifest() -> dict:
    p = _path("downloads.json")
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save_manifest(manifest: dict) -> None:
    d = data_dir()
    d.mkdir(parents=True, exist_ok=True)
    _path("downloads.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")


@dataclass
class Changes:
    first_run: bool = False
    new_tasks: list[Task] = field(default_factory=list)
    moved_tasks: list[tuple[Task, int | None]] = field(default_factory=list)  # (task, old due)
    gone_tasks: list[Task] = field(default_factory=list)
    new_announcements: list[Announcement] = field(default_factory=list)
    new_materials: list[Material] = field(default_factory=list)

    def empty(self) -> bool:
        return not (self.new_tasks or self.moved_tasks or self.gone_tasks or self.new_announcements or self.new_materials)


def diff(prev: Snapshot | None, cur: Snapshot) -> Changes:
    if prev is None:
        return Changes(first_run=True)
    ch = Changes()
    old_tasks = {t.id: t for t in prev.tasks}
    cur_ids = set()
    for t in cur.tasks:
        cur_ids.add(t.id)
        o = old_tasks.get(t.id)
        if o is None:
            ch.new_tasks.append(t)
        elif o.due != t.due:
            ch.moved_tasks.append((t, o.due))
    # A task vanishing usually means it was submitted (Moodle drops completed actions).
    ch.gone_tasks = [t for tid, t in old_tasks.items() if tid not in cur_ids and t.due and t.due > prev.fetched_at]
    old_ann = {a.id for a in prev.announcements}
    ch.new_announcements = [a for a in cur.announcements if a.id not in old_ann]
    prev_courses = {m.course_id for m in prev.materials}
    old_mat = {m.id for m in prev.materials}
    # Ignore materials of courses that had no material list last time (e.g. newly enrolled).
    ch.new_materials = [m for m in cur.materials if m.id not in old_mat and m.course_id in prev_courses]
    return ch
