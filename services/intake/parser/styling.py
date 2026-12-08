"""Layer 1 of the hidden-text check (C-6): characters a person cannot see on the page."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

NEAR_WHITE = 0.95  # RGB or gray components at or above this read as white paper
NEAR_ZERO_INK = 0.05  # CMYK components at or below this are paper white too
MIN_VISIBLE_SIZE = 1.0  # points


def _is_white(color: Any) -> bool:
    if not isinstance(color, tuple | list) or not color:
        return False  # None means the default black; a string is a pattern name
    if not all(isinstance(c, int | float) for c in color):
        return False
    if len(color) in (1, 3):
        return all(c >= NEAR_WHITE for c in color)
    if len(color) == 4:
        return all(c <= NEAR_ZERO_INK for c in color)
    return False


def is_hidden_char(char: Mapping[str, Any], page_bbox: tuple[float, float, float, float]) -> bool:
    """True for white, tiny, or off-page characters. ``page_bbox`` is (x0, top, x1, bottom)."""
    if _is_white(char.get("non_stroking_color")):
        return True
    if float(char.get("size") or 0) < MIN_VISIBLE_SIZE:
        return True
    bx0, btop, bx1, bbottom = page_bbox
    x0, x1 = float(char["x0"]), float(char["x1"])
    top, bottom = float(char["top"]), float(char["bottom"])
    return x1 <= bx0 or x0 >= bx1 or bottom <= btop or top >= bbottom
