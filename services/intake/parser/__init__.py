"""The parser: the only intake code that opens an attacker's file (C-29, T-29).

It runs inside the parser sandbox (no network, read-only file system, no database role).
Its output is plain JSON (``ParseResult``); the rest of intake never decodes a document or an
image itself. ``parse_document`` never raises: any failure is ``unparseable``.
"""

from __future__ import annotations

import logging

from intake.models import Reason, UploadKind
from intake.parser.ocr import OcrEngine
from intake.parser.result import ParseResult

# The document libraries log document content: pdfminer warns with raw operands an attacker
# chooses, and Pillow logs EXIF values at DEBUG. Document text must never reach a log, at any
# level (anti-goal A5, review I-5), so their loggers are switched off entirely.
for _name in ("pdfminer", "PIL", "pypdfium2"):
    _quiet = logging.getLogger(_name)
    _quiet.setLevel(logging.CRITICAL + 1)
    _quiet.propagate = False


def parse_document(
    content: bytes, kind: UploadKind, *, max_pages: int, ocr: OcrEngine | None
) -> ParseResult:
    try:
        if kind is UploadKind.PDF:
            from intake.parser.pdf import parse_pdf

            return parse_pdf(content, max_pages=max_pages, ocr=ocr)
        if kind in (UploadKind.PNG, UploadKind.JPEG):
            from intake.parser.image import parse_image

            return parse_image(content, kind, ocr=ocr)
    except Exception:  # noqa: BLE001, S110 - a hostile file must never crash the caller
        pass
    return ParseResult(ok=False, error=Reason.UNPARSEABLE, kind=kind)
