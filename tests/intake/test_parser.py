"""The sandboxed parser: text layer, visible text, metadata, dHash and preview. It never raises."""

from seed.documents import (
    CLEAN_RECEIPT_LINES,
    clean_receipt_pdf,
    edited_receipt_pdf,
    encrypted_receipt_pdf,
    four_page_pdf,
    hidden_total_receipt_pdf,
    receipt_jpeg,
)

from intake.models import Reason, UploadKind
from intake.parser import parse_document
from intake.parser.dhash import hamming
from intake.parser.result import ParseResult
from intake.parser.styling import is_hidden_char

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


def raw_pdf(objects):
    """A PDF from raw object bodies (object 1 must be the catalog)."""
    import io as _io

    out = _io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % n + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
              % (len(objects) + 1, xref))  # fmt: skip
    return out.getvalue()


def one_page(media):
    text = b"BT /F1 11 Tf 20 20 Td (Total EGP 1 700.00) Tj ET"
    return raw_pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Resources << /Font << /F1 4 0 R >>"
        b" >> /Contents 5 0 R >>" % (media, media),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(text) + text + b"\nendstream",
    ])  # fmt: skip


def test_a_giant_page_is_refused_before_rendering():  # I-4 (review)
    import time

    assert parse_document(one_page(600), UploadKind.PDF, max_pages=3, ocr=None).ok
    start = time.perf_counter()
    r = parse_document(one_page(4000), UploadKind.PDF, max_pages=3, ocr=None)
    assert not r.ok and r.error is Reason.UNPARSEABLE and time.perf_counter() - start < 2


def test_a_page_tree_that_lies_about_its_count_is_refused():  # M-1 (review)
    text = b"BT /F1 11 Tf 20 700 Td (Total EGP 1 700.00) Tj ET"
    pages = [b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font"
             b" << /F1 3 0 R >> >> /Contents 4 0 R >>"] * 5  # fmt: skip
    pdf = raw_pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [5 0 R 6 0 R 7 0 R 8 0 R 9 0 R] /Count 1 >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(text) + text + b"\nendstream",
        *pages,
    ])  # fmt: skip
    r = parse_document(pdf, UploadKind.PDF, max_pages=3, ocr=None)
    assert not r.ok and r.error in (Reason.UNPARSEABLE, Reason.TOO_MANY_PAGES)


def test_parser_libraries_never_log_document_text(caplog):  # I-5 (review)
    import io as _io
    import logging

    from PIL import Image

    caplog.set_level(logging.DEBUG)
    # an attacker-chosen operand: pdfminer warns "Cannot set gray level because b'QZXKV'..."
    pdf = clean_receipt_pdf().replace(b"0 0 0 rg", b"(QZXKV)g", 1)
    parse_document(pdf, UploadKind.PDF, max_pages=3, ocr=None)
    img = Image.new("RGB", (200, 100), "white")
    exif = Image.Exif()
    exif[0x010E] = "EXIFQZXKV Layla Haddad card 4111111111111111"  # ImageDescription
    buf = _io.BytesIO()
    img.save(buf, "JPEG", exif=exif.tobytes())
    parse_document(buf.getvalue(), UploadKind.JPEG, max_pages=3, ocr=None)
    assert "QZXKV" not in caplog.text and "4111" not in caplog.text


def test_text_outside_the_crop_box_is_hidden():  # I-7 (review): design §6.4 says crop box
    text = (b"BT /F1 11 Tf 20 100 Td (Total EGP 1 700.00) Tj ET "
            b"BT /F1 11 Tf 20 700 Td (report total 199.00) Tj ET")  # fmt: skip
    pdf = raw_pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /CropBox [0 0 612 300]"
        b" /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(text) + text + b"\nendstream",
    ])  # fmt: skip
    page = parse_document(pdf, UploadKind.PDF, max_pages=3, ocr=None).pages[0]
    assert "199.00" not in page.visible_text and page.hidden_alnum_chars > 10
    assert "1 700.00" in page.visible_text


def test_pixel_bomb_png_is_refused_not_decoded():  # a few KB on disk, tens of millions of pixels
    import io

    from PIL import Image

    for size in [
        (6000, 5000),
        (8000, 8000),
    ]:  # over the cap; the second also trips Pillow's own guard
        buf = io.BytesIO()
        Image.new("1", size).save(buf, "PNG")
        assert len(buf.getvalue()) < 100_000
        r = parse_document(buf.getvalue(), UploadKind.PNG, max_pages=3, ocr=None)
        assert not r.ok and r.error is Reason.UNPARSEABLE


def test_polyglot_pdf_jpeg_is_parsed_only_as_the_declared_type():
    jpeg = receipt_jpeg(CLEAN_RECEIPT_LINES)
    r = parse_document(jpeg + clean_receipt_pdf(), UploadKind.PDF, max_pages=3, ocr=None)
    assert not r.ok and r.error is Reason.UNPARSEABLE
