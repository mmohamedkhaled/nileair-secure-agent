# Control verification tests

One file per threat: `test_T<NN>_<short_name>.py`, owned by the person who owns that threat's control (see the work plan). Each test drives the attack with a benign canary and asserts that the control holds. The traceability matrix links each threat ID to its test file.

Tests run on `FakeLLM` by default. Tests that need the real model are marked `@pytest.mark.live` and run only with `pytest --live`.
