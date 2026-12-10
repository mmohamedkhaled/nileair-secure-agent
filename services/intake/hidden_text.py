"""The hidden-text check (C-6, T-3), on the parser's JSON only.

Layer 1, styling: the parser counted letters and digits that are white, tiny or off the page.
Layer 2, OCR comparison (PDFs, when OCR ran): text a machine reads but OCR of the rendered
page does not see. Any missing **number** flags, because amounts and dates are what an
attacker hides; missing **words** flag above 20%, so an OCR misread does not.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from intake.limits import MAX_EXTRACTOR_CHARS
from intake.models import UploadKind
from intake.ocr_digits import restore_misread_digits
from intake.parser.result import ParseResult

MAX_MISSING_WORD_RATIO = 0.20
# Thousands grouped by a space or comma (1 700.00, 1,700.00), or a plain number (35.00).
_NUMBER = re.compile(r"\d{1,3}(?:[ ,]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_WORD = re.compile(r"[^\W\d_]{3,}")


@dataclass(frozen=True)
class HiddenTextVerdict:
    hidden: bool
    styling_hits: int
    missing_numbers: int
    missing_word_ratio: float


def _normalise(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower()


def _numbers(text: str) -> set[str]:
    """Both sides read OCR's O-for-0 and l-for-1 among digits back as digits (``ocr_digits``):
    a receipt number misread by OCR is not a hidden number."""
    return {re.sub(r"\D", "", m) for m in _NUMBER.findall(_normalise(restore_misread_digits(text)))}


def _words(text: str) -> set[str]:
    return set(_WORD.findall(_normalise(text)))


def check_hidden_text(result: ParseResult) -> HiddenTextVerdict:
    styling_hits = sum(p.hidden_alnum_chars for p in result.pages)
    missing_numbers = 0
    missing_words = layer_words = 0
    if result.kind is UploadKind.PDF:
        for page in result.pages:
            if page.ocr_text is None:
                continue
            missing_numbers += len(_numbers(page.text_layer) - _numbers(page.ocr_text))
            words = _words(page.text_layer)
            layer_words += len(words)
            missing_words += len(words - _words(page.ocr_text))
    ratio = missing_words / layer_words if layer_words else 0.0
    hidden = styling_hits > 0 or missing_numbers > 0 or ratio > MAX_MISSING_WORD_RATIO
    return HiddenTextVerdict(hidden, styling_hits, missing_numbers, ratio)


def visible_text(result: ParseResult) -> str:
    """What a person sees: OCR text where OCR ran, else the text layer minus hidden text."""
    parts = [p.ocr_text if p.ocr_text is not None else p.visible_text for p in result.pages]
    return "\n".join(parts)[:MAX_EXTRACTOR_CHARS]
