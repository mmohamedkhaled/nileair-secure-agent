"""What the parser returns: plain JSON that intake can compare without opening the file."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from intake.models import Reason, UploadKind


class PageText(BaseModel):
    text_layer: str  # everything a machine reads, hidden text included
    visible_text: str  # the text layer without hidden characters (styling check)
    hidden_alnum_chars: int  # hidden characters that are letters or digits
    ocr_text: str | None = None  # what OCR sees on the rendered page; None if OCR was off


class ParseResult(BaseModel):
    model_config = ConfigDict(ser_json_bytes="base64", val_json_bytes="base64")

    ok: bool
    error: Reason | None = None
    kind: UploadKind
    page_count: int = 0
    pages: list[PageText] = []
    dhash: int | None = None  # 64-bit difference hash of page 1 (C-34 duplicates)
    producer: str | None = None
    creator: str | None = None
    creation_date: str | None = None
    mod_date: str | None = None
    software: str | None = None  # image EXIF Software tag
    preview_png: bytes | None = None  # page 1, re-encoded here, for the staff screen (C-11)
