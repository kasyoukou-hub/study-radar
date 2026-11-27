"""The S3 case: Moodle 303 -> pluginfile 303 -> pre-signed URL on another host.

The LMS cookie must reach the LMS host and must never reach the storage host.
Two loopback names (127.0.0.1 and localhost) stand in for the two hosts.
"""

import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from study_radar.http import Http, SessionExpired  # noqa: E402

SEEN: list[tuple[str, str, str | None]] = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        host = self.headers.get("Host", "").split(":")[0]
        SEEN.append((host, self.path, self.headers.get("Cookie")))
        port = self.server.server_address[1]
        if self.path.startswith("/mod/resource/view.php"):
            self._redirect(303, f"http://127.0.0.1:{port}/pluginfile.php/1/mod_resource/content/2/Brief%20%E2%80%93%20v2.pdf")
        elif self.path.startswith("/pluginfile.php"):
            self._redirect(303, f"http://localhost:{port}/bucket/abc?X-Amz-Signature=deadbeef")
        elif self.path.startswith("/bucket/"):
            if self.headers.get("Cookie"):
                self.send_response(400)
                self.end_headers()
                return
            body = b"%PDF-1.4 test"
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/expired"):
            self._redirect(303, f"http://127.0.0.1:{port}/login/index.php")
        else:
            self.send_response(404)
            self.end_headers()

    def _redirect(self, code, loc):
        self.send_response(code)
        self.send_header("Location", loc)
        self.end_headers()


class S3RedirectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        SEEN.clear()
        self.http = Http(f"http://127.0.0.1:{self.port}", {"MoodleSession": "secret"})

    def test_cookie_stays_on_lms_host(self):
        resp = self.http.get("/mod/resource/view.php?id=1&redirect=1")
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.read(), b"%PDF-1.4 test")
        hosts = [(h, c) for h, _, c in SEEN]
        self.assertEqual(hosts[0], ("127.0.0.1", "MoodleSession=secret"))
        self.assertEqual(hosts[1], ("127.0.0.1", "MoodleSession=secret"))
        self.assertEqual(hosts[2], ("localhost", None))
        self.assertEqual(len(resp.history), 2)

    def test_login_redirect_raises(self):
        with self.assertRaises(SessionExpired):
            self.http.get("/expired")

    def test_moodle_download_keeps_url_file_name(self):
        from study_radar.platforms.moodle import MoodlePlatform

        with tempfile.TemporaryDirectory() as tmp:
            os.environ["STUDY_RADAR_HOME"] = tmp
            p = MoodlePlatform(f"http://127.0.0.1:{self.port}")
            p.http = self.http
            from study_radar.models import Material

            m = Material(id="cm:1", course_id="2", title="Brief", kind="resource", downloadable=True)
            dest = Path(tmp) / "out"
            entry = p.download(m, dest, None, {})
            self.assertEqual(entry["status"], "downloaded")
            self.assertEqual(entry["files"], ["Brief – v2.pdf"])
            self.assertEqual((dest / "Brief – v2.pdf").read_bytes(), b"%PDF-1.4 test")
            again = p.download(m, dest, entry, {})
            self.assertEqual(again["status"], "unchanged")


if __name__ == "__main__":
    unittest.main()
