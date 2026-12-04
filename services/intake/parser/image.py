"""Photo receipts (PNG, JPEG): decode, read the EXIF Software tag, OCR, hash, preview."""

from __future__ import annotations

import io

from PIL import Image

from intake.limits import MAX_IMAGE_PIXELS
from intake.models import Reason, UploadKind
from intake.parser.dhash import dhash
from intake.parser.ocr import OcrEngine
from intake.parser.result import PageText, ParseResult

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS  # Pillow's own decompression-bomb guard, made explicit
EXIF_SOFTWARE = 0x0131
PREVIEW_MAX_WIDTH = 1000


def preview_png(image: Image.Image) -> bytes:
    """Re-encode page 1 as a small PNG: the staff screen never shows the attacker's bytes."""
    img = image.convert("RGB")
    if img.width > PREVIEW_MAX_WIDTH:
        img = img.resize((PREVIEW_MAX_WIDTH, round(img.height * PREVIEW_MAX_WIDTH / img.width)))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def parse_image(content: bytes, kind: UploadKind, *, ocr: OcrEngine | None) -> ParseResult:
    with Image.open(io.BytesIO(content)) as img:  # reads the header only
        if img.width * img.height > MAX_IMAGE_PIXELS:
            return ParseResult(ok=False, error=Reason.UNPARSEABLE, kind=kind)
        img.load()
        software = img.getexif().get(EXIF_SOFTWARE)
        rgb = img.convert("RGB")
    page = PageText(
        text_layer="",
        visible_text="",
        hidden_alnum_chars=0,
        ocr_text=ocr.read(rgb) if ocr else None,
    )
    return ParseResult(
        ok=True,
        kind=kind,
        page_count=1,
        pages=[page],
        dhash=dhash(rgb),
        software=str(software)[:200] if software else None,
        preview_png=preview_png(rgb),
    )
