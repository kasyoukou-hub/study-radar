"""Self-update from the project's GitHub Releases.

Only the folder this copy runs from is replaced (wherever the assistant installed
it: ~/.claude/skills, ~/.agents/skills, ...). Nothing else is written. A copy that
is a git checkout (a development copy) is never overwritten.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from . import APP_NAME, REPO, __version__
from .config import state_dir
from .http import USER_AGENT

API = f"https://api.github.com/repos/{REPO}/releases/latest"


def install_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def parse_version(v: str) -> tuple[int, ...]:
    v = v.strip().lstrip("vV")
    parts = []
    for p in v.split("."):
        num = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts)


def _get(url: str, accept: str = "application/vnd.github+json"):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    return urllib.request.urlopen(req, timeout=60)


def latest_release() -> dict:
    with _get(API) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    asset = next(
        (a for a in data.get("assets", []) if a.get("name", "").startswith(APP_NAME) and a["name"].endswith(".zip")),
        None,
    )
    return {
        "version": data.get("tag_name", "").lstrip("vV"),
        "url": data.get("html_url", ""),
        "notes": data.get("body", "") or "",
        "zip": asset.get("browser_download_url") if asset else None,
    }


def check() -> dict:
    rel = latest_release()
    rel["current"] = __version__
    rel["newer"] = parse_version(rel["version"]) > parse_version(__version__)
    return rel


def installed_version(root: Path) -> str:
    """Version of the copy in `root` (not necessarily the one that is running)."""
    try:
        text = (root / "study_radar" / "__init__.py").read_text(encoding="utf-8")
    except OSError:
        return "unknown"
    for line in text.splitlines():
        if line.startswith("__version__"):
            return line.split("=", 1)[1].strip().strip("\"'")
    return "unknown"


def _validate(root: Path) -> None:
    for need in ("SKILL.md", "sr.py", "study_radar/__init__.py"):
        if not (root / need).exists():
            raise RuntimeError(f"下载的版本缺少 {need}，已放弃更新")


def apply(rel: dict, target: Path | None = None, log=print) -> Path:
    """Download the release zip and replace `target`. Returns the backup folder."""
    target = target or install_dir()
    if (target / ".git").exists():
        raise RuntimeError(f"{target} 是开发副本（有 .git），不会自动覆盖；请用 git 管理。")
    if not rel.get("zip"):
        raise RuntimeError("这个 Release 没有附带 zip 安装包。")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        zpath = tmp / "release.zip"
        with _get(rel["zip"], accept="application/octet-stream") as resp, open(zpath, "wb") as fh:
            shutil.copyfileobj(resp, fh)
        with zipfile.ZipFile(zpath) as z:
            for name in z.namelist():
                if name.startswith("/") or ".." in Path(name).parts:
                    raise RuntimeError("安装包里有不安全的路径，已放弃更新")
            z.extractall(tmp / "x")
        roots = [p for p in (tmp / "x").iterdir() if p.is_dir()]
        new_root = roots[0] if len(roots) == 1 else tmp / "x"
        _validate(new_root)
        backup = state_dir() / "backup" / f"{installed_version(target)}-{int(time.time())}"
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(target, backup, ignore=shutil.ignore_patterns("__pycache__"))
        log(f"旧版本已备份到：{backup}")
        for child in target.iterdir():
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
        for child in new_root.iterdir():
            dest = target / child.name
            if child.is_dir():
                shutil.copytree(child, dest)
            else:
                shutil.copy2(child, dest)
    return backup
