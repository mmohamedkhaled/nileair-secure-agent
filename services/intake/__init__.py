"""Intake and quarantine (DFD process 2). Owner: Ganna.

Receipts and partner listings are untrusted documents. Everything that opens one runs in
``intake.parser`` (the parser sandbox, C-29); the rest of intake only compares the parser's
JSON, redacts it, asks the tool-less extractor (C-4) and validates the answer (C-5, C-6,
C-28, C-34). See docs/milestone-2/design-intake-retrieval-seed.md.
"""
