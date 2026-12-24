"""Tools that let the assistant see: screenshots of web pages, images from the web, image search."""
import io
import math
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests
from ddgs import DDGS
from PIL import Image, ImageDraw, ImageFont

import config
from memory.media import abs_path, save_image

from . import ToolResult, tool

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/130.0 Safari/537.36"}
VIEWPORT = {"width": 1280, "height": 800}


# ---- DuckDuckGo image search: make SafeSearch actually apply -----------------
# ddgs only sends the SafeSearch choice with the second request (the image list),
# but DuckDuckGo decides filtering from the first one (the search token), so
# "off" quietly behaved like "moderate". Send it with both, the way the website
# does (kp parameter + p cookie), and use the configured country instead of the
# library's hardcoded one.
_KP = {"off": "-2", "moderate": "-1", "on": "1", "strict": "1"}


def _patch_ddg_images() -> None:
    try:
        from ddgs.engines.duckduckgo_images import DuckduckgoImages
        from ddgs.utils import _extract_vqd
    except ImportError:  # library changed; fall back to its own behaviour
        return
    original = DuckduckgoImages.build_payload

    def _get_vqd(self, query: str) -> str:
        kp = _KP.get(str(config.SAFESEARCH).lower(), "-1")
        resp = self.http_client.request(
            "GET", "https://duckduckgo.com/",
            params={"q": query, "kp": kp, "iax": "images", "ia": "images"},
            headers={"Cookie": f"p={kp}"})
        return _extract_vqd(resp.content, query)

    def build_payload(self, query, region, safesearch, timelimit, page=1, **kwargs):
        payload = original(self, query, region, safesearch, timelimit, page, **kwargs)
        payload["kp"] = _KP.get(safesearch.lower(), "-1")
        country = region.split("-")[0].upper()
        if len(country) == 2 and country != "WT":
            payload["ct"] = country
        return payload

    DuckduckgoImages._get_vqd = _get_vqd
    DuckduckgoImages.build_payload = build_payload


_patch_ddg_images()


def _host(url: str) -> str:
    return urlparse(url).netloc.removeprefix("www.") or url


@tool
def look_at_page(url: str, screen: int = 1) -> ToolResult:
    """Open a web page in a real browser and look at a screenshot of it. Use this to see layout, design, photos, charts, or anything fetch_page's text can't show. Cookie banners may cover part of the page.

    Args:
        url: The full URL of the page.
        screen: Which screenful to look at: 1 is the top of the page, 2 the next screen down, and so on.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "Screenshots aren't set up: run ./setup.sh to install the browser."
    try:
        from ._chrome import start
        with sync_playwright() as p:
            browser, ctx, _ = start(p, headless=True, incognito=True)
            try:
                page = ctx.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=25000)
                try:
                    page.wait_for_load_state("networkidle", timeout=6000)
                except Exception:  # noqa: BLE001 - busy pages never go idle; take what loaded
                    pass
                height = page.evaluate("Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)")
                screens = max(1, math.ceil(height / VIEWPORT["height"]))
                screen = min(max(1, int(screen)), screens)
                page.evaluate(f"window.scrollTo(0, {(screen - 1) * VIEWPORT['height']})")
                page.wait_for_timeout(700)
                png = page.screenshot()
                title, final_url = page.title(), page.url
            finally:
                browser.close()
    except Exception as e:  # noqa: BLE001
        msg = str(e).splitlines()[0][:300]
        if "Executable doesn't exist" in msg or "playwright install" in msg:
            return "The screenshot browser isn't installed. The user can fix it by running ./setup.sh."
        if "shared libraries" in msg or "dependencies" in msg.lower():
            return ("The screenshot browser is missing system libraries. The user can fix it with: "
                    "sudo .venv/bin/playwright install-deps chromium")
        return f"Couldn't open {url}: {msg}"
    path = save_image(png)
    return ToolResult(
        f"Screenshot of \"{title}\" ({final_url}), screen {screen} of {screens}. "
        f"The image is attached below." + (f" Use screen={screen + 1} to see further down." if screens > screen else ""),
        [(path, f"screenshot of {_host(final_url)}, screen {screen}")])


@tool
def view_image(url: str) -> ToolResult:
    """Look at an image: one from the web (e.g. an image_search result), or an earlier one by its media/ path.

    Args:
        url: Direct URL of the image file, or a path like media/2026-11/ab12cd34ef56ab78.jpg.
    """
    if url.startswith("media/"):
        try:
            img = Image.open(abs_path(url))
        except (ValueError, OSError):
            return "That image isn't stored anymore."
        return ToolResult(f"Here's {url} again, attached below.", [(url, "an earlier image")])
    r = requests.get(url, headers=HEADERS, timeout=20, stream=True)
    r.raise_for_status()
    data = r.raw.read(25 * 1024 * 1024 + 1, decode_content=True)
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:  # noqa: BLE001
        return f"That URL didn't return an image I can open (got {r.headers.get('content-type', 'unknown type')})."
    w, h = img.size
    path = save_image(img)
    return ToolResult(f"Image from {_host(url)}, {w}x{h} pixels. It's attached below.",
                      [(path, f"image from {_host(url)}")])


def _thumb(url: str):
    try:
        r = requests.get(url, headers=HEADERS, timeout=8)
        r.raise_for_status()
        img = Image.open(io.BytesIO(r.content))
        img.load()
        return img.convert("RGB")
    except Exception:  # noqa: BLE001
        return None


def _contact_sheet(images: list, cell: int = 300, cols: int = 4) -> Image.Image:
    """Numbered grid of thumbnails, so one picture shows every result."""
    rows = math.ceil(len(images) / cols)
    sheet = Image.new("RGB", (cols * cell, rows * cell), (24, 28, 36))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.load_default(size=26)
    except TypeError:  # older Pillow
        font = ImageFont.load_default()
    for i, (num, img) in enumerate(images):
        x, y = (i % cols) * cell, (i // cols) * cell
        if img is not None:
            t = img.copy()
            t.thumbnail((cell - 8, cell - 8))
            sheet.paste(t, (x + (cell - t.width) // 2, y + (cell - t.height) // 2))
        else:
            draw.text((x + 20, y + cell // 2), "(didn't load)", fill=(150, 160, 175), font=font)
        draw.rounded_rectangle((x + 6, y + 6, x + 50, y + 44), radius=8, fill=(0, 0, 0))
        draw.text((x + 28, y + 25), str(num), fill=(255, 255, 255), font=font, anchor="mm")
    return sheet


@tool
def image_search(query: str, max_results: int = 8) -> ToolResult:
    """Search the web for images. You get a numbered grid of thumbnails to look at, plus each image's URL and source page. Use view_image on a URL to see one in full size.

    Args:
        query: What to search for.
        max_results: How many images (1-12).
    """
    n = max(1, min(int(max_results), 12))
    results = DDGS().images(query, max_results=n, region=config.SEARCH_REGION, safesearch=config.SAFESEARCH)
    if not results:
        return "No images found."
    with ThreadPoolExecutor(max_workers=8) as pool:
        thumbs = list(pool.map(_thumb, [r.get("thumbnail") or r.get("image") for r in results]))
    lines = []
    for i, r in enumerate(results, 1):
        size = f", {r['width']}x{r['height']}" if r.get("width") else ""
        lines.append(f"[{i}] {r.get('title', '')}{size}\n    image: {r.get('image', '')}\n    page: {r.get('url', '')}")
    text = f"Image results for \"{query}\":\n\n" + "\n".join(lines)
    if not any(thumbs):
        return text + "\n\n(Thumbnails couldn't be loaded; use view_image on a URL to look at one.)"
    sheet = save_image(_contact_sheet(list(enumerate(thumbs, 1))), max_px=1600)
    return ToolResult(text + "\n\nA numbered grid of the thumbnails is attached below.",
                      [(sheet, f"image search results for \"{query}\"")])
