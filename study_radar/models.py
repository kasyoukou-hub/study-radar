"""Platform-neutral data model. Every adapter (Moodle, later Canvas) fills these."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field


@dataclass
class Course:
    id: str
    code: str  # short name, e.g. ABC123-2026/27-SEM1
    name: str  # full name
    url: str = ""
    # Course sections/modules in order: {"number": int, "title": str, "current": bool}
    sections: list = field(default_factory=list)

    @property
    def short(self) -> str:
        """First token of the short name, e.g. ABC123 from ABC123-2026/27-SEM1."""
        m = re.match(r"[A-Za-z0-9]+", self.code or "")
        return m.group(0) if m else (self.code or self.name)


@dataclass
class Task:
    """Something with (or expected to have) a deadline: assignment, quiz, Turnitin, event."""

    id: str
    course_id: str
    title: str
    due: int | None  # unix timestamp, None when the LMS gives no date
    kind: str = "assignment"  # assignment / quiz / turnitin / event / other
    url: str = ""
    actionable: bool = True  # False when the LMS says nothing is left to do
    secondary: bool = False  # e.g. an "EC/late" deadline that only applies with an approved extension
    note: str = ""  # extra detail shown next to the date, e.g. the extension cut-off
    source: str = ""  # which LMS endpoint produced it (for debugging)


@dataclass
class Announcement:
    id: str
    course_id: str
    title: str
    posted: int | None
    author: str = ""
    url: str = ""
    excerpt: str = ""
    body: str = ""  # plain-text body of the first post, when fetched


@dataclass
class Material:
    id: str
    course_id: str
    title: str
    kind: str  # resource / folder / url / page / ...
    url: str = ""
    section: str = ""
    section_number: int | None = None
    downloadable: bool = False
    hidden: bool = False  # reachable by link but not shown on the course page


@dataclass
class Snapshot:
    platform: str
    base_url: str
    fetched_at: int
    courses: list[Course] = field(default_factory=list)
    tasks: list[Task] = field(default_factory=list)
    announcements: list[Announcement] = field(default_factory=list)
    materials: list[Material] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Materials left out as earlier years' leftovers or not shown on the course page.
    excluded: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Snapshot":
        return cls(
            platform=d["platform"],
            base_url=d["base_url"],
            fetched_at=d["fetched_at"],
            courses=[Course(**x) for x in d.get("courses", [])],
            tasks=[Task(**x) for x in d.get("tasks", [])],
            announcements=[Announcement(**x) for x in d.get("announcements", [])],
            materials=[Material(**x) for x in d.get("materials", [])],
            warnings=list(d.get("warnings", [])),
            excluded=list(d.get("excluded", [])),
        )

    def course(self, course_id: str) -> Course | None:
        return next((c for c in self.courses if c.id == course_id), None)
