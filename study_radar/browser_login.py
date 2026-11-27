"""Browser login: the student signs in themselves; we only keep the session cookies.

A dedicated browser profile is used so the school's single sign-on can remember
the student. That makes a silent (headless) refresh possible most of the time;
the visible window only appears when the school wants the password or MFA again.
"""

from __future__ import annotations

import json
import time
import urllib.parse

from .config import profile_dir, session_path

LOGIN_TIMEOUT = 600  # seconds the student has to finish signing in
SILENT_TIMEOUT = 40


class LoginError(Exception):
    pass


def _launch(p, headless: bool):
    profile = profile_dir()
    profile.mkdir(parents=True, exist_ok=True)
    errors = []
    for channel in ("msedge", "chrome", None):
        try:
            kwargs = {"headless": headless, "no_viewport": not headless}
            if channel:
                kwargs["channel"] = channel
            return p.chromium.launch_persistent_context(str(profile), **kwargs)
        except Exception as exc:  # browser not installed, try the next one
            errors.append(f"{channel or 'bundled chromium'}: {exc}")
    raise LoginError("没有找到可用的浏览器（Edge、Chrome 或 Playwright 自带的 Chromium）。\n" + "\n".join(errors))


def _logged_in(page, host: str) -> bool:
    try:
        url = page.url
        parts = urllib.parse.urlsplit(url)
        if parts.hostname != host or "/login/" in parts.path:
            return False
        return bool(
            page.evaluate(
                "() => !!(window.M && M.cfg && M.cfg.sesskey) && "
                "!document.body.classList.contains('pagelayout-login') && "
                "!!document.querySelector('.usermenu, #user-menu-toggle, .userbutton')"
            )
        )
    except Exception:
        return False  # page is navigating


def login(base_url: str, interactive: bool = True) -> dict[str, str] | None:
    """Return the LMS cookies after a successful login, or None if a silent try failed."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise LoginError("需要 Python 包 playwright：py -3 -m pip install playwright") from exc

    host = urllib.parse.urlsplit(base_url).hostname
    timeout = LOGIN_TIMEOUT if interactive else SILENT_TIMEOUT
    with sync_playwright() as p:
        ctx = _launch(p, headless=not interactive)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            try:
                page.goto(base_url + "/my/", wait_until="domcontentloaded", timeout=60_000)
            except Exception:
                pass
            if interactive:
                try:
                    page.bring_to_front()
                except Exception:
                    pass
            end = time.time() + timeout
            while time.time() < end:
                if page.is_closed():
                    if not interactive:
                        return None
                    raise LoginError("登录窗口被关掉了，没有完成登录。")
                if _logged_in(page, host):
                    cookies = {c["name"]: c["value"] for c in ctx.cookies(base_url)}
                    save_session(base_url, cookies)
                    return cookies
                page.wait_for_timeout(1000)
            if interactive:
                raise LoginError("等了 10 分钟还没有登录完成，窗口已关闭。")
            return None
        finally:
            try:
                ctx.close()
            except Exception:
                pass


def save_session(base_url: str, cookies: dict[str, str]) -> None:
    path = session_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"base_url": base_url, "saved_at": int(time.time()), "cookies": cookies}, indent=2),
        encoding="utf-8",
    )


def load_session(base_url: str) -> dict[str, str] | None:
    path = session_path()
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("base_url") != base_url:
        return None
    return data.get("cookies") or None
