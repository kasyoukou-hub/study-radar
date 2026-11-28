# Changelog

## 0.5.0 — 2026-11-28

- Files study-radar removes (earlier years' leftovers, files no longer on the course page, extra copies) now go to the system recycle bin / Trash instead of being deleted for good.
- Identical files are kept once per course: when a teacher posts the same document in several weeks, only the first copy is kept and the others point to it. Existing duplicates are merged on the next `download`, which lists them.
- The weekly list has a "本周课件" section with each course's materials for the current week, linked to the downloaded files.
- `setup --auto-download on` lets `check` download new materials and say where they went (off by default).
- `setup --course-names name|short|code` chooses course folder names in the default location (course name as shown, without the academic-year bracket, or with the course code). `map --styles` shows examples.
- README: installation steps written for AI assistants.
- `download` lists the files it removed even when it stops for pending moves.

## 0.4.0 — 2026-11-27

- Section folder names are now the student's choice: `setup --folders week|title|off`. `week` gives "Week 02" (sections without a week keep a short title without numbering or trailing brackets); `title` keeps the section title as the school wrote it; `off` puts files straight into the course folder. Folders no longer start with a section number. `map --styles` shows each style using the student's own courses; the assistant asks before the first download. Replaces `--by-section` (an existing `off` setting is kept).
- Only this academic year's content is downloaded. Sections whose title carries a full date from before the start of the course's academic year (leftovers from copying an old course) and files in sections hidden from students are left out, and copies downloaded earlier are deleted by `download`, which lists them. Only files study-radar downloaded itself are deleted.
- Files that belong to no section now go to "其他文件" (was "00 未分栏目").
- When two sections of one course would get the same folder name, the later one is named after its full title.

## 0.3.1 — 2026-11-27

- `relocate` now also removes the empty folders left at the old location (for example a course folder's download sub-folder after moving files back to the output folder). The student's own folders are never removed.

## 0.3.0 — 2026-11-27

- Downloads are sorted into one folder per course section ("<number> <title>", usually teaching weeks) inside each course's materials folder; files hidden from the course page go to "99 课程页上不显示的文件". `setup --by-section on|off` (default on); `relocate` lists and moves existing files.
- When a material is replaced by a newer version with a different file name, the old copy is moved to `_旧版本` instead of staying next to the new one.
- `download` reports local files whose material is no longer on the platform (they are kept).

## 0.2.2 — 2026-11-27

- Documentation: Canvas is a regular supported platform; wording simplified.

## 0.2.1 — 2026-11-27

- School-neutral: no built-in school address (the first `setup` needs `--url`), no school names in docs or code, dates written in titles are read in the computer's time zone, example course codes are fictional.
- `update` names its backup after the version it replaces.

## 0.2.0 — 2026-11-27

- **Course folders**: `setup --course-root` downloads each course's files into the student's own course folder (matched by course code, or `--map CODE=folder`), inside a dedicated sub-folder (default `Moodle 原件`). `map` shows the mapping; `relocate` lists files to move after a change and moves them only with `--yes`.
- **Scheduled checks**: `check` syncs quietly and prints only changes and deadlines within 48 hours (also saved to `~/.study-radar/data/last_check.txt`). SKILL.md explains scheduling with the assistant's own scheduler or the operating system's.
- **Announcement text**: the body of recent announcements is fetched once and shown as an excerpt in the weekly list and in `check`.
- **Calendar export**: `ics` writes `Deadlines.ics` (also refreshed by every sync), with a reminder one day before.
- **Study pages**: `policy` searches course instruction files and downloaded docx/pptx for AI-use rules and lists PDFs to read; `setup --allow-ai/--deny-ai` records the student's decision; `study` lists this week's materials for the assistant, following `references/study-page.md`.
- **This week detection** from dates and week numbers in section titles (the LMS "current" flag is often stale).
- **Self-update**: `update` installs the latest GitHub Release into the folder the skill runs from, with a backup; git checkouts are never overwritten.
- **Canvas adapter**: token login via `sr.py token`, courses, assignments with submission state, modules, announcements and file downloads.
- **Codex and other assistants**: SKILL.md is assistant-neutral and explains Codex sandbox limits; README lists install paths; DEVELOPMENT.md for contributors.

## 0.1.0 — 2026-11-27

First release.

- Moodle sign-in in a browser window opened for the student (Edge, Chrome or Playwright Chromium); only the session cookies are kept. Expired sessions are refreshed silently when the school's single sign-on still remembers the browser.
- Collects in-progress courses, deadlines (action events plus calendar months), announcements and the course material list.
- Deadline radar (HTML): counts by urgency, the most urgent item, clashes between courses within 72 hours, next item per course, live countdown.
- Weekly list (Markdown): due this week and next, within three weeks, announcements from the last 7 days, changes since the previous sync.
- Deadlines written into titles as "Initial Due Date" are used instead of the calendar time; "EC/late" deadlines are listed separately.
- Material download keeping Moodle's original file names, following pluginfile.php redirects to pre-signed S3 links without sending the Moodle cookie; unchanged files are skipped; files with the same name get an `[id]` suffix; long Windows paths are supported.
- Canvas adapter stub with the planned API design.
