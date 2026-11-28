"""Paths and user configuration.

Private state (session cookies, browser profile, cached data) lives in a per-user
application folder, never inside the skill folder, so updates never touch it.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import APP_NAME


def state_dir() -> Path:
    """~/.study-radar on every OS.

    Not %LOCALAPPDATA%: when Claude desktop (an MSIX-packaged app) starts Python,
    Windows silently redirects AppData writes into the package's private folder,
    so the same path would show different files inside and outside Claude.
    """
    override = os.environ.get("STUDY_RADAR_HOME")
    if override:
        return Path(override)
    return Path.home() / f".{APP_NAME}"


def default_output_dir() -> Path:
    return Path.home() / "Desktop" / APP_NAME


FOLDER_STYLES = ("week", "title", "off")
COURSE_NAME_STYLES = ("name", "short", "code")


@dataclass
class Config:
    platform: str = "moodle"
    base_url: str = ""
    output_dir: str = ""
    hidden_courses: list[str] = field(default_factory=list)
    # Optional: the student's own folder that holds one sub-folder per course.
    course_root: str = ""
    # Sub-folder created inside each course folder for downloaded files.
    course_subdir: str = "Moodle 原件"
    # How downloaded files are grouped inside each course folder, chosen by the student:
    # "week" -> "Week 02"; "title" -> the section title as the school wrote it;
    # "off" -> no section folders. Empty means not chosen yet (treated as "title").
    folders: str = ""
    # Course folder names in the default location <output>/课件/: "name" = the course name
    # as the platform shows it; "short" = without a trailing academic-year bracket;
    # "code" = course code + short name.
    course_names: str = "name"
    # `check` also downloads new materials (off unless the student turns it on).
    auto_download: bool = False
    # Manual course -> folder mapping, keyed by course short code (e.g. "ABC123").
    course_map: dict = field(default_factory=dict)
    # Per-course decision on letting the AI assistant read course materials:
    # {"ABC123": {"allowed": true, "note": "...", "decided_at": 1795780800}}
    ai_courses: dict = field(default_factory=dict)

    @property
    def folder_style(self) -> str:
        return self.folders if self.folders in FOLDER_STYLES else "title"

    @property
    def output(self) -> Path:
        return Path(self.output_dir) if self.output_dir else default_output_dir()

    def ai_allowed(self, short: str) -> bool | None:
        entry = self.ai_courses.get(short)
        return None if entry is None else bool(entry.get("allowed"))


def config_path() -> Path:
    return state_dir() / "config.json"


def session_path() -> Path:
    return state_dir() / "session.json"


def profile_dir() -> Path:
    return state_dir() / "browser-profile"


def data_dir() -> Path:
    return state_dir() / "data"


def load_config() -> Config | None:
    path = config_path()
    if not path.exists():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    known = {k: raw[k] for k in Config.__dataclass_fields__ if k in raw}
    if "folders" not in raw and raw.get("by_section") is False:
        known["folders"] = "off"  # setting from 0.3.x
    return Config(**known)


def save_config(cfg: Config) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")


def normalise_base_url(url: str) -> str:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    path = parts.path
    # Keep a sub-path install such as https://example.ac.uk/moodle, drop page paths.
    for marker in ("/my", "/course", "/login", "/mod/", "/index.php", "/user"):
        idx = path.find(marker)
        if idx != -1:
            path = path[:idx]
            break
    return f"{parts.scheme}://{parts.netloc}{path.rstrip('/')}"
