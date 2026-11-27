# Developing study-radar

Notes for people (and AI assistants such as Claude Code or Codex) working on this repository.

## Layout

```
SKILL.md                  instructions the assistant reads when the skill triggers
references/               extra material SKILL.md points to (study page template)
sr.py                     entry point: py -3 sr.py <command>
study_radar/
  __init__.py             APP_NAME, REPO, __version__  (the only place the name and repo live, besides SKILL.md)
  cli.py                  commands and exit codes
  config.py               ~/.study-radar paths and the Config dataclass
  models.py               platform-neutral data: Course, Task, Announcement, Material, Snapshot
  platforms/base.py       the adapter contract (ensure_login, status, collect, download)
  platforms/moodle.py     Moodle 4.x adapter (AJAX endpoints + light HTML parsing)
  platforms/canvas.py     Canvas REST adapter (experimental)
  http.py                 urllib client; redirects followed by hand so LMS cookies/tokens never leave the LMS host
  browser_login.py        Playwright login window (Edge/Chrome/Chromium) with a persistent profile
  radar.py weekly.py ics.py   reports
  download.py courses.py naming.py   downloads, course-folder mapping, file names
  weeks.py study.py policy.py        "this week" detection, study-page input, AI-policy search
  updater.py              self-update from GitHub Releases
tests/                    unittest, no network (local fake servers only)
```

## Rules

- Standard library only, plus `playwright` for the Moodle login window. Do not add dependencies lightly: students install this on their own laptops.
- Never handle passwords, MFA codes or tokens on the student's behalf. Moodle login happens in a visible browser window; Canvas tokens are typed by the student into `sr.py token`.
- Read-only towards the LMS.
- Personal data (sessions, tokens, snapshots) lives in `~/.study-radar` only, never in the repository or the skill folder. Do not use `%LOCALAPPDATA%` on Windows: MSIX-packaged assistants (e.g. Claude desktop) get AppData writes redirected.
- Keep the original file names of downloads. Never move or delete a student's files without listing them first (`relocate` is a dry run unless `--yes`).
- Keep SKILL.md assistant-neutral: no features that only one assistant has, or describe a fallback.
- Use generic wording in code, docs and tests; no real student data in fixtures.

## Tests

```
py -3 -m unittest discover -s tests
```

Moodle behaviour was established against a real Moodle 4.5 site. Useful findings:

- AJAX that works for students there: `core_course_get_enrolled_courses_by_timeline_classification`, `core_calendar_get_action_events_by_timesort`, `core_calendar_get_calendar_monthly_view`, `core_courseformat_get_state`. Not exposed: `core_course_get_contents`, `mod_assign_*`, `mod_forum_*`, `core_webservice_get_site_info`.
- `mod/resource/view.php?id=X&redirect=1` → 303 `pluginfile.php/...` (the URL's last segment is the original file name; the path includes the revision number) → 303 pre-signed S3 URL, which must be fetched without the Moodle cookie.
- The "current section" flag is often stale; see `weeks.py`.

## Releasing

1. Bump `__version__` in `study_radar/__init__.py`, add a CHANGELOG entry, run the tests, commit.
2. `git tag vX.Y.Z && git push origin main --tags`
3. `git archive --format=zip --prefix=study-radar/ -o dist/study-radar-X.Y.Z.zip vX.Y.Z`
4. Create a GitHub Release for the tag and attach the zip (its name must start with `study-radar` and end in `.zip`, which `sr.py update` looks for).
