"""64-bit difference hash: near-identical images give near-identical hashes (C-34).

Written on Pillow alone, so no imagehash (and with it scipy) is needed.
"""

from __future__ import annotations

from PIL import Image


def dhash(image: Image.Image) -> int:
    small = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = small.tobytes()  # 72 gray values, row by row
    bits = 0
    for row in range(8):
        for col in range(8):
            left, right = px[row * 9 + col], px[row * 9 + col + 1]
            bits = (bits << 1) | (left < right)
    return bits


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()
