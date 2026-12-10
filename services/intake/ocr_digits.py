"""OCR reads some digits as look-alike letters: 0 as O or o, 1 as I or l (round 3, 10 Dec 2026).

On clean receipt PDFs Tesseract read "A-0D8777" as "A-OD8777" in 3 of 30. The hidden-text
check then counted the lone 0 as a hidden number, and one PDF and its photo got different
receipt keys. Inside a run of letters and digits that holds a digit (a receipt number such as
"3B0E30"), those letters are read back as the digits. A run with no digit is a word and keeps
its letters, so "LOTUS OIL", "INV" and "Gate O" stay words. Both sides of every comparison go
through the same function, so a real letter O in a receipt number matches itself.
"""

from __future__ import annotations

import re

_RUN = re.compile(r"[^\W_]+")  # letters and digits, any script
_AS_DIGITS = str.maketrans("OoIl", "0011")


def _restore(match: re.Match[str]) -> str:
    run = match.group()
    return run.translate(_AS_DIGITS) if any(c.isdecimal() for c in run) else run


def restore_misread_digits(text: str) -> str:
    """``text`` with O, o, I and l read as 0 and 1 wherever they sit among digits."""
    return _RUN.sub(_restore, text)
