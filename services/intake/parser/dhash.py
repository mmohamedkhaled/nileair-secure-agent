"""256-bit difference hash of the inked area: near-identical receipts hash alike (C-34).

The page is cropped to its ink first. A receipt is mostly white paper, so hashing the whole
page made every receipt look like every other (review C-1). Calibrated on the seed documents:
different receipts are 52-127 bits apart; the same receipt re-saved is 0, and as a PDF versus
a photo 20 (``DHASH_MAX_DISTANCE`` is 24). Written on Pillow alone, so no imagehash or scipy.

Measured again on 10 Dec over 60 random receipts (RQ-33): one receipt as a PDF and as a
re-typeset image is 15-39 bits apart, and 30-84 once the photo is tilted or blurred; two
*different* receipts from one shop (same layout, other time and amount) are only 1-22. So the
hash cannot tell a copy from a neighbour: ``tamper.receipt_key`` (the receipt's digits) decides
what is a copy, and a near hash alone only sends a receipt to staff.
"""

from __future__ import annotations

from PIL import Image

SIZE = 16  # 16 x 16 comparisons = 256 bits
INK_LEVEL = 200  # gray values below this count as ink


def dhash(image: Image.Image) -> int:
    gray = image.convert("L")
    box = gray.point(lambda p: 255 if p < INK_LEVEL else 0).getbbox()
    if box:  # a blank page has no ink: hash it whole
        gray = gray.crop(box)
    px = gray.resize((SIZE + 1, SIZE), Image.Resampling.LANCZOS).tobytes()
    bits = 0
    for row in range(SIZE):
        for col in range(SIZE):
            left, right = px[row * (SIZE + 1) + col], px[row * (SIZE + 1) + col + 1]
            bits = (bits << 1) | (left < right)
    return bits


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()
