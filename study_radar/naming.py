"""File-name helpers shared by every platform adapter."""

from __future__ import annotations

import html
import os
import re
import sys
from pathlib import Path

WIN_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(name: str, fallback: str = "file") -> str:
    """Keep the original name, only replacing characters Windows cannot store."""
    name = WIN_BAD.sub("_", html.unescape(name)).strip().rstrip(". ")
    return name[:180] or fallback


def long_path(path) -> str:
    """Windows refuses paths over 260 characters unless they use the long-path prefix."""
    s = str(path)
    if sys.platform == "win32" and len(s) >= 240 and not s.startswith("\\\\?\\"):
        return "\\\\?\\" + os.path.abspath(s)
    return s


def claim_path(dest_dir: Path, rel: str, owner: str, owners: dict) -> Path:
    """Resolve rel under dest_dir; if another material already uses that name, add [id]."""
    parts = [safe_name(p) for p in rel.replace("\\", "/").split("/") if p]
    target = dest_dir.joinpath(*parts)
    key = str(target).lower()
    if owners.get(key, owner) != owner:
        tag = owner.split(":", 1)[-1]
        target = target.with_name(f"{target.stem} [{tag}]{target.suffix}")
        key = str(target).lower()
    owners[key] = owner
    return target


def stream_to(resp, target: Path) -> Path:
    """Write an open HTTP response to target via a .part file."""
    fs_target = Path(long_path(target))
    fs_target.parent.mkdir(parents=True, exist_ok=True)
    tmp = fs_target.with_name(fs_target.name + ".part")
    try:
        with open(tmp, "wb") as fh:
            while True:
                chunk = resp.raw.read(1 << 16)
                if not chunk:
                    break
                fh.write(chunk)
    finally:
        resp.close()
    os.replace(tmp, fs_target)
    return target


def html_to_text(fragment: str) -> str:
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", fragment)
    t = re.sub(r"(?i)<br\s*/?>", "\n", t)
    t = re.sub(r"(?i)</(p|div|li|h\d|tr)>", "\n", t)
    t = re.sub(r"(?i)<li[^>]*>", "• ", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in t.splitlines()]
    out, blank = [], False
    for ln in lines:
        if ln:
            out.append(ln)
            blank = False
        elif not blank and out:
            out.append("")
            blank = True
    return "\n".join(out).strip()


def move_to_trash(path) -> bool:
    """Move a file to the system recycle bin / Trash instead of deleting it for good.
    Returns False (and leaves the file in place) when that is not possible."""
    p = Path(os.path.abspath(str(path).removeprefix("\\?\\")))
    if not p.exists():
        return True
    try:
        if sys.platform == "win32":
            return _trash_windows(p)
        if sys.platform == "darwin":
            return _trash_to(p, Path.home() / ".Trash", None)
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "Trash"
        return _trash_to(p, base / "files", base / "info")
    except OSError:
        return False


def _trash_windows(p: Path) -> bool:
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_uint16),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW(
        wFunc=FO_DELETE,
        pFrom=str(p) + "\0",  # the list must end with two NULs; ctypes adds the second
        fFlags=FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI,
    )
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return rc == 0 and not op.fAnyOperationsAborted and not p.exists()


def _trash_to(p: Path, files: Path, info: Path | None) -> bool:
    import shutil
    from datetime import datetime
    from urllib.parse import quote

    files.mkdir(parents=True, exist_ok=True)
    target, n = files / p.name, 1
    while target.exists():
        target = files / f"{p.stem} {n}{p.suffix}"
        n += 1
    if info is not None:  # freedesktop.org trash: a .trashinfo file lets the desktop restore it
        info.mkdir(parents=True, exist_ok=True)
        (info / (target.name + ".trashinfo")).write_text(
            f"[Trash Info]\nPath={quote(str(p))}\nDeletionDate={datetime.now():%Y-%m-%dT%H:%M:%S}\n", encoding="utf-8"
        )
    shutil.move(str(p), str(target))
    return True
