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
