"""Moodle adapter.

Data comes from the same AJAX endpoints Moodle's own pages use
(lib/ajax/service.php with the session cookie and sesskey), plus light HTML
parsing where no AJAX function is exposed (announcement lists and posts,
folder files). Tested against a real Moodle 4.5 site.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import time
import urllib.parse
from datetime import date, datetime
from pathlib import Path

from ..browser_login import load_session, login
from ..config import data_dir
from ..http import Http, SessionExpired
from ..models import Announcement, Course, Material, Snapshot, Task
from ..naming import claim_path, html_to_text, long_path, safe_name, stream_to
from ..timefmt import fmt_dt
from .base import Platform

DEADLINE_EVENT_TYPES = {"due", "close", "expectcompletionon"}
MATERIAL_MODULES = {"resource", "folder", "url", "page", "book"}
DOWNLOADABLE = {"resource", "folder"}
ANNOUNCEMENT_NAME = re.compile(r"announcement|news", re.I)
SECONDARY_DEADLINE = re.compile(r"\bEC\s*/\s*late\b", re.I)
# Some schools write the real deadline into the title, while the calendar time is the
# end of an extension window, e.g.
# "Item 2 ... (Initial Due Date: 16.12.2026 12:00pm | 48hr Extension: 18.12.2026 12:00pm) - Part 1"
INITIAL_DUE = re.compile(
    r"Initial Due Date:\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(\d{1,2})(?:[:.](\d{2}))?\s*([ap]m)?", re.I
)
DATE_PAREN = re.compile(r"\s*\((?:Initial\s+)?Due Date:[^)]*\)", re.I)
BODY_DAYS = 30  # fetch the text of announcements posted in the last N days
BODY_FETCH_LIMIT = 25  # at most this many new announcement pages per sync
AUTH_ERRORS = ("invalidsesskey", "requireloginerror", "servicerequireslogin")


class AjaxError(Exception):
    pass


class MoodlePlatform(Platform):
    name = "moodle"

    def __init__(self, base_url: str):
        super().__init__(base_url)
        self.http = Http(self.base_url, load_session(self.base_url))
        self._sesskey: str | None = None
        self._userid: int | None = None

    # ---------- session ----------

    def _load_dashboard(self) -> None:
        if not self.http.cookies:
            raise SessionExpired("no saved session")
        resp = self.http.get("/my/")
        page = resp.text()
        if self.http.is_login_page(resp.url):
            raise SessionExpired(resp.url)
        m = re.search(r'"sesskey":"([^"]+)"', page)
        if not m:
            raise SessionExpired("no sesskey on dashboard")
        self._sesskey = m.group(1)
        u = re.search(r'"userId":(\d+)', page)
        self._userid = int(u.group(1)) if u else None

    def ensure_login(self, interactive: bool = True) -> None:
        try:
            self._load_dashboard()
            return
        except SessionExpired:
            pass
        # Silent refresh: the school's SSO often remembers the browser profile.
        cookies = login(self.base_url, interactive=False)
        if not cookies and interactive:
            cookies = login(self.base_url, interactive=True)
        if not cookies:
            raise SessionExpired("需要重新登录 Moodle")
        self.http.cookies = cookies
        self._load_dashboard()

    def status(self) -> dict:
        try:
            self._load_dashboard()
            return {"logged_in": True, "userid": self._userid}
        except SessionExpired:
            return {"logged_in": False}

    def ajax(self, method: str, args: dict):
        if not self._sesskey:
            self._load_dashboard()
        url = f"{self.base_url}/lib/ajax/service.php?sesskey={self._sesskey}&info={method}"
        res = self.http.post_json(url, [{"index": 0, "methodname": method, "args": args}]).json()
        if isinstance(res, dict):  # whole-request failure, e.g. invalid sesskey
            if res.get("errorcode", "") in AUTH_ERRORS:
                raise SessionExpired(res.get("errorcode"))
            raise AjaxError(f"{method}: {res.get('message') or res}")
        item = res[0]
        if item.get("error"):
            exc = item.get("exception") or {}
            if exc.get("errorcode") in AUTH_ERRORS:
                raise SessionExpired(exc.get("errorcode"))
            raise AjaxError(f"{method}: {exc.get('message') or exc}")
        return item.get("data")

    # ---------- collection ----------

    def collect(self, hidden: list[str] | None = None) -> Snapshot:
        hidden = [h.lower() for h in (hidden or [])]
        now = int(time.time())
        snap = Snapshot(platform=self.name, base_url=self.base_url, fetched_at=now)
        snap.courses = [
            c for c in self._courses() if not any(h in (c.code + " " + c.name).lower() for h in hidden)
        ]
        ids = {c.id for c in snap.courses}
        snap.tasks = self._tasks(ids, now, snap.warnings)
        for c in snap.courses:
            try:
                state = json.loads(self.ajax("core_courseformat_get_state", {"courseid": int(c.id)}))
            except (AjaxError, ValueError) as exc:
                snap.warnings.append(f"{c.code}：读不到课程结构（{exc}）")
                continue
            c.sections = [
                {"number": s.get("number"), "title": html.unescape(s.get("title") or ""), "current": bool(s.get("current"))}
                for s in state.get("section", [])
            ]
            snap.materials.extend(self._materials(c, state))
            try:
                snap.announcements.extend(self._announcements(c, state))
            except SessionExpired:
                raise
            except Exception as exc:  # parsing is best effort
                snap.warnings.append(f"{c.code}：公告读取失败（{exc}）")
        self._fill_bodies(snap, now)
        return snap

    def _courses(self) -> list[Course]:
        data = self.ajax(
            "core_course_get_enrolled_courses_by_timeline_classification",
            {"classification": "inprogress", "limit": 0, "offset": 0, "sort": "fullname"},
        )
        out = []
        for c in data.get("courses", []):
            out.append(
                Course(
                    id=str(c["id"]),
                    code=html.unescape(c.get("shortname") or ""),
                    name=html.unescape(c.get("fullname") or c.get("fullnamedisplay") or ""),
                    url=c.get("viewurl") or f"{self.base_url}/course/view.php?id={c['id']}",
                )
            )
        return out

    def _event_to_task(self, e: dict, actionable: bool, source: str) -> Task:
        kind = {"assign": "assignment", "quiz": "quiz", "turnitintooltwo": "turnitin"}.get(
            e.get("modulename") or "", e.get("modulename") or "event"
        )
        raw_title = html.unescape(e.get("name") or "")
        cal_due = int(e.get("timesort") or e.get("timestart") or 0) or None
        due, note = cal_due, ""
        initial = parse_initial_due(raw_title)
        if initial and cal_due and initial != cal_due:
            due = initial
            note = f"Moodle 提交通道关闭：{fmt_dt(cal_due)}（延期窗口）"
        return Task(
            id=f"event:{e['id']}",
            course_id=str((e.get("course") or {}).get("id") or e.get("courseid") or ""),
            title=clean_title(raw_title),
            due=due,
            kind=kind,
            url=e.get("url") or e.get("viewurl") or "",
            actionable=actionable,
            secondary=bool(SECONDARY_DEADLINE.search(raw_title)),
            note=note,
            source=source,
        )

    def _tasks(self, course_ids: set[str], now: int, warnings: list[str]) -> list[Task]:
        tasks: dict[str, Task] = {}
        # 1) Action events: what Moodle says the student still has to do.
        after = 0
        for _ in range(20):
            args = {"timesortfrom": now - 60 * 86400, "timesortto": now + 365 * 86400, "limitnum": 50}
            if after:
                args["aftereventid"] = after
            data = self.ajax("core_calendar_get_action_events_by_timesort", args)
            events = data.get("events", [])
            for e in events:
                t = self._event_to_task(e, True, "action")
                if t.course_id in course_ids:
                    tasks[t.id] = t
            if len(events) < 50:
                break
            after = events[-1]["id"]
        # 2) Calendar months: deadlines with nothing left to do (usually already submitted).
        today = date.today()
        for offset in range(-1, 6):
            y, m = divmod(today.month - 1 + offset, 12)
            y, m = today.year + y, m + 1
            try:
                data = self.ajax(
                    "core_calendar_get_calendar_monthly_view",
                    {"year": y, "month": m, "courseid": 1, "categoryid": 0, "includenavigation": False, "mini": True, "day": 1},
                )
            except AjaxError as exc:
                warnings.append(f"日历 {y}-{m:02d} 读取失败（{exc}）")
                continue
            for week in data.get("weeks", []):
                for day in week.get("days", []):
                    for e in day.get("events", []):
                        if e.get("eventtype") not in DEADLINE_EVENT_TYPES:
                            continue
                        t = self._event_to_task(e, False, "calendar")
                        if t.course_id in course_ids and t.id not in tasks:
                            tasks[t.id] = t
        return sorted(tasks.values(), key=lambda t: (t.due is None, t.due or 0))

    def _materials(self, course: Course, state: dict) -> list[Material]:
        sections = {str(s["id"]): s for s in state.get("section", [])}
        out = []
        for cm in state.get("cm", []):
            module = cm.get("module")
            if module not in MATERIAL_MODULES or not cm.get("uservisible", True):
                continue
            sec = sections.get(str(cm.get("sectionid")))
            hidden = sec is None or bool(cm.get("stealth"))
            sec = sec or {}
            out.append(
                Material(
                    id=f"cm:{cm['id']}",
                    course_id=course.id,
                    title=html.unescape(cm.get("name") or ""),
                    kind=module,
                    url=cm.get("url") or f"{self.base_url}/mod/{module}/view.php?id={cm['id']}",
                    section=html.unescape(sec.get("title") or ""),
                    section_number=sec.get("number"),
                    downloadable=module in DOWNLOADABLE,
                    hidden=hidden,
                )
            )
        return out

    def _announcements(self, course: Course, state: dict) -> list[Announcement]:
        forums = [cm for cm in state.get("cm", []) if cm.get("module") == "forum"]
        news = [f for f in forums if ANNOUNCEMENT_NAME.search(f.get("name") or "") and str(f.get("sectionnumber")) == "0"]
        if not news:
            return []
        page = self.http.get(f"/mod/forum/view.php?id={news[0]['id']}").text()
        return parse_discussion_list(page, course.id)

    def _fill_bodies(self, snap: Snapshot, now: int) -> None:
        """Attach the text of recent announcements, fetching only ones not seen before."""
        cache_file = data_dir() / "announcement_bodies.json"
        cache = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}
        fetched = 0
        for a in snap.announcements:
            if a.id in cache:
                a.body = cache[a.id]
                continue
            if not a.posted or a.posted < now - BODY_DAYS * 86400 or fetched >= BODY_FETCH_LIMIT:
                continue
            try:
                a.body = parse_first_post(self.http.get(a.url).text())
                cache[a.id] = a.body
                fetched += 1
            except SessionExpired:
                raise
            except Exception as exc:
                snap.warnings.append(f"公告正文读取失败：{a.title}（{exc}）")
        if fetched:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---------- download ----------

    def download(self, material: Material, dest_dir: Path, known: dict | None, owners: dict | None = None) -> dict:
        owners = {} if owners is None else owners
        cmid = material.id.split(":", 1)[1]
        if material.kind == "resource":
            return self._download_resource(cmid, dest_dir, known, owners)
        if material.kind == "folder":
            folder = safe_name(material.title, "folder")[:80].rstrip(". ")
            return self._download_folder(cmid, folder, dest_dir, known, owners)
        return {"status": "skipped", "files": [], "version": ""}

    def _resource_fileurl(self, cmid: str) -> str | None:
        resp = self.http.get(f"/mod/resource/view.php?id={cmid}&redirect=1", follow=False)
        loc = resp.headers.get("Location")
        if resp.status in (301, 302, 303, 307, 308) and loc:
            resp.close()
            url = urllib.parse.urljoin(resp.url, loc)
            if self.http.is_login_page(url):
                raise SessionExpired(url)
            return url
        page = resp.text()  # some display modes render a page with the file link
        m = re.search(r'(https?://[^"\']+/pluginfile\.php/[^"\']+/mod_resource/content/[^"\']+)', page)
        return html.unescape(m.group(1)) if m else None

    def _fetch_to(self, url: str, dest_dir: Path, rel: str, owner: str, owners: dict) -> Path:
        """Download url to dest_dir/rel. Redirects to S3 are followed without the Moodle cookie."""
        target = claim_path(dest_dir, rel, owner, owners)
        resp = self.http.get(url)
        if resp.status != 200:
            resp.close()
            raise RuntimeError(f"HTTP {resp.status} for {url.split('?')[0]}")
        if "text/html" in (resp.headers.get("Content-Type") or "") and self.http.is_lms(resp.url):
            resp.close()
            raise RuntimeError("Moodle 返回的是网页而不是文件（可能没有权限）")
        return stream_to(resp, target)

    def _unchanged(self, known: dict | None, version: str, dest_dir: Path) -> bool:
        return bool(
            known
            and known.get("version") == version
            and known.get("files")
            and all(os.path.exists(long_path(dest_dir / f)) for f in known["files"])
        )

    def _download_resource(self, cmid: str, dest_dir: Path, known: dict | None, owners: dict) -> dict:
        fileurl = self._resource_fileurl(cmid)
        if not fileurl:
            return {"status": "no-file", "files": [], "version": ""}
        version = urllib.parse.urlsplit(fileurl).path  # contains the file revision number
        if self._unchanged(known, version, dest_dir):
            return {**known, "status": "unchanged"}
        # The original file name is the last segment of the pluginfile URL.
        name = urllib.parse.unquote(version.rsplit("/", 1)[-1])
        path = self._fetch_to(fileurl, dest_dir, name, f"cm:{cmid}", owners)
        return {"status": "downloaded", "files": [path.relative_to(dest_dir).as_posix()], "version": version}

    def _download_folder(self, cmid: str, folder_name: str, dest_dir: Path, known: dict | None, owners: dict) -> dict:
        page = self.http.get(f"/mod/folder/view.php?id={cmid}").text()
        urls = []
        for raw in re.findall(r'href="([^"]*/pluginfile\.php/[^"]*/mod_folder/content/[^"]*)"', page):
            u = html.unescape(raw).split("?")[0]
            if u not in urls:
                urls.append(u)
        if not urls:
            return {"status": "no-file", "files": [], "version": ""}
        version = hashlib.sha1("\n".join(sorted(urls)).encode()).hexdigest()
        if self._unchanged(known, version, dest_dir):
            return {**known, "status": "unchanged"}
        files = []
        for u in urls:
            # keep the folder's own sub-folders: .../mod_folder/content/<rev>/<sub/path/file>
            tail = urllib.parse.unquote(u.split("/mod_folder/content/", 1)[1].split("/", 1)[1])
            path = self._fetch_to(u + "?forcedownload=1", dest_dir, f"{folder_name}/{tail}", f"cm:{cmid}", owners)
            files.append(path.relative_to(dest_dir).as_posix())
        return {"status": "downloaded", "files": files, "version": version}


def parse_initial_due(title: str) -> int | None:
    m = INITIAL_DUE.search(title)
    if not m:
        return None
    day, month, year, hour, minute, ampm = m.groups()
    hour, minute = int(hour), int(minute or 0)
    if ampm:
        ampm = ampm.lower()
        if ampm == "pm" and hour != 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
    try:
        # Dates in titles are in the school's local time; the computer's time zone
        # is the best available guess.
        dt = datetime(int(year), int(month), int(day), hour, minute)
    except ValueError:
        return None
    return int(dt.timestamp())


def clean_title(title: str) -> str:
    t = DATE_PAREN.sub("", title)
    t = re.sub(r"\s+is due$", "", t.strip())
    t = re.sub(r"(\s*-\s*){2,}", " - ", t)
    return re.sub(r"\s{2,}", " ", t).strip(" -") or title


ROW_SPLIT = re.compile(r'data-region="discussion-list-item"')


def parse_discussion_list(page: str, course_id: str) -> list[Announcement]:
    out = []
    for chunk in ROW_SPLIT.split(page)[1:]:
        did = re.search(r'data-discussionid="(\d+)"', chunk)
        link = re.search(r'href="([^"]*discuss\.php\?d=\d+)"[^>]*title="([^"]*)"', chunk)
        if not (did and link):
            continue
        created = re.search(r'id="time-created-\d+"[^>]*data-timestamp="(\d+)"', chunk)
        author = re.search(r'class="mb-1 line-height-3 text-truncate">\s*([^<]+?)\s*<', chunk)
        out.append(
            Announcement(
                id=f"discussion:{did.group(1)}",
                course_id=course_id,
                title=html.unescape(link.group(2)),
                posted=int(created.group(1)) if created else None,
                author=html.unescape(author.group(1)) if author else "",
                url=html.unescape(link.group(1)),
            )
        )
    return out


def parse_first_post(page: str, limit: int = 4000) -> str:
    """Plain text of the first post on a discuss.php page."""
    m = re.search(r'class="post-content-container"[^>]*>', page)
    if not m:
        return ""
    rest = page[m.end():]
    end = rest.find('<div class="d-flex flex-wrap">')
    fragment = rest[: end if end != -1 else 20000]
    return html_to_text(fragment)[:limit]
