"""A small HTTP client built on urllib.

Redirects are followed by hand so that the LMS session cookie is only ever sent
to the LMS host. This matters for files stored on S3: Moodle answers a
pluginfile.php request with a 303 to a pre-signed amazonaws.com URL, and S3
rejects (or at least must never receive) the Moodle cookie.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from email.message import Message

from . import APP_NAME, __version__

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    f"(KHTML, like Gecko) Chrome/130.0 Safari/537.36 {APP_NAME}/{__version__}"
)
REDIRECT_CODES = {301, 302, 303, 307, 308}


class SessionExpired(Exception):
    """The LMS sent us to its login page."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


_opener = urllib.request.build_opener(_NoRedirect)


@dataclass
class Response:
    status: int
    url: str
    headers: Message
    raw: object  # file-like body, caller must read or close
    history: list[str] = field(default_factory=list)

    def read(self) -> bytes:
        try:
            return self.raw.read()
        finally:
            self.close()

    def text(self) -> str:
        charset = self.headers.get_content_charset() or "utf-8"
        return self.read().decode(charset, errors="replace")

    def json(self):
        return json.loads(self.text())

    def close(self) -> None:
        try:
            self.raw.close()
        except Exception:
            pass


class Http:
    def __init__(
        self,
        base_url: str,
        cookies: dict[str, str] | None = None,
        timeout: float = 60,
        lms_headers: dict[str, str] | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.host = urllib.parse.urlsplit(self.base_url).hostname
        self.cookies = dict(cookies or {})
        self.timeout = timeout
        # Headers such as "Authorization: Bearer <token>" that only the LMS host may see.
        self.lms_headers = dict(lms_headers or {})

    def is_lms(self, url: str) -> bool:
        return urllib.parse.urlsplit(url).hostname == self.host

    def is_login_page(self, url: str) -> bool:
        if not self.is_lms(url):
            return False
        path = urllib.parse.urlsplit(url).path
        return "/login/" in path or path.endswith("/auth/saml2/login.php")

    def _open(self, url: str, method: str, data: bytes | None, headers: dict[str, str]):
        hdrs = {"User-Agent": USER_AGENT, **headers}
        if self.is_lms(url):
            hdrs.update(self.lms_headers)
            if self.cookies:
                hdrs["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        else:
            hdrs.pop("Cookie", None)
            hdrs.pop("Authorization", None)
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            return _opener.open(req, timeout=self.timeout)
        except urllib.error.HTTPError as err:
            return err  # HTTPError is a usable response object (status, headers, body)

    def request(
        self,
        url: str,
        method: str = "GET",
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        follow: bool = True,
        max_redirects: int = 10,
    ) -> Response:
        if url.startswith("/"):
            url = self.base_url + url
        headers = dict(headers or {})
        history: list[str] = []
        for _ in range(max_redirects + 1):
            resp = self._open(url, method, data, headers)
            status = resp.status if hasattr(resp, "status") else resp.code
            if status in REDIRECT_CODES and follow:
                location = resp.headers.get("Location")
                resp.close()
                if not location:
                    raise RuntimeError(f"redirect without Location from {url}")
                history.append(url)
                url = urllib.parse.urljoin(url, location)
                if self.is_login_page(url):
                    raise SessionExpired(url)
                if status in (301, 302, 303):
                    method, data = "GET", None
                    headers.pop("Content-Type", None)
                continue
            return Response(status=status, url=url, headers=resp.headers, raw=resp, history=history)
        raise RuntimeError(f"too many redirects starting at {history[0] if history else url}")

    def get(self, url: str, **kw) -> Response:
        return self.request(url, **kw)

    def post_json(self, url: str, payload) -> Response:
        body = json.dumps(payload).encode("utf-8")
        return self.request(
            url,
            method="POST",
            data=body,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
