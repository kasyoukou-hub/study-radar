"""Download course materials keeping original file names.

Each course's files go to the folder chosen in courses.materials_dir(). When that
folder changes (for example after setting a course root), `relocate` moves files
downloaded earlier instead of downloading them again.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from .config import Config
from .courses import materials_dir
from .http import SessionExpired
from .models import Snapshot
from .naming import long_path
from .platforms.base import Platform
from .store import load_manifest, save_manifest


def _want(snap: Snapshot, course_id: str, course_filter: str) -> bool:
    if not course_filter:
        return True
    c = snap.course(course_id)
    return bool(c) and course_filter.lower() in (c.code + " " + c.name).lower()


def run(platform: Platform, snap: Snapshot, cfg: Config, course_filter: str = "", log=print) -> dict:
    manifest = load_manifest()
    counts = {"downloaded": 0, "unchanged": 0, "failed": 0, "skipped": 0}
    failures: list[str] = []
    pending = relocate(snap, cfg, course_filter, dry_run=True, manifest=manifest)
    if pending:
        # Never move files silently: the student confirms with `sr.py relocate --yes` first.
        return {"counts": counts, "failures": failures, "roots": [], "pending_moves": pending}
    moved: list = []
    # Files written by earlier runs belong to their material; seed the ownership map.
    owners: dict[str, str] = {}
    for mid, entry in manifest.items():
        for f in entry.get("files", []):
            owners[str(Path(entry.get("dir", "")) / f).lower()] = mid
    roots: set[str] = set()
    for m in snap.materials:
        if not m.downloadable or not _want(snap, m.course_id, course_filter):
            continue
        c = snap.course(m.course_id)
        dest, _how = materials_dir(cfg, c)
        roots.add(str(dest))
        known = manifest.get(m.id)
        entry: dict = {"status": "failed", "error": "unknown"}
        for attempt in (1, 2):
            try:
                entry = platform.download(m, dest, known, owners)
                break
            except SessionExpired:
                if attempt == 2:
                    raise
                platform.ensure_login(interactive=False)
            except Exception as exc:
                entry = {"status": "failed", "error": str(exc)}
                break
        status = entry.get("status", "failed")
        if status == "failed":
            counts["failed"] += 1
            failures.append(f"{c.short if c else ''} {m.title}: {entry.get('error')}")
            log(f"  失败  {m.title}：{entry.get('error')}")
            continue
        if status in ("no-file", "skipped"):
            counts["skipped"] += 1
            continue
        counts[status] = counts.get(status, 0) + 1
        manifest[m.id] = {"version": entry.get("version", ""), "files": entry.get("files", []), "course": m.course_id, "dir": str(dest)}
        if status == "downloaded":
            for f in entry.get("files", []):
                log(f"  下载  {c.short if c else ''} / {f}")
        save_manifest(manifest)  # save as we go so an interrupted run keeps its progress
    return {"counts": counts, "failures": failures, "roots": sorted(roots), "moved": moved}


def relocate(snap: Snapshot, cfg: Config, course_filter: str = "", dry_run: bool = True, log=print, manifest=None) -> list[tuple[str, str]]:
    """Move files downloaded earlier into each course's current folder. Returns (old, new) pairs."""
    own_manifest = manifest is None
    manifest = load_manifest() if own_manifest else manifest
    moves: list[tuple[str, str]] = []
    for mid, entry in manifest.items():
        c = snap.course(entry.get("course", ""))
        if not c or not _want(snap, c.id, course_filter):
            continue
        new_dir, _ = materials_dir(cfg, c)
        old_dir = Path(entry.get("dir", ""))
        if not entry.get("dir") or old_dir == new_dir:
            continue
        pending = []
        for f in entry.get("files", []):
            src, dst = old_dir / f, new_dir / f
            if os.path.exists(long_path(src)) and not os.path.exists(long_path(dst)):
                pending.append((src, dst))
        for src, dst in pending:
            moves.append((str(src), str(dst)))
            if dry_run:
                continue
            Path(long_path(dst)).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(long_path(src), long_path(dst))
        if not dry_run:
            entry["dir"] = str(new_dir)
    if not dry_run:
        if moves:
            log(f"  已把 {len(moves)} 个之前下载的文件移到新的课程文件夹")
        if own_manifest:
            save_manifest(manifest)
        _remove_empty_dirs({Path(src).parent for src, _ in moves})
    return moves


def _remove_empty_dirs(dirs: set[Path]) -> None:
    """Remove folders this tool emptied by moving files out (never folders with content)."""
    for d in sorted(dirs, key=lambda p: len(str(p)), reverse=True):
        while d.exists() and d.is_dir() and not any(d.iterdir()) and "课件" in d.parts:
            d.rmdir()
            d = d.parent
