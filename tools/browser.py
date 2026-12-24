"""The assistant's own browser: a real Chromium tab it can click, type and scroll in.

The browser stays open between steps, so the assistant can work through a site the
way you would. After every action it gets a screenshot with numbered boxes on
everything clickable, plus a matching list, and acts by number.

Playwright objects may only be used from the thread that created them, so the
browser lives in one worker thread and tools send it jobs.

By default the browser is incognito: it starts with no cookies or logins and
keeps nothing on disk. Cookies (an accepted cookie banner, a passed bot check,
a login) last until the browser closes: after BROWSER_IDLE_MIN idle minutes or
when the assistant restarts. With BROWSER_INCOGNITO = False they're kept in data/browser/.

The user can click in this browser from the chat (server.py: /api/browser/...),
e.g. to get past a "verify you are human" check.
"""
import atexit
import math
import queue
import threading
import time
from concurrent.futures import Future
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFont

import config
from memory.media import save_image

from . import ToolResult, tool
from ._chrome import VIEWPORT, start

MAX_MARKS = 70
VIEW_MARK = "Clickable elements"   # used to collapse older views, see memory/context.py

# Finds visible, clickable things in one frame and tags them with data-ai-id.
MARK_JS = r"""
(start) => {
  const sel = 'a[href], button, input:not([type=hidden]), select, textarea, summary, label[for],' +
    '[role=button], [role=link], [role=checkbox], [role=radio], [role=tab], [role=menuitem],' +
    '[role=option], [role=switch], [role=combobox], [onclick], [contenteditable=""], [contenteditable=true]';
  document.querySelectorAll('[data-ai-id]').forEach((e) => e.removeAttribute('data-ai-id'));
  const out = [];
  let n = start;
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) continue;
    if (r.bottom <= 0 || r.right <= 0 || r.top >= innerHeight || r.left >= innerWidth) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || Number(st.opacity) === 0) continue;
    const cx = Math.min(Math.max(r.left + r.width / 2, 0), innerWidth - 1);
    const cy = Math.min(Math.max(r.top + r.height / 2, 0), innerHeight - 1);
    const hit = document.elementFromPoint(cx, cy);
    if (hit && !(hit === el || el.contains(hit) || hit.contains(el))) continue;   // covered by something
    n += 1;
    el.setAttribute('data-ai-id', String(n));
    const tag = el.tagName.toLowerCase();
    let kind = el.getAttribute('role') || (tag === 'a' ? 'link' : tag === 'input' ? (el.type || 'text') + ' field' : tag);
    if (tag === 'textarea') kind = 'text box';
    const field = tag === 'input' || tag === 'textarea' || tag === 'select';
    let label = field
      ? (el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('title') ||
         (el.labels && el.labels[0] ? el.labels[0].innerText : '') || el.getAttribute('name') || el.value || '')
      : (el.getAttribute('aria-label') || el.innerText || el.value || el.getAttribute('title') ||
         el.getAttribute('alt') || el.getAttribute('name') || '');
    if (!label && tag === 'a') label = el.getAttribute('href') || '';
    label = String(label).replace(/\s+/g, ' ').trim().slice(0, 70);
    const extra = (tag === 'input' || tag === 'textarea') && el.value ? ` (contains "${String(el.value).slice(0, 40)}")` : '';
    out.push({ id: n, kind, label: label + extra, x: r.left, y: r.top, w: r.width, h: r.height });
    if (n - start >= 70) break;
  }
  return out;
}
"""


class _Browser:
    def __init__(self):
        self.jobs: queue.Queue = queue.Queue()
        self.thread = None
        self.pw = self.browser = self.ctx = self.page = None
        self.marks: dict[int, tuple] = {}
        self.last_used = 0.0
        self.engine = ""

    # ---- running jobs in the browser thread --------------------------------
    def run(self, fn, timeout: int = 90):
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._loop, daemon=True, name="ai-browser")
            self.thread.start()
        fut: Future = Future()
        self.jobs.put((fn, fut))
        return fut.result(timeout=timeout)

    def _loop(self):
        while True:
            try:
                fn, fut = self.jobs.get(timeout=30)
            except queue.Empty:
                if self.ctx and time.time() - self.last_used > config.BROWSER_IDLE_MIN * 60:
                    self._close()
                continue
            try:
                self._ensure()
                fut.set_result(fn(self))
            except Exception as e:  # noqa: BLE001
                if "closed" in str(e).lower():   # someone closed the window: start over next time
                    self._close()
                fut.set_exception(e)
            self.last_used = time.time()

    def _ensure(self):
        if self.ctx is not None:
            try:
                if self.page is None or self.page.is_closed():
                    open_pages = [p for p in self.ctx.pages if not p.is_closed()]
                    self.page = open_pages[-1] if open_pages else self.ctx.new_page()
                return
            except Exception:  # noqa: BLE001 - browser died
                self._close()
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.browser, self.ctx, self.engine = start(self.pw, headless=not config.BROWSER_VISIBLE,
                                                    incognito=config.BROWSER_INCOGNITO)
        self.ctx.on("page", self._new_tab)
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()

    def _new_tab(self, page):
        self.page = page   # links that open a new tab: follow them

    def _close(self):
        for close in (lambda: self.ctx and self.ctx.close(), lambda: self.browser and self.browser.close(),
                      lambda: self.pw and self.pw.stop()):
            try:
                close()
            except Exception:  # noqa: BLE001
                pass
        self.pw = self.browser = self.ctx = self.page = None
        self.marks = {}


BROWSER = _Browser()


# ---- what the assistant sees after each action ----------------------------------------
def _settle(page, quick: bool = False):
    try:
        page.wait_for_load_state("domcontentloaded", timeout=8000)
    except Exception:  # noqa: BLE001
        pass
    try:
        page.wait_for_load_state("networkidle", timeout=1500 if quick else 4000)
    except Exception:  # noqa: BLE001 - busy pages never go idle
        pass
    page.wait_for_timeout(400)


def _annotate(png: bytes, marks: list[dict]) -> Image.Image:
    import io
    img = Image.open(io.BytesIO(png)).convert("RGB")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=15)
    except TypeError:
        font = ImageFont.load_default()
    for m in marks:
        x, y, w, h = m["x"], m["y"], m["w"], m["h"]
        draw.rectangle((x, y, x + w, y + h), outline=(255, 0, 170), width=2)
        label = str(m["id"])
        tw = draw.textlength(label, font=font)
        lx, ly = max(0, x - 1), max(0, y - 18) if y >= 18 else y
        draw.rectangle((lx, ly, lx + tw + 8, ly + 18), fill=(255, 0, 170))
        draw.text((lx + 4, ly + 1), label, fill=(255, 255, 255), font=font)
    return img


def _view(b: _Browser, note: str = "", quick: bool = False) -> ToolResult:
    page = b.page
    _settle(page, quick)
    b.marks, marks, n = {}, [], 0
    for frame in page.frames:
        try:
            if frame == page.main_frame:
                ox = oy = 0
            else:
                box = frame.frame_element().bounding_box()
                if not box or box["width"] < 30 or box["height"] < 20:
                    continue
                ox, oy = box["x"], box["y"]
            items = frame.evaluate(MARK_JS, n)
        except Exception:  # noqa: BLE001 - frames come and go
            continue
        for it in items:
            it["x"] += ox
            it["y"] += oy
            if it["y"] >= VIEWPORT["height"] or it["y"] + it["h"] <= 0:
                continue
            b.marks[it["id"]] = (frame, it)
            marks.append(it)
        if items:
            n = max(n, max(it["id"] for it in items))
        if len(marks) >= MAX_MARKS:
            break
    path = save_image(_annotate(page.screenshot(), marks))
    try:
        sy, sh, vh = page.evaluate("[scrollY, document.documentElement.scrollHeight, innerHeight]")
        screens = max(1, math.ceil(sh / vh))
        where = f"screen {min(screens, int(sy // vh) + 1)} of {screens}"
    except Exception:  # noqa: BLE001
        where = "unknown position"
    lines = [f"[{m['id']}] {m['kind']}: {m['label'] or '(no text)'}" for m in marks]
    text = (f"{note}\nPage: \"{page.title()}\" ({page.url}), {where}.\n"
            f"The screenshot is attached; pink numbered boxes mark what you can click or type in.\n"
            f"{VIEW_MARK} on this screen:\n" + ("\n".join(lines) if lines else "(none found; try browser_click_at)"))
    return ToolResult(text.strip(), [(path, f"browser: {urlparse(page.url).netloc.removeprefix('www.')}")])


def _mark(b: _Browser, element) -> tuple:
    try:
        element = int(element)
    except (TypeError, ValueError):
        raise ValueError("element must be a number from the latest screenshot")
    if not b.marks:
        raise ValueError("The page may have changed since your last screenshot (the user may have clicked in it). "
                         "Call browser_look to see it again.")
    if element not in b.marks:
        raise ValueError(f"There's no element {element} on the current screen. Use a number from the latest list.")
    return b.marks[element]


# ---- tools -------------------------------------------------------------------
@tool
def browser_open(url: str) -> ToolResult:
    """Open a web page in your own browser to navigate it step by step (click, type, scroll). The browser stays open between steps. For a quick look without interacting, use look_at_page.

    Args:
        url: The full URL to open.
    """
    def job(b):
        if not urlparse(url).scheme:
            raise ValueError("Give a full URL starting with https://")
        b.page.goto(url, wait_until="domcontentloaded", timeout=30000)
        return _view(b, f"Opened {url}.")
    return BROWSER.run(job)


@tool
def browser_click(element: int) -> ToolResult:
    """Click an element in your browser by its number from the latest screenshot.

    Args:
        element: The number in the pink box.
    """
    def job(b):
        frame, it = _mark(b, element)
        pages_before = len(b.ctx.pages)
        try:
            frame.locator(f'[data-ai-id="{it["id"]}"]').first.click(timeout=4000)
        except Exception:  # noqa: BLE001 - covered or odd element: click its spot instead
            b.page.mouse.click(it["x"] + it["w"] / 2, it["y"] + it["h"] / 2)
        b.page.wait_for_timeout(600)
        note = f"Clicked [{it['id']}] {it['label']}."
        if len(b.ctx.pages) > pages_before:
            note += " It opened a new tab, which is now the current page."
        return _view(b, note)
    return BROWSER.run(job)


@tool
def browser_click_at(x: int, y: int) -> ToolResult:
    """Click a spot on the page by pixel position on the latest screenshot (1280x800). Use only when what you need has no numbered box.

    Args:
        x: Pixels from the left edge.
        y: Pixels from the top edge.
    """
    def job(b):
        b.page.mouse.click(int(x), int(y))
        b.page.wait_for_timeout(600)
        return _view(b, f"Clicked at ({x}, {y}).")
    return BROWSER.run(job)


@tool
def browser_type(element: int, text: str, press_enter: bool = False) -> ToolResult:
    """Type text into a field in your browser, replacing what's in it.

    Args:
        element: The number of the field from the latest screenshot.
        text: What to type.
        press_enter: Press Enter afterwards, e.g. to search or submit.
    """
    def job(b):
        frame, it = _mark(b, element)
        loc = frame.locator(f'[data-ai-id="{it["id"]}"]').first
        try:
            loc.fill(text, timeout=4000)
        except Exception:  # noqa: BLE001 - not a plain input: click it and type
            b.page.mouse.click(it["x"] + it["w"] / 2, it["y"] + it["h"] / 2)
            b.page.keyboard.press("Control+A")
            b.page.keyboard.type(text, delay=20)
        if press_enter:
            b.page.keyboard.press("Enter")
            b.page.wait_for_timeout(800)
        return _view(b, f"Typed \"{text}\" into [{it['id']}] {it['label']}" + (" and pressed Enter." if press_enter else "."),
                     quick=not press_enter)
    return BROWSER.run(job)


@tool
def browser_press(key: str) -> ToolResult:
    """Press a key in your browser, e.g. Enter, Escape, Tab, ArrowDown, PageDown.

    Args:
        key: The key name.
    """
    def job(b):
        b.page.keyboard.press(key)
        b.page.wait_for_timeout(500)
        return _view(b, f"Pressed {key}.", quick=True)
    return BROWSER.run(job)


@tool
def browser_scroll(direction: str = "down") -> ToolResult:
    """Scroll the page in your browser by one screen.

    Args:
        direction: "down", "up", "top" or "bottom".
    """
    def job(b):
        d = direction.lower()
        js = {"down": "window.scrollBy(0, innerHeight * 0.85)", "up": "window.scrollBy(0, -innerHeight * 0.85)",
              "top": "window.scrollTo(0, 0)", "bottom": "window.scrollTo(0, document.documentElement.scrollHeight)"}
        if d not in js:
            raise ValueError('direction must be "down", "up", "top" or "bottom"')
        b.page.evaluate(js[d])
        b.page.wait_for_timeout(500)
        return _view(b, f"Scrolled {d}.", quick=True)
    return BROWSER.run(job)


@tool
def browser_back() -> ToolResult:
    """Go back to the previous page in your browser."""
    def job(b):
        b.page.go_back(wait_until="domcontentloaded", timeout=20000)
        return _view(b, "Went back.")
    return BROWSER.run(job)


@tool
def browser_look() -> ToolResult:
    """Take a fresh screenshot of the page that's open in your browser, without doing anything. Use it after waiting for something to load, or after the user has clicked in your browser."""
    def job(b):
        if b.page.url in ("about:blank", ""):
            return ToolResult("Your browser has no page open. Use browser_open first.")
        return _view(b, "Looked at the page again.")
    return BROWSER.run(job)


# ---- for the interface: the user clicking in the assistant's browser ---------------------
def live_view() -> dict:
    """A plain screenshot (no boxes) of what's open, for the chat's live view."""
    def job(b):
        _settle(b.page, quick=True)
        b.marks = {}   # the assistant's numbers are stale once the user looks or clicks
        path = save_image(b.page.screenshot())
        return {"image": path, "url": b.page.url, "title": b.page.title()}
    if BROWSER.ctx is None:
        return {"image": None, "url": "", "title": ""}
    return BROWSER.run(job)


def human_click(x: float, y: float) -> dict:
    """The user clicked at (x, y) on a screenshot of the assistant's browser."""
    def job(b):
        b.page.mouse.click(float(x), float(y))
        b.page.wait_for_timeout(1200)
        return True
    if BROWSER.ctx is None:
        raise RuntimeError("The assistant's browser isn't open.")
    BROWSER.run(job)
    return live_view()


@tool
def browser_read() -> str:
    """Read the text of the page that's open in your browser, e.g. a long article or a list of results. No screenshot."""
    def job(b):
        import trafilatura
        html = b.page.content()
        text = trafilatura.extract(html, include_tables=True, favor_recall=True) or b.page.inner_text("body")
        text = text.strip()
        if len(text) > 8000:
            text = text[:8000] + f"\n\n[...truncated, the page has {len(text)} characters; scroll and read again for more]"
        return f"Text of \"{b.page.title()}\" ({b.page.url}):\n\n{text or '(no readable text)'}"
    return BROWSER.run(job)


@atexit.register
def _close_on_exit():
    """Close the browser cleanly when the assistant stops, so cookies and logins are saved."""
    if BROWSER.ctx is not None and BROWSER.thread and BROWSER.thread.is_alive():
        try:
            BROWSER.run(lambda b: b._close(), timeout=10)
        except Exception:  # noqa: BLE001
            pass
