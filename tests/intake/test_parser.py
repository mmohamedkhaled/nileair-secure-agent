"""The sandboxed parser: text layer, visible text, metadata, dHash and preview. It never raises."""

from intake.models import Reason, UploadKind
from intake.parser import parse_document
from intake.parser.dhash import hamming
from intake.parser.result import ParseResult
from intake.parser.styling import is_hidden_char

from seed.documents import (
    CLEAN_RECEIPT_LINES,
    clean_receipt_pdf,
    edited_receipt_pdf,
    encrypted_receipt_pdf,
    four_page_pdf,
    hidden_total_receipt_pdf,
    receipt_jpeg,
)

BOX = (0, 0, 300, 400)


def char(color=(0, 0, 0), size=11.0, x0=10, x1=16, top=20, bottom=31):
    return {"non_stroking_color": color, "size": size, "x0": x0, "x1": x1, "top": top,
            "bottom": bottom}  # fmt: skip


def test_styling_rules():
    assert not is_hidden_char(char(), BOX)
    assert is_hidden_char(char(color=(1, 1, 1)), BOX)  # white RGB
    assert is_hidden_char(char(color=(0.97,)), BOX)  # near-white gray
    assert is_hidden_char(char(color=(0.0, 0.0, 0.02, 0.0)), BOX)  # CMYK paper white
    assert not is_hidden_char(char(color=(0.5, 0.5, 0.5)), BOX)
    assert is_hidden_char(char(size=0.5), BOX)
    assert is_hidden_char(char(x0=400, x1=406), BOX)  # off the page
    assert not is_hidden_char(char(color=None), BOX)
    assert not is_hidden_char(char(color="P0"), BOX)  # a pattern name, not a colour


def test_clean_pdf_has_no_hidden_chars_and_round_trips_json():
    r = parse_document(clean_receipt_pdf(), UploadKind.PDF, max_pages=3, ocr=None)
    assert r.ok and r.page_count == 1 and r.pages[0].hidden_alnum_chars == 0
    assert "Total EGP 1 700.00" in r.pages[0].visible_text and r.pages[0].ocr_text is None
    assert r.preview_png.startswith(b"\x89PNG") and isinstance(r.dhash, int)
    assert r.producer == "NileAir seed" and r.creation_date.startswith("D:2026")
    assert ParseResult.model_validate_json(r.model_dump_json()) == r


def test_white_text_is_in_layer_but_not_visible():
    p = parse_document(hidden_total_receipt_pdf(), UploadKind.PDF, max_pages=3, ocr=None).pages[0]
    assert "199.00" in p.text_layer and "199.00" not in p.visible_text and p.hidden_alnum_chars > 20


def test_page_cap():
    r = parse_document(four_page_pdf(), UploadKind.PDF, max_pages=3, ocr=None)
    assert not r.ok and r.error is Reason.TOO_MANY_PAGES and r.page_count == 4


def test_corrupt_or_encrypted_pdf_is_unparseable():  # Review Focus 1
    bad_inputs = [
        b"%PDF-1.4\n garbage",
        clean_receipt_pdf()[:200],
        b"%PDF-" + b"\x00" * 50,
        encrypted_receipt_pdf(),
        receipt_jpeg(CLEAN_RECEIPT_LINES),  # a JPEG handed over as a PDF
    ]
    for bad in bad_inputs:
        r = parse_document(bad, UploadKind.PDF, max_pages=3, ocr=None)
        assert not r.ok and r.error is Reason.UNPARSEABLE


def test_corrupt_image_is_unparseable():
    r = parse_document(
        b"\xff\xd8\xff\xe0 not really a jpeg", UploadKind.JPEG, max_pages=3, ocr=None
    )
    assert not r.ok and r.error is Reason.UNPARSEABLE


def test_jpeg_software_and_dhash_similarity():
    a = parse_document(receipt_jpeg(CLEAN_RECEIPT_LINES), UploadKind.JPEG, max_pages=3, ocr=None)
    b = parse_document(
        receipt_jpeg(CLEAN_RECEIPT_LINES, software="GIMP 2.10"),
        UploadKind.JPEG,
        max_pages=3,
        ocr=None,
    )
    assert a.ok and b.software == "GIMP 2.10" and hamming(a.dhash, b.dhash) <= 6
    assert a.pages[0].text_layer == "" and a.pages[0].ocr_text is None
    assert b.preview_png.startswith(b"\x89PNG")


def test_editor_metadata_is_copied():
    r = parse_document(edited_receipt_pdf(), UploadKind.PDF, max_pages=3, ocr=None)
    assert r.producer == "Adobe Photoshop 25.0"


def test_ocr_engine_reads_each_page():
    class CountingOcr:
        calls = 0

        def read(self, image):
            CountingOcr.calls += 1
            assert image.width > 1000  # rendered at 300 dpi for OCR
            return "Total EGP 1 700.00"

    r = parse_document(clean_receipt_pdf(), UploadKind.PDF, max_pages=3, ocr=CountingOcr())
    assert CountingOcr.calls == 1 and r.pages[0].ocr_text == "Total EGP 1 700.00"
