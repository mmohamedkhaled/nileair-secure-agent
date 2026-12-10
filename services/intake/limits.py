"""Intake limits (C-14, C-26, C-34). Values from the approved design, 4 Dec 2026."""

MAX_UPLOAD_BYTES = 2 * 1024 * 1024  # one receipt
MAX_PAGES = 3  # per receipt
MAX_UPLOADS_PER_CASE = 5  # attempts, rejected ones included, except those the parser sandbox
# never answered (parser_unavailable): those were not the passenger's doing (R-05a, T-31)
MAX_ATTEMPTS_PER_CASE = 3 * MAX_UPLOADS_PER_CASE  # every attempt: a backstop during an outage
MAX_IMAGE_PIXELS = 25_000_000  # decompression-bomb guard
MAX_RENDER_PIXELS = 25_000_000  # a PDF page at 300 dpi for OCR (Letter is about 8.4 MP)
MAX_EXTRACTOR_CHARS = 8_000  # text sent to the extractor
MAX_FACT_USD_CENTS = 1_000_000  # K5 CaseFact.amount_cents maximum ($10,000)

PARTNER_MAX_BYTES = 2 * 1024 * 1024
PARTNER_MAX_PAGES = 10
PARTNER_MAX_CSV_ROWS = 2_000
PARTNER_MAX_CHUNKS = 20  # per upload, and so per partner (an upload replaces all its chunks)
# Before dedup and before anything is embedded: room for repeated rows, but a flood is refused
# without paying for the embedding and the all-pairs comparison (T-22, Khalil's review of #4).
PARTNER_MAX_RAW_CHUNKS = 5 * PARTNER_MAX_CHUNKS

DHASH_MAX_DISTANCE = 24  # of 256 bits: the same receipt re-saved or re-photographed (dhash.py)
# A receipt's digits identify it (tamper.receipt_key, RQ-33): a date (8), a time (4) and an
# amount make well over 12. Fewer, and the image hash alone decides.
MIN_RECEIPT_KEY_DIGITS = 12
REVIEW_SAMPLE_RATE = 20  # 1 in 20 payable facts is shown to staff after the fact
