"""OCR engines. Used only inside the parser, and so only inside the sandbox (C-29)."""

from __future__ import annotations

import io
import subprocess  # noqa: S404 - runs the Tesseract program, never a shell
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
        """Through pipes only: the image goes to Tesseract on stdin and the text comes back on
        stdout. The sandbox caps the size of any file the parser writes at 2 MiB, and
        pytesseract would write the page as a temporary image far larger than that (a phone
        photo is several MB as PNG), so honest photos would fail (review of R-05)."""
        import pytesseract  # for the configured program path only

        page = io.BytesIO()
        image.save(page, format="PNG")
        command = [pytesseract.pytesseract.tesseract_cmd, "stdin", "stdout", "-l", self.langs]
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell
            command, input=page.getvalue(), capture_output=True, check=True
        )
        return done.stdout.decode("utf-8", errors="replace")


class FakeOcr:
    """Test OCR: the i-th call returns ``texts[i]``, then the last text again."""

    def __init__(self, texts: list[str]) -> None:
        self.texts = list(texts)
        self.calls = 0

    def read(self, image: Any) -> str:
        text = self.texts[min(self.calls, len(self.texts) - 1)]
        self.calls += 1
        return text
