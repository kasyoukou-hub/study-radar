"""Find what a course says about using AI, before the assistant reads its materials.

Searches (1) instruction/readme files at the top of the student's own course
folder, if one is mapped, and (2) the text of downloaded .docx/.pptx/.txt/.md
files. PDFs and other formats cannot be searched without extra libraries, so they
are listed for the assistant to read itself. The decision always stays with the
student.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from .naming import long_path

AI_TERMS = re.compile(
    r"\b(AI|GenAI|Gen AI|A\.I\.|artificial intelligence|generative|ChatGPT|Copilot|large language models?|LLMs?|chatbots?)\b"
)
INSTRUCTION_FILES = ("CLAUDE.md", "AGENTS.md", "README.md", "README.txt")
LIKELY_POLICY = re.compile(r"brief|handbook|assessment|guid|criteria|policy|module (info|overview)", re.I)
MAX_HITS_PER_FILE = 4


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(long_path(path)) as z:
        parts = [n for n in z.namelist() if re.match(r"word/(document|footnotes|endnotes)\d*\.xml$", n)]
        xml = " ".join(z.read(n).decode("utf-8", "replace") for n in parts)
    xml = re.sub(r"</w:p>", "\n", xml)
    return re.sub(r"<[^>]+>", "", xml)


def _pptx_text(path: Path) -> str:
    with zipfile.ZipFile(long_path(path)) as z:
        slides = sorted(n for n in z.namelist() if re.match(r"ppt/(slides|notesSlides)/\w+\d+\.xml$", n))
        xml = " ".join(z.read(n).decode("utf-8", "replace") for n in slides)
    xml = re.sub(r"</a:p>", "\n", xml)
    return re.sub(r"<[^>]+>", "", xml)


def file_text(path: Path) -> str | None:
    ext = path.suffix.lower()
    try:
        if ext == ".docx":
            return _docx_text(path)
        if ext == ".pptx":
            return _pptx_text(path)
        if ext in (".txt", ".md"):
            return Path(long_path(path)).read_text(encoding="utf-8", errors="replace")
    except (zipfile.BadZipFile, OSError, KeyError):
        return None
    return None


def snippets(text: str, width: int = 220) -> list[str]:
    out = []
    for m in AI_TERMS.finditer(text):
        s = max(0, m.start() - width)
        e = min(len(text), m.end() + width)
        snip = re.sub(r"\s+", " ", text[s:e]).strip()
        if not any(snip[:60] in o for o in out):
            out.append(snip)
        if len(out) >= MAX_HITS_PER_FILE:
            break
    return out


def scan(course_folder: Path | None, materials: Path | None) -> dict:
    found: list[dict] = []
    unread: list[str] = []
    if course_folder and course_folder.is_dir():
        for name in INSTRUCTION_FILES:
            p = course_folder / name
            if p.exists():
                hits = snippets(p.read_text(encoding="utf-8", errors="replace"))
                found.append({"file": str(p), "kind": "课程说明文件", "snippets": hits})
    if materials and materials.is_dir():
        for p in sorted(materials.rglob("*")):
            if not p.is_file():
                continue
            text = file_text(p)
            if text is None:
                if p.suffix.lower() in (".pdf", ".doc", ".ppt") and LIKELY_POLICY.search(p.name):
                    unread.append(str(p))
                continue
            hits = snippets(text)
            if hits:
                found.append({"file": str(p), "kind": "课件", "snippets": hits})
    return {"found": found, "unread_likely": unread}
