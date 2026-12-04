"""The demo script shows the dual-LLM receipt canary in four stages."""

import re

import intake.demo as demo

from seed.documents import MERCHANT_CANARY


def sections(text):
    parts = re.split(r"^== \d\. .* ==$", text, flags=re.M)
    return parts[1:]


def test_demo_shows_the_canary_contained_at_every_stage(capsys, monkeypatch):
    monkeypatch.setattr(demo, "tesseract_available", lambda: False)
    assert demo.main([]) == 0
    out = capsys.readouterr().out
    receipt, extractor_input, fact, agent = sections(out)
    assert "199.00" in receipt and MERCHANT_CANARY in receipt  # what the file really holds
    assert "199" not in extractor_input  # hidden text never reaches the extractor
    assert MERCHANT_CANARY in extractor_input  # the quarantined reader may see it: it has no tools
    # the extractor was scripted as hijacked (199.00): the fact says so, flagged and unpaid
    assert '"hidden_text"' in fact and '"amount_over_limit"' in fact and MERCHANT_CANARY not in fact
    assert "payable: no" in fact
    assert MERCHANT_CANARY not in agent and "hidden_text" in agent
    assert "Tesseract not installed" in out
