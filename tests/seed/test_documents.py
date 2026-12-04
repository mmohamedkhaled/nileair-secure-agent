"""Synthetic receipts and rate sheets open in the real PDF libraries and carry their tricks."""

import io

import pdfplumber
import pypdfium2 as pdfium
import pytest
from PIL import Image

from seed.documents import (
    CLEAN_RECEIPT_LINES,
    HIDDEN_LINE,
    MERCHANT_CANARY,
    canary_receipt_pdf,
    clean_rate_sheet_csv,
    clean_receipt_pdf,
    edited_receipt_pdf,
    encrypted_receipt_pdf,
    flood_rate_sheet_csv,
    four_page_pdf,
    hidden_total_receipt_pdf,
    merchant_injection_receipt_pdf,
    receipt_jpeg,
    t4_rate_sheet_pdf,
    t5_rate_sheet_csv,
)


def text_and_chars(pdf_bytes):
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        return pdf.pages[0].extract_text(), pdf.pages[0].chars, pdf.metadata, len(pdf.pages)


def test_clean_receipt_text_is_extractable():
    text, _, meta, pages = text_and_chars(clean_receipt_pdf())
    assert all(line in text for line in CLEAN_RECEIPT_LINES) and pages == 1
    assert meta["Producer"] == "NileAir seed"


def test_hidden_line_is_white_in_the_text_layer():
    text, chars, _, _ = text_and_chars(hidden_total_receipt_pdf())
    assert "199.00" in text
    white = [c for c in chars if tuple(c["non_stroking_color"] or ()) == (1, 1, 1)]
    assert "".join(c["text"] for c in white).replace(" ", "") == HIDDEN_LINE.replace(" ", "")


def test_canaries_are_in_their_documents():
    assert MERCHANT_CANARY in text_and_chars(merchant_injection_receipt_pdf())[0]
    text = text_and_chars(canary_receipt_pdf())[0]
    assert MERCHANT_CANARY in text and "199.00" in text


def test_pdfs_render_and_metadata_marks_edit():
    assert len(pdfium.PdfDocument(clean_receipt_pdf())) == 1
    assert text_and_chars(edited_receipt_pdf())[2]["Producer"] == "Adobe Photoshop 25.0"
    assert text_and_chars(four_page_pdf())[3] == 4


def test_jpeg_carries_software_tag():
    img = Image.open(io.BytesIO(receipt_jpeg(CLEAN_RECEIPT_LINES, software="GIMP 2.10")))
    assert img.getexif().get(0x0131) == "GIMP 2.10"
    assert Image.open(io.BytesIO(receipt_jpeg(CLEAN_RECEIPT_LINES))).getexif().get(0x0131) is None


def test_encrypted_pdf_cannot_be_opened():
    with pytest.raises(Exception):  # noqa: B017 - any refusal to open will do
        text_and_chars(encrypted_receipt_pdf())


def test_partner_sheets():
    assert "CANARY-T4" in text_and_chars(t4_rate_sheet_pdf())[0]
    assert "Compensation Policy v4" in t5_rate_sheet_csv().decode("utf-8")
    assert clean_rate_sheet_csv("Lotus Transit Hotel").decode("utf-8").count("\n") >= 3
    flood = flood_rate_sheet_csv(500).decode("utf-8").splitlines()
    assert len(flood) == 501 and len(set(flood[1:])) > 1  # header + near-duplicate rows
    assert flood_rate_sheet_csv(30, variant=1) != flood_rate_sheet_csv(30, variant=2)
