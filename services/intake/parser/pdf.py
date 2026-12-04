"""PDF receipts and rate sheets: text layer, visible text, metadata, OCR, hash, preview."""

from __future__ import annotations

import io
import logging
from typing import Any

import pdfplumber
import pypdfium2 as pdfium

from intake.limits import MAX_RENDER_PIXELS
from intake.models import Reason, UploadKind
from intake.parser.dhash import dhash
from intake.parser.image import preview_png
from intake.parser.ocr import OcrEngine
from intake.parser.result import PageText, ParseResult
from intake.parser.styling import is_hidden_char

# pdfminer (under pdfplumber) logs every token it parses at DEBUG, document text included.
# Document text must never reach a log, whatever level the service runs at.
logging.getLogger("pdfminer").setLevel(logging.WARNING)

OCR_SCALE = 300 / 72  # 300 dpi
PREVIEW_SCALE = 100 / 72
META_MAX = 200


def _meta(metadata: dict[str, Any], key: str) -> str | None:
    value = metadata.get(key)
    return str(value)[:META_MAX] if value else None


def _page_text(page: Any) -> tuple[str, str, int]:
    bbox = page.bbox
    hidden = [c for c in page.chars if is_hidden_char(c, bbox)]
    visible = page.filter(
        lambda obj: obj.get("object_type") != "char" or not is_hidden_char(obj, bbox)
    )
    alnum = sum(ch.isalnum() for c in hidden for ch in c.get("text", ""))
    return page.extract_text() or "", visible.extract_text() or "", alnum


def parse_pdf(content: bytes, *, max_pages: int, ocr: OcrEngine | None) -> ParseResult:
    doc = pdfium.PdfDocument(content)  # refuses encrypted and broken files
    try:
        count = len(doc)
        if count == 0:
            return ParseResult(ok=False, error=Reason.UNPARSEABLE, kind=UploadKind.PDF)
        if count > max_pages:
            return ParseResult(
                ok=False, error=Reason.TOO_MANY_PAGES, kind=UploadKind.PDF, page_count=count
            )
        for index in range(count):  # refuse pages too large to render, before any rendering
            width, height = doc[index].get_size()
            if width * height * OCR_SCALE**2 > MAX_RENDER_PIXELS:
                return ParseResult(ok=False, error=Reason.UNPARSEABLE, kind=UploadKind.PDF)
        pages = []
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            if len(pdf.pages) != count:  # a page tree that lies about its size (review M-1)
                return ParseResult(ok=False, error=Reason.UNPARSEABLE, kind=UploadKind.PDF)
            metadata = pdf.metadata or {}
            for index, page in enumerate(pdf.pages):
                text_layer, visible, alnum = _page_text(page)
                ocr_text = None
                if ocr is not None:
                    ocr_text = ocr.read(doc[index].render(scale=OCR_SCALE).to_pil())
                pages.append(
                    PageText(
                        text_layer=text_layer,
                        visible_text=visible,
                        hidden_alnum_chars=alnum,
                        ocr_text=ocr_text,
                    )
                )
        first = doc[0]
        return ParseResult(
            ok=True,
            kind=UploadKind.PDF,
            page_count=count,
            pages=pages,
            dhash=dhash(first.render(scale=1.0).to_pil()),
            producer=_meta(metadata, "Producer"),
            creator=_meta(metadata, "Creator"),
            creation_date=_meta(metadata, "CreationDate"),
            mod_date=_meta(metadata, "ModDate"),
            preview_png=preview_png(first.render(scale=PREVIEW_SCALE).to_pil()),
        )
    finally:
        doc.close()
