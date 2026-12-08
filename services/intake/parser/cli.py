"""Parser entry point for the sandbox: file bytes on stdin, ``ParseResult`` JSON on stdout.

    NILEAIR_PARSER_OCR=tesseract python -m intake.parser.cli --kind pdf --max-pages 3 < file

OCR mode comes from ``NILEAIR_PARSER_OCR``: ``tesseract`` (the default) or ``off`` (tests
only). In ``tesseract`` mode without Tesseract the CLI refuses to run (exit 3) rather than
silently skip the hidden-text comparison and photo reading.
"""

from __future__ import annotations

import argparse
import os
import sys

from intake.models import UploadKind
from intake.parser import parse_document
from intake.parser.ocr import TesseractOcr, tesseract_available

OCR_ENV = "NILEAIR_PARSER_OCR"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Parse one untrusted document.")
    parser.add_argument("--kind", required=True, choices=["pdf", "png", "jpeg"])
    parser.add_argument("--max-pages", required=True, type=int)
    args = parser.parse_args(argv)
    mode = os.environ.get(OCR_ENV, "tesseract")
    if mode not in ("tesseract", "off"):
        print(f"{OCR_ENV} must be 'tesseract' or 'off'", file=sys.stderr)
        return 2
    ocr = None
    if mode == "tesseract":
        if not tesseract_available():
            print("tesseract not installed", file=sys.stderr)
            return 3
        ocr = TesseractOcr()
    content = sys.stdin.buffer.read()
    result = parse_document(content, UploadKind(args.kind), max_pages=args.max_pages, ocr=ocr)
    sys.stdout.write(result.model_dump_json())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
