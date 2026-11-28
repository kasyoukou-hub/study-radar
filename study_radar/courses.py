"""Where each course's downloaded files go.

Order: a manual mapping (setup --map CODE=folder), then automatic matching of a
sub-folder of `course_root` whose name contains the course code, then the
default `<output>/课件/<course name>/`.
Files always go into a dedicated sub-folder (`course_subdir`) of a course
folder, so the student's own files are never mixed with downloads.
"""

from __future__ import annotations

import re
from pathlib import Path

from .config import Config
from .models import Course
from .naming import safe_name

MIN_CODE_LEN = 4  # shorter codes match too many folder names


def match_course_folder(root: Path, short: str) -> tuple[Path | None, str]:
    if len(short) < MIN_CODE_LEN:
        return None, "课程代码太短，不自动匹配"
    if not root.is_dir():
        return None, "课程总文件夹不存在"
    key = short.lower()
    cands = [d for d in root.iterdir() if d.is_dir() and key in d.name.lower()]
    if len(cands) == 1:
        return cands[0], "自动匹配"
    starts = [d for d in cands if d.name.lower().startswith(key)]
    if len(starts) == 1:
        return starts[0], "自动匹配"
    if not cands:
        return None, "没有找到名字含课程代码的文件夹"
    return None, "有多个文件夹含课程代码：" + "、".join(d.name for d in cands)


def course_folder(cfg: Config, course: Course) -> tuple[Path | None, str]:
    """The student's own folder for this course, if any."""
    mapped = cfg.course_map.get(course.short)
    if mapped:
        return Path(mapped), "手动指定"
    if cfg.course_root:
        return match_course_folder(Path(cfg.course_root), course.short)
    return None, "未设置课程总文件夹"


YEAR_BRACKET = re.compile(r"\s*[(\[（]\s*(?:19|20)\d\d\s*[/_\-–]\s*\d{2,4}\s*[)\]）]\s*$")


def course_folder_name(course: Course, style: str = "name") -> str:
    """'Business Communication 3 (2026/27)' -> name: as is; short: 'Business Communication 3';
    code: 'M22596 Business Communication 3'."""
    if style in ("short", "code"):
        short = YEAR_BRACKET.sub("", course.name).strip() or course.name
        name = f"{course.short} {short}" if style == "code" and course.short and course.short not in short else short
    else:
        name = course.name
    return safe_name(name, course.id)


def materials_dir(cfg: Config, course: Course) -> tuple[Path, str]:
    folder, how = course_folder(cfg, course)
    if folder is not None:
        return (folder / cfg.course_subdir) if cfg.course_subdir else folder, how
    return cfg.output / "课件" / course_folder_name(course, cfg.course_names), f"默认位置（{how}）"
