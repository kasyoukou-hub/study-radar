"""Tests for 0.2 features: weeks, course folders, relocation, ics, updater, policy, Canvas parsing."""

import io
import json
import os
import sys
import tempfile
import time
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from study_radar import ics, updater  # noqa: E402
from study_radar.config import Config  # noqa: E402
from study_radar.courses import match_course_folder, materials_dir  # noqa: E402
from study_radar.models import Course, Material, Snapshot, Task  # noqa: E402
from study_radar.naming import html_to_text  # noqa: E402
from study_radar.platforms.canvas import iso_ts, next_link  # noqa: E402
from study_radar.platforms.moodle import parse_first_post  # noqa: E402
from study_radar.policy import scan, snippets  # noqa: E402
from study_radar.weeks import current_sections, learn_week_one, start_date, week_numbers  # noqa: E402

TODAY = date(2026, 11, 27)


class WeeksTest(unittest.TestCase):
    def test_dates_and_numbers(self):
        self.assertEqual(start_date("Week 11 (week commencing 23rd November)", TODAY), date(2026, 11, 23))
        self.assertEqual(start_date("Week 3 w/c 5 Oct", TODAY), date(2026, 10, 5))
        self.assertEqual(start_date("Week 6 - 24/02/2020", TODAY), date(2020, 2, 24))
        self.assertEqual(week_numbers("Academic Weeks 13 and 14: First drafts"), [13, 14])
        self.assertEqual(week_numbers("Academic Week 08 Content Marketing"), [8])

    def test_current_from_learned_week_one(self):
        dated = [{"number": 11, "title": "Week 11 (week commencing 23rd November)", "current": False}]
        plain = [
            {"number": 12, "title": "Academic Week 10 Promotion", "current": True},
            {"number": 13, "title": "Academic Week 11 Copywriting", "current": False},
        ]
        w1 = learn_week_one([dated, plain], TODAY)
        self.assertEqual(w1, date(2026, 9, 14))
        self.assertEqual(current_sections(dated, TODAY, w1)[0], [11])
        nums, how = current_sections(plain, TODAY, w1)
        self.assertEqual(nums, [13])  # the stale "current" flag on week 10 is ignored
        self.assertIn("11", how)

    def test_fallback_flag(self):
        secs = [{"number": 2, "title": "Topic B", "current": True}]
        self.assertEqual(current_sections(secs, TODAY, None)[0], [2])


class CourseFolderTest(unittest.TestCase):
    def test_matching_and_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "AB1234 Marketing").mkdir()
            (root / "Notes about AB1234").mkdir()
            (root / "CD5678 Law").mkdir()
            found, _ = match_course_folder(root, "CD5678")
            self.assertEqual(found.name, "CD5678 Law")
            found, _ = match_course_folder(root, "AB1234")  # two contain it, one starts with it
            self.assertEqual(found.name, "AB1234 Marketing")
            self.assertIsNone(match_course_folder(root, "AB1")[0])  # too short
            cfg = Config(base_url="x", output_dir=str(root / "out"), course_root=str(root))
            d, _ = materials_dir(cfg, Course("1", "CD5678-2026", "Law"))
            self.assertEqual(d, root / "CD5678 Law" / "Moodle 原件")
            d, _ = materials_dir(cfg, Course("2", "ZZ9999", "Other"))
            self.assertEqual(d, root / "out" / "课件" / "Other")
            cfg.course_map["ZZ9999"] = str(root / "manual")
            cfg.course_subdir = ""
            self.assertEqual(materials_dir(cfg, Course("2", "ZZ9999", "Other"))[0], root / "manual")

    def test_relocate_lists_then_moves(self):
        from study_radar import download, store

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.dict(os.environ, {"STUDY_RADAR_HOME": str(root / "state")}):
                old = root / "out" / "课件" / "Law"
                old.mkdir(parents=True)
                (old / "a.pdf").write_bytes(b"x")
                store.save_manifest({"cm:1": {"version": "v", "files": ["a.pdf"], "course": "1", "dir": str(old)}})
                (root / "courses" / "CD5678 Law").mkdir(parents=True)
                cfg = Config(base_url="x", output_dir=str(root / "out"), course_root=str(root / "courses"), folders="week")
                mat = Material("cm:1", "1", "Slides", "resource", section="Week 3 (w/c 5 Oct)", section_number=3, downloadable=True)
                snap = Snapshot("moodle", "x", 0, courses=[Course("1", "CD5678", "Law")], materials=[mat])
                plan = download.relocate(snap, cfg, dry_run=True)
                self.assertEqual(len(plan), 1)
                self.assertTrue((old / "a.pdf").exists())  # dry run moves nothing
                download.relocate(snap, cfg, dry_run=False, log=lambda *_: None)
                new = root / "courses" / "CD5678 Law" / "Moodle 原件" / "Week 03" / "a.pdf"
                self.assertTrue(new.exists())
                self.assertFalse(old.exists())  # emptied download folder removed
                self.assertEqual(store.load_manifest()["cm:1"]["dir"], str(new.parent))
                # switching section folders off moves it back up, and the empty week folder goes
                cfg.folders = "off"
                download.relocate(snap, cfg, dry_run=False, log=lambda *_: None)
                self.assertTrue((root / "courses" / "CD5678 Law" / "Moodle 原件" / "a.pdf").exists())
                self.assertFalse(new.parent.exists())
                self.assertTrue((root / "courses" / "CD5678 Law" / "Moodle 原件").exists())

    def test_moving_out_of_course_folders_cleans_up(self):
        from study_radar import download, store

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.dict(os.environ, {"STUDY_RADAR_HOME": str(root / "state")}):
                course = root / "courses" / "CD5678 Law"
                week = course / "Moodle 原件" / "Week 03"
                week.mkdir(parents=True)
                (week / "a.pdf").write_bytes(b"x")
                (course / "my notes.md").write_text("mine")
                store.save_manifest({"cm:1": {"version": "v", "files": ["a.pdf"], "course": "1", "dir": str(week)}})
                cfg = Config(base_url="x", output_dir=str(root / "out"), folders="week")  # no course root any more
                mat = Material("cm:1", "1", "Slides", "resource", section="Week 3", section_number=3, downloadable=True)
                snap = Snapshot("moodle", "x", 0, courses=[Course("1", "CD5678", "Law")], materials=[mat])
                download.relocate(snap, cfg, dry_run=False, log=lambda *_: None)
                self.assertTrue((root / "out" / "课件" / "Law" / "Week 03" / "a.pdf").exists())
                self.assertFalse((course / "Moodle 原件").exists())  # emptied download folder removed
                self.assertTrue((course / "my notes.md").exists())  # the student's own folder untouched

    def test_section_folder_names(self):
        from study_radar.download import OTHER_DIR, section_folder, section_label

        wk = Material("cm:1", "1", "x", "resource", section="Week 11:  Trade", section_number=11)
        self.assertEqual(section_folder(wk, style="week"), "Week 11")
        self.assertEqual(section_folder(wk, style="title"), "Week 11_ Trade")
        self.assertEqual(section_label("1.2 Term 01: Week 02 (2026, SEP 21 – 25)", "title"), "1.2 Term 01_ Week 02 (2026, SEP 21 – 25)")

        for title, want in [
            ("Academic Week 02 Class introductions (21-25 September 2026)", "Week 02"),
            ("1.10 Term 01: Week 10 (2026, NOV 16 – NOV 20) Content Analysis", "Week 10"),
            ("Week 6(week commencing 19th October)", "Week 06"),
            ("Weeks 7 and 8: Reading", "Week 07-08"),
            ("Assessment Information (2026-2027)", "Assessment Information"),
            ("01 General", "General"),
            ("MODULE ASSESSMENT INFORMATION", "MODULE ASSESSMENT INFORMATION"),
        ]:
            self.assertEqual(section_label(title, "week"), want, title)
        course = Course("1", "AB1", "x", sections=[
            {"number": 6, "title": "Week 6 (week commencing 19th October)"},
            {"number": 20, "title": "Week 6 (19) - 24/02/2020 - 28/02/2020"},
        ])
        self.assertEqual(section_folder(Material("cm:2", "1", "x", "resource", section="Week 6", section_number=6), course, "week"), "Week 06")
        # a second section with the same name is named after its full title instead
        self.assertEqual(section_folder(Material("cm:3", "1", "x", "resource", section="Week 6", section_number=20), course, "week"), "Week 6 (19) - 24_02_2020 - 28_02_2020")
        same = Course("1", "AB1", "x", sections=[{"number": 1, "title": "Readings"}, {"number": 2, "title": "Readings"}])
        self.assertEqual(section_folder(Material("cm:4", "1", "x", "resource", section_number=2), same, "title"), "Readings 第 2 个同名栏目")
        self.assertEqual(section_folder(Material("cm:1", "1", "x", "resource")), OTHER_DIR)

    def test_keep_current_year_only(self):
        from study_radar.current import academic_year_start, is_old_section, keep_current

        c = Course("1", "M22870-2026/27-SMSEP", "Trade (2026/27)", sections=[
            {"number": 6, "title": "Week 6(week commencing 19th October)"},
            {"number": 7, "title": "Past papers 2025"},
            {"number": 20, "title": "Week 6 (19) - 24/02/2020 - 28/02/2020"},
            {"number": 21, "title": "Revision (7 June 2027)"},
        ])
        start = academic_year_start(c, date(2026, 11, 27))
        self.assertEqual(start, date(2026, 8, 1))
        self.assertTrue(is_old_section("Week 6 (19) - 24/02/2020 - 28/02/2020", start))
        self.assertTrue(is_old_section("Week 3 (12 October 2025)", start))
        self.assertFalse(is_old_section("Past papers 2025", start))  # a year alone is not a date
        self.assertFalse(is_old_section("Revision (7 June 2027)", start))
        mats = [
            Material("cm:1", "1", "a", "resource", section_number=6),
            Material("cm:2", "1", "b", "resource", section_number=20),
            Material("cm:3", "1", "c", "resource", hidden=True),
            Material("cm:4", "1", "d", "resource", section_number=7),
        ]
        snap = keep_current(Snapshot("moodle", "x", int(time.mktime((2026, 11, 27, 12, 0, 0, 0, 0, -1))), courses=[c], materials=mats))
        self.assertEqual([m.id for m in snap.materials], ["cm:1", "cm:4"])
        self.assertEqual(snap.excluded, ["cm:2", "cm:3"])
        self.assertEqual([s["number"] for s in c.sections], [6, 7, 21])

    def test_left_out_files_are_deleted(self):
        from study_radar import download, store

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.dict(os.environ, {"STUDY_RADAR_HOME": str(root / "state")}):
                old = root / "out" / "课件" / "Law" / "其他文件"
                old.mkdir(parents=True)
                (old / "old.pdf").write_bytes(b"x")
                keep = root / "out" / "课件" / "Law" / "Week 03"
                keep.mkdir(parents=True)
                (keep / "mine.docx").write_bytes(b"student's own file")
                store.save_manifest({"cm:9": {"version": "v", "files": ["old.pdf"], "course": "1", "dir": str(old)}})
                cfg = Config(base_url="x", output_dir=str(root / "out"), folders="week")
                snap = Snapshot("moodle", "x", 0, courses=[Course("1", "CD5678", "Law")], excluded=["cm:9"])
                self.assertEqual(len(download.remove_excluded(snap, cfg)), 1)
                self.assertTrue((old / "old.pdf").exists())  # dry run deletes nothing
                with mock.patch("study_radar.download.move_to_trash", side_effect=lambda q: os.remove(q) or True):
                    download.remove_excluded(snap, cfg, dry_run=False)
                self.assertFalse(old.exists())  # file and emptied folder gone
                self.assertTrue((keep / "mine.docx").exists())  # files it did not download are untouched
                self.assertNotIn("cm:9", store.load_manifest())

    def test_folder_setting(self):
        self.assertEqual(Config().folder_style, "title")  # not chosen yet
        self.assertEqual(Config(folders="week").folder_style, "week")
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"STUDY_RADAR_HOME": tmp}):
                from study_radar.config import config_path, load_config

                config_path().write_text(json.dumps({"base_url": "x", "by_section": False}), encoding="utf-8")
                self.assertEqual(load_config().folder_style, "off")  # 0.3.x setting carried over

    def test_superseded_file_goes_to_old_versions(self):
        from study_radar.download import OLD_DIR, _archive_superseded

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Moodle 原件"
            week = root / "05 Week 5"
            week.mkdir(parents=True)
            (week / "Slides v1.pdf").write_bytes(b"old")
            (week / "Slides v2.pdf").write_bytes(b"new")
            known = {"files": ["Slides v1.pdf"], "dir": str(week)}
            n = _archive_superseded(known, ["Slides v2.pdf"], week, root, log=lambda *_: None)
            self.assertEqual(n, 1)
            self.assertFalse((week / "Slides v1.pdf").exists())
            self.assertEqual((root / OLD_DIR / "Slides v1.pdf").read_bytes(), b"old")
            # same name overwritten in place: nothing to archive
            self.assertEqual(_archive_superseded({"files": ["Slides v2.pdf"], "dir": str(week)}, ["Slides v2.pdf"], week, root, log=lambda *_: None), 0)


class IcsTest(unittest.TestCase):
    def test_render(self):
        now = int(time.time())
        snap = Snapshot(
            "moodle",
            "x",
            now,
            courses=[Course("1", "AB1234-26", "Course A")],
            tasks=[
                Task("event:1", "1", "Essay, part 1; final", now + 86400, url="https://lms/x"),
                Task("event:2", "1", "EC/late Essay", now + 9 * 86400, secondary=True),
                Task("event:3", "1", "No date", None),
            ],
        )
        text = ics.render(snap, now=now)
        self.assertIn("BEGIN:VCALENDAR", text)
        self.assertEqual(text.count("BEGIN:VEVENT"), 1)
        self.assertIn("SUMMARY:[AB1234] Essay\\, part 1\\; final", text)
        self.assertIn("TRIGGER:-P1D", text)
        self.assertTrue(all(len(line.encode()) <= 75 for line in text.split("\r\n")))
        self.assertEqual(ics.render(snap, include_secondary=True, now=now).count("BEGIN:VEVENT"), 2)


class UpdaterTest(unittest.TestCase):
    def test_versions(self):
        self.assertGreater(updater.parse_version("v0.10.0"), updater.parse_version("0.9.3"))
        self.assertEqual(updater.parse_version("0.2.0"), (0, 2, 0))

    def test_refuses_git_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            with self.assertRaises(RuntimeError):
                updater.apply({"zip": "https://example.invalid/x.zip"}, Path(tmp))

    def test_apply_replaces_only_target(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("study-radar/SKILL.md", "new")
            z.writestr("study-radar/sr.py", "new")
            z.writestr("study-radar/study_radar/__init__.py", "new")

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "skills" / "study-radar"
            target.mkdir(parents=True)
            (target / "SKILL.md").write_text("old")
            (target / "obsolete.txt").write_text("old")
            sibling = Path(tmp) / "skills" / "other-skill"
            sibling.mkdir()
            with mock.patch.dict(os.environ, {"STUDY_RADAR_HOME": str(Path(tmp) / "state")}), mock.patch.object(
                updater, "_get", lambda url, accept="": Resp(buf.getvalue())
            ):
                backup = updater.apply({"zip": "https://example.invalid/x.zip"}, target, log=lambda *_: None)
            self.assertEqual((target / "SKILL.md").read_text(), "new")
            self.assertFalse((target / "obsolete.txt").exists())
            self.assertEqual((backup / "SKILL.md").read_text(), "old")
            self.assertTrue(sibling.exists())


class PolicyTest(unittest.TestCase):
    def test_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "course"
            mats = folder / "Moodle 原件"
            mats.mkdir(parents=True)
            (folder / "CLAUDE.md").write_text("Students may use AI tools for planning only.", encoding="utf-8")
            with zipfile.ZipFile(mats / "Brief.docx", "w") as z:
                z.writestr("word/document.xml", "<w:p><w:t>Use of generative tools must be declared.</w:t></w:p>")
            (mats / "Assessment handbook.pdf").write_bytes(b"%PDF")
            res = scan(folder, mats)
            files = [Path(f["file"]).name for f in res["found"]]
            self.assertIn("CLAUDE.md", files)
            self.assertIn("Brief.docx", files)
            self.assertEqual([Path(u).name for u in res["unread_likely"]], ["Assessment handbook.pdf"])
        self.assertEqual(snippets("He said nothing about it."), [])


class ParsingTest(unittest.TestCase):
    def test_first_post(self):
        page = '<div id="post-content-1" class="post-content-container"><p>Hello &amp; welcome</p><ul><li>One</li></ul></div><div class="d-flex flex-wrap">x'
        self.assertEqual(parse_first_post(page), "Hello & welcome\n• One")

    def test_html_to_text(self):
        self.assertEqual(html_to_text("<p>a<br>b</p><script>x</script>"), "a\nb")

    def test_canvas_helpers(self):
        link = '<https://c/api/v1/courses?page=2>; rel="next", <https://c/api/v1/courses?page=5>; rel="last"'
        self.assertEqual(next_link(link), "https://c/api/v1/courses?page=2")
        self.assertIsNone(next_link('<https://c/x>; rel="last"'))
        self.assertEqual(iso_ts("2026-12-01T12:00:00Z"), 1796126400)


if __name__ == "__main__":
    unittest.main()
