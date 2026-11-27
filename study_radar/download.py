"""Download course materials keeping original file names.

Layout: <course materials folder>/<section folder>/<original file name>, where the
section folder is "<section number> <section title>" so folders sort in course
order (normally the order of teaching weeks). Files the LMS hides from the course
page go to HIDDEN_DIR. When a file is replaced by a newer version with a different
name, the old copy is moved to OLD_DIR instead of being deleted.

When the target folder of already-downloaded files changes (a new course root, or
switching section folders on/off), `relocate` lists the moves and only moves files
when asked to.
"""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from .config import Config
from .courses import materials_dir
from .http import SessionExpired
from .models import Course, Material, Snapshot
from .naming import long_path, safe_name
from .platforms.base import Platform
from .store import load_manifest, save_manifest

HIDDEN_DIR = "99 课程页上不显示的文件"
UNSORTED_DIR = "00 未分栏目"
OLD_DIR = "_旧版本"
SECTION_TITLE_MAX = 60


def _want(snap: Snapshot, course_id: str, course_filter: str) -> bool:
    if not course_filter:
        return True
    c = snap.course(course_id)
    return bool(c) and course_filter.lower() in (c.code + " " + c.name).lower()


def section_folder(m: Material) -> str:
    if m.hidden:
        return HIDDEN_DIR
    if m.section_number is None:
        return UNSORTED_DIR
    title = safe_name(" ".join((m.section or "").split()), "")[:SECTION_TITLE_MAX].rstrip(". ")
    return f"{m.section_number:02d} {title}".strip()


def material_dir(cfg: Config, course: Course, m: Material) -> Path:
    base, _ = materials_dir(cfg, course)
    return base / section_folder(m) if cfg.by_section else base


def run(platform: Platform, snap: Snapshot, cfg: Config, course_filter: str = "", log=print) -> dict:
    manifest = load_manifest()
    counts = {"downloaded": 0, "unchanged": 0, "failed": 0, "skipped": 0, "archived": 0}
    failures: list[str] = []
    pending = relocate(snap, cfg, course_filter, dry_run=True, manifest=manifest)
    if pending:
        # Never move files silently: the student confirms with `sr.py relocate --yes` first.
        return {"counts": counts, "failures": failures, "roots": [], "pending_moves": pending}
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
        dest = material_dir(cfg, c, m)
        root, _ = materials_dir(cfg, c)
        roots.add(str(root))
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
        if status == "downloaded":
            counts["archived"] += _archive_superseded(known, entry.get("files", []), dest, root, log)
            for f in entry.get("files", []):
                log(f"  下载  {c.short if c else ''} / {section_folder(m) if cfg.by_section else ''} / {f}")
        manifest[m.id] = {"version": entry.get("version", ""), "files": entry.get("files", []), "course": m.course_id, "dir": str(dest)}
        save_manifest(manifest)  # save as we go so an interrupted run keeps its progress
    return {"counts": counts, "failures": failures, "roots": sorted(roots), "removed": removed_from_lms(snap, manifest, course_filter)}


def _archive_superseded(known: dict | None, new_files: list[str], dest: Path, root: Path, log) -> int:
    """A newer version arrived under another name: move the old copy to OLD_DIR, never delete it."""
    if not known:
        return 0
    old_dir = Path(known.get("dir") or dest)
    moved = 0
    for f in known.get("files", []):
        src = old_dir / f
        if f in new_files and old_dir == dest:
            continue  # same file, overwritten in place by the new version
        if not os.path.exists(long_path(src)):
            continue
        target = root / OLD_DIR / Path(f).name
        if os.path.exists(long_path(target)):
            target = target.with_name(f"{target.stem} ({time.strftime('%Y-%m-%d')}){target.suffix}")
        Path(long_path(target)).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(long_path(src), long_path(target))
        log(f"  旧版本移到 {OLD_DIR}：{Path(f).name}")
        moved += 1
    return moved


def removed_from_lms(snap: Snapshot, manifest: dict, course_filter: str = "") -> list[str]:
    """Local files whose material no longer exists on the LMS (kept, only reported)."""
    current = {m.id for m in snap.materials}
    out = []
    for mid, entry in manifest.items():
        c = snap.course(entry.get("course", ""))
        if not c or mid in current or not _want(snap, c.id, course_filter):
            continue
        for f in entry.get("files", []):
            p = Path(entry.get("dir", "")) / f
            if os.path.exists(long_path(p)):
                out.append(str(p))
    return out


def relocate(snap: Snapshot, cfg: Config, course_filter: str = "", dry_run: bool = True, log=print, manifest=None) -> list[tuple[str, str]]:
    """Move files downloaded earlier into each material's current folder. Returns (old, new) pairs."""
    own_manifest = manifest is None
    manifest = load_manifest() if own_manifest else manifest
    materials = {m.id: m for m in snap.materials}
    moves: list[tuple[str, str]] = []
    roots: set[Path] = set()
    for mid, entry in manifest.items():
        m = materials.get(mid)
        c = snap.course(entry.get("course", ""))
        if not m or not c or not _want(snap, c.id, course_filter):
            continue
        new_dir = material_dir(cfg, c, m)
        roots.add(materials_dir(cfg, c)[0])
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
            log(f"  已把 {len(moves)} 个之前下载的文件移到新位置")
        if own_manifest:
            save_manifest(manifest)
        _remove_empty_dirs({Path(src).parent for src, _ in moves}, roots | {cfg.output / "课件"}, cfg)
    return moves


def _is_managed(d: Path, cfg: Config) -> bool:
    """Folders this tool creates: anything inside <output>/课件, or a course's download
    sub-folder (named cfg.course_subdir, e.g. "Moodle 原件") and anything inside it."""
    default_root = (cfg.output / "课件").resolve()
    if default_root in d.parents:
        return True
    return bool(cfg.course_subdir) and any(x.name == cfg.course_subdir for x in (d, *d.parents))


def _remove_empty_dirs(dirs: set[Path], keep: set[Path], cfg: Config) -> None:
    """After moving files out, remove the folders left empty -- only folders this tool
    manages, never the current download roots and never a student's own course folder."""
    keep = {r.resolve() for r in keep if str(r)}
    for d in sorted(dirs, key=lambda p: len(str(p)), reverse=True):
        d = d.resolve()
        while d.is_dir() and d not in keep and _is_managed(d, cfg) and not any(d.iterdir()):
            d.rmdir()
            d = d.parent
