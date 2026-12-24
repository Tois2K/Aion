"""Starting the browser the assistant uses (shared by the browser tools and look_at_page).

- Uses your installed Google Chrome when there is one (BROWSER_CHANNEL = "chrome"),
  otherwise the Chromium that Playwright installs.
- Reports the browser's real version. Hidden (headless) Chrome calls itself
  "HeadlessChrome", which bot checks look for, so that word is replaced; the
  version number stays true so it matches what the browser reports elsewhere.
- Incognito by default (BROWSER_INCOGNITO): every time the browser starts it has
  no cookies, history or logins, and nothing is written to disk.
"""
import config

VIEWPORT = {"width": 1280, "height": 800}
CONTEXT_OPTS = {"viewport": VIEWPORT, "locale": "sv-SE", "timezone_id": "Europe/Stockholm"}
PROFILE_DIR = config.DATA_DIR / "browser"

_ua_cache: dict[str, str] = {}


def _channel_kw() -> dict:
    ch = str(config.BROWSER_CHANNEL or "").strip().lower()
    return {"channel": ch} if ch and ch != "chromium" else {}


def _with_fallback(fn, **kw):
    """Try the configured channel (e.g. Chrome); fall back to bundled Chromium if it isn't installed."""
    if "channel" in kw:
        try:
            return fn(**kw), kw["channel"]
        except Exception:  # noqa: BLE001 - channel not installed
            kw = {k: v for k, v in kw.items() if k != "channel"}
    return fn(**kw), "chromium"


def user_agent(pw, headless: bool) -> str | None:
    """The browser's own user agent with 'HeadlessChrome' made 'Chrome' (None when visible)."""
    if not headless:
        return None
    key = str(config.BROWSER_CHANNEL)
    if key not in _ua_cache:
        browser, _ = _with_fallback(pw.chromium.launch, headless=True, **_channel_kw())
        try:
            page = browser.new_page()
            _ua_cache[key] = page.evaluate("navigator.userAgent")
        finally:
            browser.close()
    return _ua_cache[key].replace("HeadlessChrome", "Chrome")


def start(pw, headless: bool, incognito: bool):
    """Start the browser. Returns (browser or None, context, name of the browser used)."""
    ua = user_agent(pw, headless)
    opts = dict(CONTEXT_OPTS, **({"user_agent": ua} if ua else {}))
    if incognito:
        browser, name = _with_fallback(pw.chromium.launch, headless=headless, **_channel_kw())
        return browser, browser.new_context(**opts), name
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    ctx, name = _with_fallback(pw.chromium.launch_persistent_context, user_data_dir=str(PROFILE_DIR),
                               headless=headless, **opts, **_channel_kw())
    return None, ctx, name
