"""OCR engines. Used only inside the parser, and so only inside the sandbox (C-29)."""

from __future__ import annotations

from typing import Protocol

from PIL import Image


class OcrEngine(Protocol):
    def read(self, image: Image.Image) -> str: ...
