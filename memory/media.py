"""Images the assistant sees: your uploads, screenshots, downloaded pictures.

Every image is shrunk (longest side VISION_MAX_PX), converted to JPEG and
stored in data/media/<year-month>/. Chats refer to images by their path
("media/2026-11/ab12cd34.jpg"); they're turned into base64 only when sent
to the model, so chat files stay small.
"""
import base64
import datetime
import io
import re
import secrets
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps

import config

MEDIA_DIR = config.DATA_DIR / "media"
PATH_RE = re.compile(r"media/\d{4}-\d{2}/[0-9a-f]{16}\.jpg")
MAX_INPUT_BYTES = 25 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 80_000_000  # refuse absurdly large images instead of eating all RAM


def to_jpeg(img: Image.Image, max_px: int = config.VISION_MAX_PX) -> Image.Image:
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        img = bg
    elif img.mode != "RGB":
        img = img.convert("RGB")
    img.thumbnail((max_px, max_px), Image.LANCZOS)
    return img


def save_image(data, max_px: int = config.VISION_MAX_PX) -> str:
    """Store an image (bytes or a PIL image) and return its media path."""
    if isinstance(data, (bytes, bytearray)):
        if len(data) > MAX_INPUT_BYTES:
            raise ValueError("That image is too large (over 25 MB).")
        img = Image.open(io.BytesIO(data))
        img.load()
    else:
        img = data
    img = to_jpeg(img, max_px)
    rel = f"media/{datetime.date.today():%Y-%m}/{secrets.token_hex(8)}.jpg"
    path = config.DATA_DIR / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG", quality=88, optimize=True)
    return rel


def save_data_url(url: str) -> str:
    """Store an image sent from the browser as a data: URL."""
    m = re.match(r"data:image/[\w.+-]+;base64,(.+)", url or "", re.S)
    if not m:
        raise ValueError("Not an image.")
    return save_image(base64.b64decode(m.group(1)))


def abs_path(rel: str) -> Path:
    if not PATH_RE.fullmatch(rel or ""):
        raise ValueError("Not a media path.")
    return config.DATA_DIR / rel


@lru_cache(maxsize=64)
def data_url(rel: str) -> str:
    """The image as a base64 data URL, the form the model API accepts."""
    return "data:image/jpeg;base64," + base64.b64encode(abs_path(rel).read_bytes()).decode()


def delete_refs(text: str) -> int:
    """Delete every media file mentioned in `text` (e.g. a chat's JSON). Returns how many."""
    n = 0
    for rel in set(PATH_RE.findall(text or "")):
        try:
            abs_path(rel).unlink(missing_ok=True)
            n += 1
        except (ValueError, OSError):
            pass
    data_url.cache_clear()
    return n
