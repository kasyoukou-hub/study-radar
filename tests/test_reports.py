"""Parsing and report generation on synthetic data."""

import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from study_radar import radar, weekly  # noqa: E402
from study_radar.models import Announcement, Course, Material, Snapshot, Task  # noqa: E402
from study_radar.naming import claim_path  # noqa: E402
from study_radar.platforms.moodle import clean_title, parse_discussion_list, parse_initial_due  # noqa: E402
from study_radar.store import diff  # noqa: E402

DAY = 86400


class TitleTest(unittest.TestCase):
    def test_initial_due(self):
        t = "Item 2 - Essay (CW) - (Initial Due Date: 16.12.2026 12:00pm | 48hr Extension: 18.12.2026 12:00pm) - Part 1"
        ts = parse_initial_due(t)
        self.assertIsNotNone(ts)
        from datetime import datetime

        self.assertEqual(datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M"), "2026-12-16 12:00")
        self.assertEqual(clean_title(t), "Item 2 - Essay (CW) - Part 1")

    def test_no_initial_due(self):
        self.assertIsNone(parse_initial_due("Computer based Exam closes"))
        self.assertEqual(clean_title("Item 1 - Set exercise is due"), "Item 1 - Set exercise")


class ForumTest(unittest.TestCase):
    def test_parse(self):
        page = """
        <tr class="discussion" data-region="discussion-list-item" data-discussionid="11">
          <a class="w-100 h-100 d-block" href="https://lms.example/mod/forum/discuss.php?d=11" title="Room change &amp; reading">Room change</a>
          <div class="mb-1 line-height-3 text-truncate">Dr Example</div>
          <time id="time-created-11" data-timestamp="1790000000">x</time>
        </tr>"""
        items = parse_discussion_list(page, "5")
        self.assertEqual(len(items), 1)
        a = items[0]
        self.assertEqual((a.id, a.title, a.author, a.posted), ("discussion:11", "Room change & reading", "Dr Example", 1790000000))


class NamingTest(unittest.TestCase):
    def test_same_name_gets_id(self):
        owners = {}
        a = claim_path(Path("d"), "Week 1.docx", "cm:1", owners)
        b = claim_path(Path("d"), "Week 1.docx", "cm:2", owners)
        a2 = claim_path(Path("d"), "Week 1.docx", "cm:1", owners)
        self.assertEqual(a.name, "Week 1.docx")
        self.assertEqual(b.name, "Week 1 [2].docx")
        self.assertEqual(a2, a)

    def test_windows_characters(self):
        self.assertEqual(claim_path(Path("d"), 'a:b?.pdf', "cm:1", {}).name, "a_b_.pdf")


def snapshot(now):
    return Snapshot(
        platform="moodle",
        base_url="https://lms.example",
        fetched_at=now,
        courses=[Course("1", "AAA101-2026", "Course A"), Course("2", "BBB202-2026", "Course B")],
        tasks=[
            Task("event:1", "1", "Essay", now + 1 * DAY),
            Task("event:2", "2", "Report", now + 2 * DAY),
            Task("event:3", "2", "EC/late Report", now + 9 * DAY, secondary=True),
            Task("event:4", "1", "Quiz", now - DAY, actionable=False),
            Task("event:5", "1", "Reading log", None),
        ],
        announcements=[Announcement("discussion:1", "1", "Welcome", now - DAY)],
        materials=[Material("cm:1", "1", "Slides", "resource", downloadable=True)],
    )


class ReportTest(unittest.TestCase):
    def test_radar(self):
        now = int(time.time())
        page = radar.render(snapshot(now), now)
        self.assertIn("最急的一件", page)
        self.assertIn("撞期提醒", page)  # Essay and Report are 1 day apart, different courses
        self.assertIn("EC / 延期截止日期", page)
        self.assertIn("没有日期", page)
        self.assertIn("<b>AAA101</b>", page)

    def test_weekly_and_diff(self):
        now = int(time.time())
        prev = snapshot(now)
        prev.fetched_at = now - DAY
        cur = snapshot(now)
        cur.tasks.append(Task("event:6", "2", "Presentation", now + 3 * DAY))
        cur.tasks[0].due += 3600
        cur.materials.append(Material("cm:2", "1", "Week 2 slides", "resource", downloadable=True))
        ch = diff(prev, cur)
        self.assertEqual([t.title for t in ch.new_tasks], ["Presentation"])
        self.assertEqual([t.title for t, _ in ch.moved_tasks], ["Essay"])
        self.assertEqual([m.title for m in ch.new_materials], ["Week 2 slides"])
        text = weekly.render(cur, ch, now)
        self.assertIn("新增截止", text)
        self.assertIn("截止时间改了", text)
        self.assertIn("Welcome", text)
        self.assertIn("待确认", text)

    def test_first_run(self):
        now = int(time.time())
        self.assertTrue(diff(None, snapshot(now)).first_run)


if __name__ == "__main__":
    unittest.main()
