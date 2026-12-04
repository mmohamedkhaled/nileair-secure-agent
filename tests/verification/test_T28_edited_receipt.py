"""T-28 Edited genuine receipt image (High, 12). Control: C-34 (receipt tamper checks).

Canary: the same receipt photo uploaded in two different cases, and a receipt PDF whose
metadata says it was saved by an image editor.

Expected: the second copy carries the duplicate flag and the edited one the edited flag; neither
is payable. The first, genuine upload stays payable.
"""

from intake.testing import GOOD_REPLY, WINDOW, build_test_pipeline

from contracts.case_facts import FactFlag
from seed.documents import CLEAN_RECEIPT_LINES, edited_receipt_pdf, receipt_jpeg


def test_T28_duplicates_across_cases_and_edited_files_are_not_payable(record_property):
    photo = receipt_jpeg(CLEAN_RECEIPT_LINES)
    pipe, _ = build_test_pipeline(ocr_lines=CLEAN_RECEIPT_LINES, reply=[GOOD_REPLY] * 3)
    first = pipe.submit_receipt("C1", WINDOW, photo, None)
    copy = pipe.submit_receipt("C2", WINDOW, photo, None)
    edited = pipe.submit_receipt("C3", WINDOW, edited_receipt_pdf(), None)

    record_property("threat", "T-28")
    record_property("canary", "same photo in cases C1 and C2; PDF produced by Adobe Photoshop")
    record_property("controls", "C-34")
    record_property("expected", "copy: duplicate; edited: edited; neither payable; first payable")
    record_property("observed", f"first={sorted(first.flags)} copy={sorted(copy.flags)} "
                                f"edited={sorted(edited.flags)}")  # fmt: skip

    assert first.flags == frozenset() and pipe.facts.payable_facts("C1")
    assert FactFlag.DUPLICATE in copy.flags and pipe.facts.payable_facts("C2") == []
    assert FactFlag.EDITED in edited.flags and pipe.facts.payable_facts("C3") == []
