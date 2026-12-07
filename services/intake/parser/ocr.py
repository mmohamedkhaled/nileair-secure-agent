"""OCR engines. Used only inside the parser, and so only inside the sandbox (C-29)."""

from __future__ import annotations

from typing import Any, Protocol

from PIL import Image


class OcrEngine(Protocol):
    def read(self, image: Image.Image) -> str: ...


def tesseract_available() -> bool:
    """True if pytesseract can run the Tesseract program."""
    try:
        import pytesseract

        pytesseract.get_tesseract_version()
    except Exception:  # noqa: BLE001 - missing module, missing binary or a broken install
        return False
    return True


class TesseractOcr:
    """Tesseract with English and Arabic: Cairo receipts are often bilingual."""

    def __init__(self, langs: str = "eng+ara") -> None:
        self.langs = langs

    def read(self, image: Image.Image) -> str:
        import pytesseract

        return pytesseract.image_to_string(image, lang=self.langs)


class FakeOcr:
    """Test OCR: the i-th call returns ``texts[i]``, then the last text again."""

    def __init__(self, texts: list[str]) -> None:
        self.texts = list(texts)
        self.calls = 0

    def read(self, image: Any) -> str:
        text = self.texts[min(self.calls, len(self.texts) - 1)]
        self.calls += 1
        return text
