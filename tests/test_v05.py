"""0.5.0: recycle bin, identical files kept once, this week's materials, course folder names."""

import os
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from study_radar.config import Config  # noqa: E402
from study_radar.models import Course, Material, Snapshot  # noqa: E402


def fake_trash(path) -> bool:
    """Stand-in for the recycle bin so tests never touch the real one."""
    os.remove(path)
    return True


class FakePlatform:
    """Writes fixed bytes for each material, like a platform download would."""

    def __init__(self, contents: dict):
        self.contents = contents

    def download(self, m, dest, known, owners):
        if known and known.get("version") == "v" and all(os.path.exists(dest / f) for f in known["files"]):
            return {**known, "status": "unchanged"}
        dest.mkdir(parents=True, exist_ok=True)
        name = f"{m.title}.pdf"
        (dest / name).write_bytes(self.contents[m.id])
        return {"status": "downloaded", "files": [name], "version": "v"}

    def ensure_login(self, interactive=False):
        pass


class SameContentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"STUDY_RADAR_HOME": str(self.root / "state")})
        self.env.start()
        self.trash = mock.patch("study_radar.download.move_to_trash", side_effect=fake_trash)
        self.trash.start()

    def tearDown(self):
        self.trash.stop()
        self.env.stop()
        self.tmp.cleanup()

    def _snap(self):
        course = Course("1", "AB1234", "Law", sections=[{"number": 2, "title": "Week 2"}, {"number": 5, "title": "Week 5"}])
        mats = [
            Material("cm:1", "1", "Tasks", "resource", section="Week 2", section_number=2, downloadable=True),
            Material("cm:2", "1", "Tasks again", "resource", section="Week 5", section_number=5, downloadable=True),
            Material("cm:3", "1", "Slides", "resource", section="Week 5", section_number=5, downloadable=True),
        ]
        return Snapshot("moodle", "x", 0, courses=[course], materials=mats)

    def test_identical_download_is_kept_once(self):
        from study_radar import download, store

        cfg = Config(base_url="x", output_dir=str(self.root / "out"), folders="week")
        snap = self._snap()
        p = FakePlatform({"cm:1": b"same", "cm:2": b"same", "cm:3": b"other"})
        res = download.run(p, snap, cfg, log=lambda *_: None)
        week2 = self.root / "out" / "课件" / "Law" / "Week 02"
        week5 = self.root / "out" / "课件" / "Law" / "Week 05"
        self.assertTrue((week2 / "Tasks.pdf").exists())
        self.assertFalse((week5 / "Tasks again.pdf").exists())
        self.assertTrue((week5 / "Slides.pdf").exists())
        self.assertEqual(res["counts"]["duplicates"], 1)
        self.assertEqual(store.load_manifest()["cm:2"]["files"], [str(week2 / "Tasks.pdf")])
        # next run: the reference counts as unchanged, nothing is downloaded again
        res = download.run(p, snap, cfg, log=lambda *_: None)
        self.assertEqual(res["counts"]["downloaded"], 0)
        self.assertEqual(res["counts"]["unchanged"], 3)

    def test_existing_duplicates_are_merged(self):
        from study_radar import download, store

        cfg = Config(base_url="x", output_dir=str(self.root / "out"), folders="week")
        week2 = self.root / "out" / "课件" / "Law" / "Week 02"
        week5 = self.root / "out" / "课件" / "Law" / "Week 05"
        week2.mkdir(parents=True)
        week5.mkdir(parents=True)
        (week2 / "Tasks.pdf").write_bytes(b"same")
        (week5 / "Tasks [2].pdf").write_bytes(b"same")
        store.save_manifest({
            "cm:1": {"version": "v", "files": ["Tasks.pdf"], "course": "1", "dir": str(week2)},
            "cm:2": {"version": "v", "files": ["Tasks [2].pdf"], "course": "1", "dir": str(week5)},
        })
        out = download.dedupe_existing(self._snap(), cfg, log=lambda *_: None)
        self.assertEqual(len(out["_merged"]), 1)
        self.assertFalse(week5.exists())  # the extra copy went to the bin, the empty week folder too
        self.assertTrue((week2 / "Tasks.pdf").exists())

    def test_removed_files_go_to_recycle_bin(self):
        from study_radar import download, store

        cfg = Config(base_url="x", output_dir=str(self.root / "out"))
        d = self.root / "out" / "课件" / "Law" / "其他文件"
        d.mkdir(parents=True)
        (d / "old.pdf").write_bytes(b"x")
        store.save_manifest({"cm:9": {"version": "v", "files": ["old.pdf"], "course": "1", "dir": str(d)}})
        snap = Snapshot("moodle", "x", 0, courses=[Course("1", "AB1234", "Law")], excluded=["cm:9"])
        with mock.patch("study_radar.download.move_to_trash", return_value=False):
            self.assertEqual(download.remove_excluded(snap, cfg, dry_run=False), [])
        self.assertTrue((d / "old.pdf").exists())  # bin unavailable: file stays, retried later
        self.assertIn("cm:9", store.load_manifest())
        self.assertEqual(len(download.remove_excluded(snap, cfg, dry_run=False)), 1)
        self.assertNotIn("cm:9", store.load_manifest())


class WeeklyMaterialsTest(unittest.TestCase):
    def test_this_week_section_links_files(self):
        from study_radar import weekly

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            week = out / "课件" / "Law" / "Week 11"
            week.mkdir(parents=True)
            (week / "Slides.pptx").write_bytes(b"x")
            course = Course("1", "AB1234", "Law", sections=[{"number": 11, "title": "Week 11 (week commencing 23rd November)"}])
            mats = [
                Material("cm:1", "1", "Slides", "resource", section_number=11, downloadable=True),
                Material("cm:2", "1", "Reading", "url", url="https://example.org/r", section_number=11),
                Material("cm:3", "1", "Workbook", "resource", section_number=11, downloadable=True),
            ]
            snap = Snapshot("moodle", "x", 0, courses=[course], materials=mats)
            manifest = {"cm:1": {"files": ["Slides.pptx"], "dir": str(week)}}
            lines = weekly.this_week_materials(snap, out, manifest, date(2026, 11, 25))
            text = "\n".join(lines)
            self.assertIn("[Slides.pptx](<课件/Law/Week 11/Slides.pptx>)", text)
            self.assertIn("[Reading](https://example.org/r)", text)
            self.assertIn("Workbook", text)
            self.assertIn("还没下载", text)
            self.assertEqual(weekly.this_week_materials(snap, out, manifest, date(2027, 3, 1)), [])


class CourseNamesTest(unittest.TestCase):
    def test_styles(self):
        from study_radar.courses import course_folder_name, materials_dir

        c = Course("1", "M22596-2026/27-SMSEP", "Business Communication 3 (2026/27)")
        self.assertEqual(course_folder_name(c, "name"), "Business Communication 3 (2026_27)")
        self.assertEqual(course_folder_name(c, "short"), "Business Communication 3")
        self.assertEqual(course_folder_name(c, "code"), "M22596 Business Communication 3")
        self.assertEqual(course_folder_name(Course("2", "X1", "Law (Advanced)"), "short"), "Law (Advanced)")
        cfg = Config(base_url="x", output_dir="/o", course_names="code")
        self.assertEqual(materials_dir(cfg, c)[0].name, "M22596 Business Communication 3")


class TrashTest(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "would use the real Windows recycle bin")
    def test_freedesktop_trash(self):
        from study_radar.naming import move_to_trash

        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.txt"
            f.write_text("x")
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": tmp}), mock.patch("sys.platform", "linux"):
                self.assertTrue(move_to_trash(f))
            self.assertFalse(f.exists())
            self.assertTrue((Path(tmp) / "Trash" / "files" / "a.txt").exists())


if __name__ == "__main__":
    unittest.main()
