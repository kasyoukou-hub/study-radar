"""End-to-end Canvas adapter test against a fake Canvas server (no real school needed)."""

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SEEN = []


class FakeCanvas(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, data, link=None):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        if link:
            self.send_header("Link", link)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        host = self.headers.get("Host", "").split(":")[0]
        auth = self.headers.get("Authorization")
        SEEN.append((host, self.path.split("?")[0], auth))
        port = self.server.server_address[1]
        base = f"http://127.0.0.1:{port}"
        p = self.path
        if host == "localhost":  # the "storage" host
            if auth:
                self.send_response(400)
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"slides")
            return
        if auth != "Bearer test-token":
            self.send_response(401)
            self.end_headers()
            return
        if p.startswith("/api/v1/users/self"):
            return self._json({"id": 9})
        if p.startswith("/api/v1/courses?") and "page=2" not in p:
            return self._json(
                [{"id": 1, "name": "Marketing", "course_code": "MKT101"}],
                link=f'<{base}/api/v1/courses?enrollment_state=active&page=2>; rel="next"',
            )
        if p.startswith("/api/v1/courses?") and "page=2" in p:
            return self._json([{"id": 2, "name": "Law", "course_code": "LAW202"}])
        if p.startswith("/api/v1/courses/1/assignments"):
            return self._json(
                [
                    {"id": 11, "name": "Essay", "due_at": "2026-12-01T12:00:00Z", "html_url": f"{base}/a/11",
                     "submission_types": ["online_upload"], "submission": {"workflow_state": "unsubmitted"}},
                    {"id": 12, "name": "Quiz 1", "due_at": None, "submission_types": ["online_quiz"],
                     "submission": {"workflow_state": "graded"}},
                ]
            )
        if p.startswith("/api/v1/courses/2/assignments"):
            return self._json([])
        if p.startswith("/api/v1/courses/1/modules"):
            return self._json(
                [{"id": 5, "name": "Week 1", "position": 1,
                  "items": [{"id": 50, "title": "Slides.pdf", "type": "File", "content_id": 77, "html_url": f"{base}/f/77"}]}]
            )
        if p.startswith("/api/v1/courses/2/modules"):
            return self._json([])
        if p.startswith("/api/v1/courses/1/files") or p.startswith("/api/v1/courses/2/files"):
            self.send_response(403)
            self.end_headers()
            return
        if p.startswith("/api/v1/announcements"):
            return self._json(
                [{"id": 3, "title": "Room change", "posted_at": "2026-11-20T09:00:00Z", "context_code": "course_1",
                  "message": "<p>Moved to <b>B12</b></p>", "author": {"display_name": "Dr X"}, "html_url": f"{base}/n/3"}]
            )
        if p.startswith("/api/v1/files/77"):
            return self._json({"id": 77, "display_name": "Week 1 Slides.pdf", "size": 6, "updated_at": "2026-11-01T00:00:00Z",
                               "url": f"{base}/files/77/download?verifier=abc"})
        if p.startswith("/files/77/download"):
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{port}/bucket/77?sig=1")
            self.end_headers()
            return
        self.send_response(404)
        self.end_headers()


class CanvasFakeTest(unittest.TestCase):
    def test_collect_and_download(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeCanvas)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
                os.environ, {"STUDY_RADAR_HOME": tmp, "STUDY_RADAR_CANVAS_TOKEN": "test-token"}
            ):
                from study_radar.platforms.canvas import CanvasPlatform

                p = CanvasPlatform(f"http://127.0.0.1:{server.server_address[1]}")
                p.ensure_login()
                snap = p.collect()
                self.assertEqual([c.short for c in snap.courses], ["MKT101", "LAW202"])  # pagination followed
                essay = next(t for t in snap.tasks if t.title == "Essay")
                quiz = next(t for t in snap.tasks if t.title == "Quiz 1")
                self.assertTrue(essay.actionable)
                self.assertFalse(quiz.actionable)
                self.assertEqual(quiz.kind, "quiz")
                self.assertEqual(snap.announcements[0].body, "Moved to B12")
                self.assertEqual(snap.courses[0].sections[0]["title"], "Week 1")
                mat = next(m for m in snap.materials if m.downloadable)
                entry = p.download(mat, Path(tmp) / "out", None, {})
                self.assertEqual(entry["files"], ["Week 1 Slides.pdf"])
                self.assertEqual((Path(tmp) / "out" / "Week 1 Slides.pdf").read_bytes(), b"slides")
                storage = [s for s in SEEN if s[0] == "localhost"]
                self.assertTrue(storage and all(a is None for _, _, a in storage))
        finally:
            server.shutdown()


if __name__ == "__main__":
    unittest.main()
