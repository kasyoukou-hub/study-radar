"""Canvas adapter, using the Canvas REST API.

Auth: a personal access token (Canvas -> Account -> Settings -> Approved
Integrations -> New Access Token). The student stores it with `sr.py token`
in their own terminal, so the assistant never sees it. It is sent as
"Authorization: Bearer ..." to the school's Canvas host only; file downloads
redirect to cloud storage, which never receives the token.
"""

from __future__ import annotations

import html
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from ..config import state_dir
from ..http import Http, SessionExpired
from ..models import Announcement, Course, Material, Snapshot, Task
from ..naming import claim_path, html_to_text, long_path, stream_to
from .base import Platform

SUBMITTED_STATES = {"submitted", "graded", "pending_review", "complete"}
ANNOUNCEMENT_DAYS = 60


def token_path() -> Path:
    return state_dir() / "canvas_token"


def save_token(token: str) -> Path:
    p = token_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(token.strip(), encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return p


def load_token() -> str | None:
    env = os.environ.get("STUDY_RADAR_CANVAS_TOKEN")
    if env:
        return env.strip()
    p = token_path()
    return p.read_text(encoding="utf-8").strip() if p.exists() else None


def iso_ts(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def next_link(link_header: str | None) -> str | None:
    if not link_header:
        return None
    for part in link_header.split(","):
        m = re.match(r'\s*<([^>]+)>\s*;\s*rel="next"', part)
        if m:
            return m.group(1)
    return None


class CanvasPlatform(Platform):
    name = "canvas"

    def __init__(self, base_url: str):
        super().__init__(base_url)
        token = load_token()
        self.http = Http(self.base_url, lms_headers={"Authorization": f"Bearer {token}"} if token else {})
        self._has_token = bool(token)

    # ---------- session ----------

    def _api(self, path: str, params: str = "") -> list | dict:
        """GET an API path, following pagination for list responses."""
        url = f"{self.base_url}/api/v1/{path.lstrip('/')}"
        if params:
            url += ("&" if "?" in url else "?") + params
        results: list = []
        while url:
            resp = self.http.get(url, headers={"Accept": "application/json"})
            if resp.status == 401:
                resp.close()
                raise SessionExpired("Canvas token 无效或已过期")
            if resp.status in (403, 404):
                resp.close()
                raise PermissionError(f"HTTP {resp.status}")
            if resp.status >= 400:
                resp.close()
                raise RuntimeError(f"HTTP {resp.status} for {path}")
            link = resp.headers.get("Link")
            data = json.loads(resp.text())
            if not isinstance(data, list):
                return data
            results.extend(data)
            url = next_link(link)
        return results

    def ensure_login(self, interactive: bool = True) -> None:
        if not self._has_token:
            raise SessionExpired("还没有 Canvas token：请在你自己的终端运行 sr.py token")
        self._api("users/self")

    def status(self) -> dict:
        try:
            me = self._api("users/self")
            return {"logged_in": True, "userid": me.get("id")}
        except (SessionExpired, PermissionError, RuntimeError):
            return {"logged_in": False}

    # ---------- collection ----------

    def collect(self, hidden: list[str] | None = None) -> Snapshot:
        hidden = [h.lower() for h in (hidden or [])]
        now = int(time.time())
        snap = Snapshot(platform=self.name, base_url=self.base_url, fetched_at=now)
        for c in self._api("courses", "enrollment_state=active&per_page=100"):
            if c.get("access_restricted_by_date"):
                continue
            course = Course(
                id=str(c["id"]),
                code=c.get("course_code") or "",
                name=c.get("name") or "",
                url=f"{self.base_url}/courses/{c['id']}",
            )
            if any(h in (course.code + " " + course.name).lower() for h in hidden):
                continue
            snap.courses.append(course)
        for course in snap.courses:
            for label, fn in (("作业", self._tasks), ("课件", self._materials)):
                try:
                    fn(course, snap)
                except SessionExpired:
                    raise
                except Exception as exc:
                    snap.warnings.append(f"{course.short}：{label}读取失败（{exc}）")
        try:
            self._announcements(snap, now)
        except SessionExpired:
            raise
        except Exception as exc:
            snap.warnings.append(f"公告读取失败（{exc}）")
        snap.tasks.sort(key=lambda t: (t.due is None, t.due or 0))
        return snap

    def _tasks(self, course: Course, snap: Snapshot) -> None:
        for a in self._api(f"courses/{course.id}/assignments", "include[]=submission&per_page=100&order_by=due_at"):
            sub = a.get("submission") or {}
            types = a.get("submission_types") or []
            if types == ["not_graded"] or types == ["none"]:
                continue
            kind = "quiz" if "online_quiz" in types else "discussion" if "discussion_topic" in types else "assignment"
            submitted = sub.get("workflow_state") in SUBMITTED_STATES or bool(sub.get("submitted_at"))
            snap.tasks.append(
                Task(
                    id=f"assignment:{a['id']}",
                    course_id=course.id,
                    title=a.get("name") or "",
                    due=iso_ts(a.get("due_at")),
                    kind=kind,
                    url=a.get("html_url") or "",
                    actionable=not submitted and not a.get("locked_for_user", False),
                    source="assignments",
                )
            )

    def _materials(self, course: Course, snap: Snapshot) -> None:
        seen: set[str] = set()
        try:
            modules = self._api(f"courses/{course.id}/modules", "include[]=items&per_page=100")
        except PermissionError:
            modules = []
        for mod in modules:
            number = mod.get("position")
            course.sections.append({"number": number, "title": mod.get("name") or "", "current": False})
            for item in mod.get("items") or []:
                if item.get("type") not in ("File", "Page", "ExternalUrl"):
                    continue
                is_file = item["type"] == "File"
                mid = f"file:{item.get('content_id')}" if is_file else f"item:{item.get('id')}"
                seen.add(mid)
                snap.materials.append(
                    Material(
                        id=mid,
                        course_id=course.id,
                        title=item.get("title") or "",
                        kind="file" if is_file else item["type"].lower(),
                        url=item.get("html_url") or item.get("external_url") or "",
                        section=mod.get("name") or "",
                        section_number=number,
                        downloadable=is_file,
                    )
                )
        try:
            files = self._api(f"courses/{course.id}/files", "per_page=100")
        except PermissionError:
            files = []  # many courses hide the Files tab from students
        for f in files:
            mid = f"file:{f['id']}"
            if mid in seen:
                continue
            snap.materials.append(
                Material(
                    id=mid,
                    course_id=course.id,
                    title=f.get("display_name") or f.get("filename") or "",
                    kind="file",
                    url=f"{self.base_url}/courses/{course.id}/files/{f['id']}",
                    downloadable=True,
                )
            )

    def _announcements(self, snap: Snapshot, now: int) -> None:
        if not snap.courses:
            return
        start = datetime.fromtimestamp(now - ANNOUNCEMENT_DAYS * 86400).strftime("%Y-%m-%d")
        codes = "&".join(f"context_codes[]=course_{c.id}" for c in snap.courses)
        for a in self._api("announcements", f"{codes}&start_date={start}&per_page=50"):
            ctx = (a.get("context_code") or "").replace("course_", "")
            snap.announcements.append(
                Announcement(
                    id=f"announcement:{a['id']}",
                    course_id=ctx,
                    title=html.unescape(a.get("title") or ""),
                    posted=iso_ts(a.get("posted_at")),
                    author=(a.get("author") or {}).get("display_name", ""),
                    url=a.get("html_url") or "",
                    body=html_to_text(a.get("message") or "")[:4000],
                )
            )

    # ---------- download ----------

    def download(self, material: Material, dest_dir: Path, known: dict | None, owners: dict | None = None) -> dict:
        owners = {} if owners is None else owners
        if material.kind != "file":
            return {"status": "skipped", "files": [], "version": ""}
        file_id = material.id.split(":", 1)[1]
        try:
            f = self._api(f"files/{file_id}")
        except PermissionError:
            return {"status": "no-file", "files": [], "version": ""}
        version = f"{f.get('updated_at')}|{f.get('size')}"
        if (
            known
            and known.get("version") == version
            and known.get("files")
            and all(os.path.exists(long_path(dest_dir / x)) for x in known["files"])
        ):
            return {**known, "status": "unchanged"}
        if not f.get("url"):
            return {"status": "no-file", "files": [], "version": ""}
        name = f.get("display_name") or f.get("filename") or f"file-{file_id}"
        target = claim_path(dest_dir, name, material.id, owners)
        resp = self.http.get(f["url"])  # redirects to storage; the token stays on the Canvas host
        if resp.status != 200:
            resp.close()
            raise RuntimeError(f"HTTP {resp.status}")
        path = stream_to(resp, target)
        return {"status": "downloaded", "files": [path.relative_to(dest_dir).as_posix()], "version": version}
