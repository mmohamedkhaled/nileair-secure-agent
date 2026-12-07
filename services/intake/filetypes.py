"""File type from magic bytes only: never from a filename or a declared content type."""

from __future__ import annotations

from intake.models import UploadKind

_MAGIC = (
    (b"%PDF-", UploadKind.PDF),
    (b"\x89PNG\r\n\x1a\n", UploadKind.PNG),
    (b"\xff\xd8\xff", UploadKind.JPEG),
)


def sniff(content: bytes) -> UploadKind | None:
    for magic, kind in _MAGIC:
        if content.startswith(magic):
            return kind
    return None
