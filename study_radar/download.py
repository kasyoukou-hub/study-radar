"""Download course materials keeping original file names.

Layout: <course materials folder>/<section folder>/<original file name>. The student
chooses the section folder names (Config.folders): "week" gives "Week 02" for sections
whose title names a teaching week, "title" keeps the section title as the school wrote
it, "off" puts every file straight into the course folder. Files that belong to no
visible section go to OTHER_DIR. When a file is replaced by a newer version with a different
name, the old copy is moved to OLD_DIR instead of being deleted.

A file whose content is identical to one another material of the same course already
has (teachers often post the same document in several weeks) is kept only once: the
manifest then lists the absolute path of the first copy instead of a file name of
its own (see _is_ref). Files this tool removes go to the system recycle bin.

When the target folder of already-downloaded files changes (a new course root, or
switching section folders on/off), `relocate` lists the moves and only moves files
when asked to.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import time
from pathlib import Path

from .config import Config
from .courses import materials_dir
from .http import SessionExpired
from .models import Course, Material, Snapshot
from .naming import long_path, move_to_trash, safe_name
from .platforms.base import Platform
from .store import load_manifest, save_manifest
from .weeks import week_numbers

OTHER_DIR = "其他文件"  # files that belong to no section (e.g. Canvas files outside modules)
OLD_DIR = "_旧版本"
SECTION_TITLE_MAX = 60
LEADING_NUMBER = re.compile(r"^\s*\d+(?:\.\d+)*[.):_]?\s+")
TRAILING_BRACKETS = re.compile(r"\s*[(\[（][^()\[\]（）]*[)\]）]*\s*$")


def _is_ref(f: str) -> bool:
    """A manifest file entry that points at another material's identical file."""
    return Path(f).is_absolute()


def _own_files(entry: dict) -> list[str]:
    return [f for f in entry.get("files", []) if not _is_ref(f)]


class _SameContent:
    """Finds a file with identical content among other materials' files of a course."""

    def __init__(self) -> None:
        self.files: dict[str, list[tuple[str, Path]]] = {}
        self._digests: dict[str, str] = {}

    def add(self, course_id: str, mid: str, path: Path) -> None:
        self.files.setdefault(course_id, []).append((mid, path))

    def _digest(self, path: Path) -> str:
        key = str(path)
        if key not in self._digests:
            h = hashlib.sha256()
            with open(long_path(path), "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            self._digests[key] = h.hexdigest()
        return self._digests[key]

    def find(self, course_id: str, mid: str, path: Path) -> Path | None:
        try:
            size = os.path.getsize(long_path(path))
        except OSError:
            return None
        for other, q in self.files.get(course_id, []):
            if other == mid or q == path:
                continue
            try:
                if os.path.getsize(long_path(q)) == size and self._digest(q) == self._digest(path):
                    return q
            except OSError:
                continue
        return None


def _want(snap: Snapshot, course_id: str, course_filter: str) -> bool:
    if not course_filter:
        return True
    c = snap.course(course_id)
    return bool(c) and course_filter.lower() in (c.code + " " + c.name).lower()


def _shorten(text: str) -> str:
    text = safe_name(text, "")
    if len(text) > SECTION_TITLE_MAX:
        cut = text[:SECTION_TITLE_MAX]
        text = cut.rsplit(" ", 1)[0] if " " in cut else cut
    return text.rstrip(" .,;:_-")


def section_label(title: str, style: str = "title", number: int | None = None) -> str:
    """Folder name for one course section in the given style.

    week:  'Academic Week 02 Class introductions (21-25 September 2026)' -> 'Week 02';
           a title without a week keeps its words, without numbering or trailing brackets.
    title: the title as written, with characters Windows does not allow replaced.
    """
    title = " ".join((title or "").split())
    if style == "week":
        weeks = week_numbers(title)
        if weeks:
            return f"Week {weeks[0]:02d}" + (f"-{weeks[-1]:02d}" if len(weeks) > 1 else "")
        title = LEADING_NUMBER.sub("", title)
        while True:
            trimmed = TRAILING_BRACKETS.sub("", title)
            if trimmed == title or not trimmed:
                break
            title = trimmed
    return _shorten(title) or (f"Section {number}" if number is not None else OTHER_DIR)


def _course_labels(course: Course | None, style: str) -> dict[int, str]:
    """Folder name per section number. When two sections of one course would share a
    name, the later one is named after its full title as the school wrote it; if even
    that is taken, "第 N 个同名栏目" is added."""
    out: dict[int, str] = {}
    taken: set[str] = set()
    for sec in sorted((course.sections if course else []) or [], key=lambda x: x.get("number") or 0):
        num = sec.get("number")
        if num is None or num in out:
            continue
        title = sec.get("title") or ""
        label = section_label(title, style, num)
        if label.lower() in taken:
            label = section_label(title, "title", num)
            n = 2
            base = label
            while label.lower() in taken:
                label = f"{base} 第 {n} 个同名栏目"
                n += 1
        taken.add(label.lower())
        out[num] = label
    return out


def section_folder(m: Material, course: Course | None = None, style: str = "title") -> str:
    if m.section_number is None:
        return OTHER_DIR
    return _course_labels(course, style).get(m.section_number) or section_label(m.section or "", style, m.section_number)


def material_dir(cfg: Config, course: Course, m: Material) -> Path:
    base, _ = materials_dir(cfg, course)
    style = cfg.folder_style
    return base if style == "off" else base / section_folder(m, course, style)


def style_examples(course: Course, limit: int = 4) -> list[tuple[str, str]]:
    """(week, title) folder names for a few of a course's sections, to show the student."""
    week, title = _course_labels(course, "week"), _course_labels(course, "title")
    nums = [n for n in title if week.get(n) != title.get(n)] or list(title)
    return [(week[n], title[n]) for n in nums[:limit]]


def run(platform: Platform, snap: Snapshot, cfg: Config, course_filter: str = "", log=print) -> dict:
    manifest = load_manifest()
    counts = {"downloaded": 0, "unchanged": 0, "failed": 0, "skipped": 0, "archived": 0, "duplicates": 0}
    failures: list[str] = []
    deleted = remove_excluded(snap, cfg, course_filter, dry_run=False, manifest=manifest)
    pending = relocate(snap, cfg, course_filter, dry_run=True, manifest=manifest)
    if pending:
        # Never move files silently: the student confirms with `sr.py relocate --yes` first.
        return {"counts": counts, "failures": failures, "roots": [], "pending_moves": pending, "deleted": deleted}
    same = dedupe_existing(snap, cfg, course_filter, manifest=manifest, log=log)
    duplicates = list(same.pop("_merged", []))
    # Files written by earlier runs belong to their material; seed the ownership map.
    owners: dict[str, str] = {}
    for mid, entry in manifest.items():
        for f in _own_files(entry):
            owners[str(Path(entry.get("dir", "")) / f).lower()] = mid
    index = same.pop("_index")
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
            files = []
            for f in entry.get("files", []):
                p = dest / f
                first = index.find(m.course_id, m.id, p)
                if first is not None:
                    os.remove(long_path(p))  # just downloaded, identical to `first`
                    files.append(str(first))
                    counts["duplicates"] += 1
                    duplicates.append((str(p), str(first)))
                    log(f"  相同  {c.short if c else ''} / {f}：和已有的 {first.parent.name}/{first.name} 完全一样，只保留那一份")
                    continue
                index.add(m.course_id, m.id, p)
                files.append(f)
                log(f"  下载  {c.short if c else ''} / {material_dir(cfg, c, m).name} / {f}")
            entry["files"] = files
        manifest[m.id] = {"version": entry.get("version", ""), "files": entry.get("files", []), "course": m.course_id, "dir": str(dest)}
        save_manifest(manifest)  # save as we go so an interrupted run keeps its progress
    return {
        "counts": counts,
        "failures": failures,
        "roots": sorted(roots),
        "removed": removed_from_lms(snap, manifest, course_filter),
        "deleted": deleted,
        "duplicates": duplicates,
    }


def dedupe_existing(snap: Snapshot, cfg: Config, course_filter: str = "", manifest=None, log=print) -> dict:
    """Keep files with identical content only once per course, in course-page order:
    later copies go to the recycle bin and their manifest entries point at the first
    copy. Returns {"_merged": [(removed, kept)], "_index": index of kept files}."""
    own_manifest = manifest is None
    manifest = load_manifest() if own_manifest else manifest
    index = _SameContent()
    merged: list[tuple[str, str]] = []
    dirs: set[Path] = set()
    order = [m.id for m in snap.materials] + [k for k in manifest if k not in {m.id for m in snap.materials}]
    for mid in order:
        entry = manifest.get(mid)
        if not entry:
            continue
        c = snap.course(entry.get("course", ""))
        base = Path(entry.get("dir", ""))
        files = []
        for f in entry.get("files", []):
            p = base / f
            if _is_ref(f) or not os.path.exists(long_path(p)):
                files.append(f)
                continue
            first = index.find(entry.get("course", ""), mid, p) if c and _want(snap, c.id, course_filter) else None
            if first is not None and move_to_trash(p):
                files.append(str(first))
                merged.append((str(p), str(first)))
                dirs.add(p.parent)
                log(f"  相同  {p.parent.name}/{p.name} 和 {first.parent.name}/{first.name} 完全一样，已移到回收站")
                continue
            index.add(entry.get("course", ""), mid, p)
            files.append(f)
        entry["files"] = files
    if merged:
        if own_manifest:
            save_manifest(manifest)
        _remove_empty_dirs(dirs, {materials_dir(cfg, c)[0] for c in snap.courses} | {cfg.output / "课件"}, cfg)
    return {"_merged": merged, "_index": index}


def remove_excluded(snap: Snapshot, cfg: Config, course_filter: str = "", dry_run: bool = True, manifest=None) -> list[str]:
    """Delete files downloaded earlier for materials now left out as earlier years'
    leftovers or not shown on the course page (see current.py). Only files this tool
    downloaded itself (listed in the manifest) are touched; they go to the recycle bin.
    Returns the paths."""
    own_manifest = manifest is None
    manifest = load_manifest() if own_manifest else manifest
    excluded = set(snap.excluded)
    out: list[str] = []
    dirs: set[Path] = set()
    roots: set[Path] = {cfg.output / "课件"}
    for mid in [k for k in manifest if k in excluded]:
        entry = manifest[mid]
        c = snap.course(entry.get("course", ""))
        if not c or not _want(snap, c.id, course_filter):
            continue
        roots.add(materials_dir(cfg, c)[0])
        base = Path(entry.get("dir", ""))
        kept = False
        for f in _own_files(entry):
            p = base / f
            if os.path.exists(long_path(p)):
                if dry_run:
                    out.append(str(p))
                elif move_to_trash(p):
                    out.append(str(p))
                    dirs.add(p.parent)
                else:
                    kept = True  # could not reach the recycle bin: leave it, try again next time
        if not dry_run and not kept:
            del manifest[mid]
    if not dry_run:
        if own_manifest:
            save_manifest(manifest)
        _remove_empty_dirs(dirs, roots, cfg)
    return out


def _archive_superseded(known: dict | None, new_files: list[str], dest: Path, root: Path, log) -> int:
    """A newer version arrived under another name: move the old copy to OLD_DIR, never delete it."""
    if not known:
        return 0
    old_dir = Path(known.get("dir") or dest)
    moved = 0
    for f in _own_files(known):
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
        for f in _own_files(entry):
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
        for f in _own_files(entry):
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
