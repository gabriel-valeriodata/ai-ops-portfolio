"""Cloakbrowser fetcher — a stealth Chromium wrapper for live flight data.

EXPERIMENTAL and off by default: only the live source calls it, and the
default source is the curated sample fares.

Replaces the `primp`-based default fetcher in fast_flights with cloakbrowser,
a stealth Chromium binary (`~/.local/bin/cloakbrowser`) driven via Playwright.
This is needed because Google Flights increasingly bot-blocks non-browser
clients, and the research (research/SYNTHESIS.md) confirmed that
stealth browser automation is the only viable path for live flight scraping.

The wrapper:
  1. Launches cloakbrowser's stealth Chromium via Playwright.
  2. Navigates to the Google Flights URL with the ?tfs= params pre-filled.
  3. Waits for the JS app to render the flight results.
  4. Returns the fully-rendered HTML (which fast_flights' parser then parses).

This module is also reused to verify airline-direct booking URLs — it can
fetch an airline URL and confirm it loads a real search results page (not an
anti-bot challenge), which plain `requests` cannot do reliably.

Usage:
    from cloakbrowser_fetcher import fetch_flights_html_stealth, verify_url

    html = fetch_flights_html_stealth(query_url)  # fully rendered HTML
    ok = verify_url("https://www.united.com/...")  # True if real page loads

Requires: `playwright` installed (`pip install playwright`) and the
cloakbrowser binary (`cloakbrowser install`). Falls back to primp if
Playwright/cloakbrowser is not available, so the tool never hard-fails.
"""
from __future__ import annotations

import os
import shutil
from typing import Any

# Path to the cloakbrowser Chromium binary. `cloakbrowser info` confirms the
# install location; we resolve it dynamically so this works across machines.
_CLOAKBROWSER_BIN = os.path.expanduser(
    os.environ.get(
        "CLOAKBROWSER_BIN",
        "~/.cloakbrowser/chromium-146.0.7680.177.5/chrome",
    )
)

# Default timeout for page loads (ms). Google Flights is a heavy JS app.
_DEFAULT_TIMEOUT_MS = 30_000

# How long to wait after networkidle for the JS to finish rendering results.
# Google Flights loads results via XHR after the initial page load, so we need
# a settle delay beyond networkidle.
_RENDER_SETTLE_MS = 2500


def _cloakbrowser_available() -> bool:
    """True if the cloakbrowser binary exists and Playwright is importable."""
    if not os.path.isfile(_CLOAKBROWSER_BIN):
        # Try to find it via the cloakbrowser CLI
        cli = shutil.which("cloakbrowser")
        if cli:
            # The binary path is printed by `cloakbrowser info` but we can't
            # reliably parse it here; just check the default location pattern.
            import glob
            matches = glob.glob(os.path.expanduser("~/.cloakbrowser/chromium-*/chrome"))
            if matches:
                return True
        return False
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


def _launch_browser(headless: bool = True):
    """Launch cloakbrowser's stealth Chromium via Playwright.

    Returns a (browser, context, page) tuple. The caller is responsible for
    closing the browser (use a try/finally or context manager).
    """
    from playwright.sync_api import sync_playwright

    # Resolve the binary path dynamically
    binary = _CLOAKBROWSER_BIN
    if not os.path.isfile(binary):
        import glob
        matches = glob.glob(os.path.expanduser("~/.cloakbrowser/chromium-*/chrome"))
        if not matches:
            raise RuntimeError("cloakbrowser binary not found — run `cloakbrowser install`")
        binary = matches[0]

    pw = sync_playwright().start()
    browser = pw.chromium.launch(
        headless=headless,
        executable_path=binary,
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-dev-shm-usage",
        ],
    )
    context = browser.new_context(
        viewport={"width": 1440, "height": 1200},
        locale="en-US",
        timezone_id="America/New_York",
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/146.0.0.0 Safari/537.36"
        ),
    )
    # Cloakbrowser's stealth comes from the binary itself (patched Chromium
    # that defeats bot detection). These args + context settings are
    # supplementary.
    context.add_init_script("""
        Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
        Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
        Object.defineProperty(navigator, 'languages', {get: () => ['en-US','en']});
    """)
    page = context.new_page()
    return browser, pw, page


def fetch_flights_html_stealth(query_url: str, *, timeout_ms: int = _DEFAULT_TIMEOUT_MS) -> str:
    """Fetch the fully-rendered HTML from a Google Flights URL using cloakbrowser.

    This replaces the primp-based `fetch_flights_html` in fast_flights with a
    real stealth browser that renders the JS app and waits for the flight
    results to appear. The returned HTML is then parsed by fast_flights'
    parser as usual.

    Falls back to primp if cloakbrowser/Playwright is not available.
    """
    if not _cloakbrowser_available():
        return _primp_fallback(query_url)

    browser = None
    pw = None
    try:
        browser, pw, page = _launch_browser(headless=True)
        page.goto(query_url, wait_until="networkidle", timeout=timeout_ms)
        page.wait_for_timeout(_RENDER_SETTLE_MS)
        return page.content()
    except Exception as exc:
        # If the stealth browser fails, fall back to primp rather than crashing.
        # The caller (fares.get_fares) already has a sample-fare fallback for
        # any live fetch failure.
        print(f"[cloakbrowser] stealth fetch failed ({type(exc).__name__}: {exc}); "
              f"falling back to primp.")
        return _primp_fallback(query_url)
    finally:
        if browser:
            browser.close()
        if pw:
            pw.stop()


def _primp_fallback(query_url: str) -> str:
    """Fall back to the original primp-based fetcher (fast_flights default).

    This is the non-stealth path — it uses primp's chrome_145 impersonation,
    which may get bot-blocked on some networks but works as a baseline.
    """
    from fast_flights.fetcher import URL
    from primp import Client
    from urllib.parse import urlparse, parse_qs

    parsed = urlparse(query_url)
    params = parse_qs(parsed.query)
    # Flatten parse_qs's list values to single strings
    params = {k: v[0] for k, v in params.items()}

    client = Client(
        impersonate="chrome_145",
        impersonate_os="macos",
        referer=True,
        cookie_store=True,
    )
    res = client.get(URL, params=params)
    return res.text


def verify_url(url: str, *, timeout_ms: int = _DEFAULT_TIMEOUT_MS,
               expect_title_contains: str | None = None) -> dict[str, Any]:
    """Verify that a URL loads a real page (not an anti-bot challenge).

    Used to check airline-direct booking URLs before presenting them to the
    user. Returns a dict with:
      - ok: bool — did the page load without a bot challenge?
      - title: str — the page title (for confirming it's a real results page)
      - status: int — HTTP status code
      - error: str | None — error message if the fetch failed

    If `expect_title_contains` is set, `ok` is only True if the page title
    contains that string (e.g. "Select Flights" for Southwest).
    """
    if not _cloakbrowser_available():
        return {"ok": False, "title": "", "status": 0,
                "error": "cloakbrowser/Playwright not available"}

    browser = None
    pw = None
    try:
        browser, pw, page = _launch_browser(headless=True)
        resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        page.wait_for_timeout(1500)
        title = page.title()
        status = resp.status if resp else 0
        ok = status == 200 and "challenge" not in title.lower() and "access denied" not in title.lower()
        if ok and expect_title_contains:
            ok = expect_title_contains.lower() in title.lower()
        return {"ok": ok, "title": title, "status": status, "error": None}
    except Exception as exc:
        return {"ok": False, "title": "", "status": 0,
                "error": f"{type(exc).__name__}: {exc}"}
    finally:
        if browser:
            browser.close()
        if pw:
            pw.stop()