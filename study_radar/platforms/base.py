"""The adapter contract. A new LMS only needs to implement this class."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from ..models import Material, Snapshot


class Platform(ABC):
    name: str = ""

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    @abstractmethod
    def ensure_login(self, interactive: bool = True) -> None:
        """Make sure there is a working session; may open a browser for the student."""

    @abstractmethod
    def status(self) -> dict:
        """Cheap check: is the saved session still valid? Returns details for display."""

    @abstractmethod
    def collect(self, hidden: list[str] | None = None) -> Snapshot:
        """Fetch courses (with sections), tasks with deadlines, announcements and the
        material list. `hidden` holds code/name fragments of courses to leave out."""

    @abstractmethod
    def download(self, material: Material, dest_dir: Path, known: dict | None, owners: dict | None = None) -> dict:
        """Download one material into dest_dir keeping the LMS file name(s).

        `known` is the manifest entry from the previous run (or None). `owners` maps
        lower-cased file paths to the material id that wrote them, so two materials
        with the same file name do not overwrite each other. Returns the new manifest
        entry: {"version": str, "files": [relative paths], "status": str}.
        """
