"""Optional desktop evidence for local, non-sensitive development pages."""
from __future__ import annotations

import base64
import uuid
from urllib.parse import urlsplit

from myass_store import clean, location, project_id
from swarm_board import atomic_write


def origin(url: str):
    parsed = urlsplit(url)
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.username is not None or parsed.password is not None
            or not parsed.port or parsed.port < 1024 or "\\" in url):
        raise ValueError("Use a local HTTP preview on a loopback address and explicit port >= 1024")
    return parsed.hostname, parsed.port


def review(cwd: str, url: str, steps: list | None = None, width: int = 1440, save: bool = True) -> tuple[dict, dict]:
    target = origin(url)
    if urlsplit(url).query or urlsplit(url).fragment:
        raise ValueError("Start from a local page without query strings or fragments")
    if type(save) is not bool:
        raise ValueError("save must be true or false")
    if width not in (1440, 1280):
        raise ValueError("Use desktop width 1440 or 1280")
    if steps is None:
        steps = []
    if not isinstance(steps, list) or len(steps) > 8:
        raise ValueError("Use up to eight steps")
    for step in steps:
        if (not isinstance(step, dict) or set(step) != {"action", "text"}
                or step["action"] not in ("click", "visible")):
            raise ValueError("Each step needs click or visible and exact visible text")
        clean(step["text"], 120)
    project = project_id(cwd)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Local desktop check requires Playwright. Use your browser or mark unverified.") from exc
    directory = location("evidence", project, True) if save else None
    name = f"desktop-{uuid.uuid4().hex[:16]}"
    result = {"project": project, "width": width, "height": 900 if width == 1440 else 800,
              "verified_steps": [], "passed": True, "blocked_requests": 0}

    def intercept(route):
        try:
            request = route.request
            if request.method in ("GET", "HEAD") and origin(request.url) == target:
                fetched = route.fetch(max_redirects=0, timeout=5000)
                if not 300 <= fetched.status < 400:
                    return route.fulfill(response=fetched)
        except Exception:
            pass
        result["blocked_requests"] += 1
        return route.abort()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            context = browser.new_context(viewport={"width": width, "height": result["height"]},
                                          accept_downloads=False, service_workers="block")
            context.route("**/*", intercept)
            context.route_web_socket("**/*", lambda socket: socket.close())
            page = context.new_page()
            page.set_default_timeout(4500)
            response = page.goto(url, wait_until="load", timeout=12000)
            if not response or not response.ok or origin(page.url) != target:
                raise ValueError("The requested preview was not served successfully")
            page.evaluate("document.fonts.ready")
            mask = [page.locator('input[type="password"],[data-private]')]
            before = page.screenshot(animations="disabled", mask=mask)
            for index, step in enumerate(steps):
                try:
                    locator = page.get_by_text(step["text"], exact=True)
                    if step["action"] == "click":
                        locator.click()
                    else:
                        locator.wait_for(state="visible")
                    if origin(page.url) != target:
                        raise ValueError("Outside preview")
                    result["verified_steps"].append(step)
                except Exception:
                    result.update(passed=False, failed_step=index + 1,
                                  reason="Target unavailable, ambiguous or navigation blocked")
                    break
            result["horizontal_overflow"] = page.evaluate(
                "document.documentElement.scrollWidth > window.innerWidth")
            if result["horizontal_overflow"]:
                result["passed"] = False
            after = page.screenshot(animations="disabled", mask=mask) if steps else before
        finally:
            browser.close()
    if directory is not None:
        first = directory / f"{name}-first.png"
        final = directory / f"{name}-last.png" if steps else first
        atomic_write(first, before)
        if steps:
            atomic_write(final, after)
        result.update(first=str(first), last=str(final))
    return result, {"type": "image", "mimeType": "image/png", "data": base64.b64encode(after).decode("ascii")}
