"""Token budgets for C-14. Owner: Khaled.

- Per conversation: a logged-in case may use 150,000 tokens, a Q&A session 50,000.
- Across all Q&A sessions together: at most 1,000,000 tokens in any rolling hour. This is
  what stops many IP addresses at once (DD-61); per-IP limits alone can't.
- Before every model call the harness estimates the request (deliberately high) plus the
  full output cap, and doesn't make a call that could cross a budget (DD-59). ASCII text
  counts at 2 characters per token; every byte of any other character counts as a whole
  token, which is the most a byte-level tokenizer can use (DD-100).
- A conversation runs one turn at a time (loop.py), and the all-guests meter reserves each
  call's estimate before the call, so parallel requests can't all pass the same check
  (DD-100). What remains is the estimate's own error on deliberately unusual ASCII text,
  which the check after each call bounds to a single call.
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from llm_client.settings import AGENT_MAX_TOKENS

from contracts.token import Mode

CASE_TOKEN_BUDGET = 150_000  # logged-in action-mode case (DD-35)
GUEST_TOKEN_BUDGET = 50_000  # Q&A session, guest or logged-in but not eligible (DD-58)
GUEST_TOKENS_PER_HOUR = 1_000_000  # all Q&A sessions together (DD-61)
CHARS_PER_TOKEN_ESTIMATE = 2  # real text is about 4 per token, so this over-estimates


def budget_for(mode: Mode) -> int:
    return CASE_TOKEN_BUDGET if mode is Mode.ACTION else GUEST_TOKEN_BUDGET


def estimate_call_tokens(
    system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
) -> int:
    """A deliberately high estimate of one call: its input plus the full output cap."""
    text = json.dumps([system, messages, tools], ensure_ascii=False)
    ascii_chars = sum(1 for ch in text if ch < "")
    other_bytes = len(text.encode("utf-8")) - ascii_chars
    return ascii_chars // CHARS_PER_TOKEN_ESTIMATE + other_bytes + 1 + AGENT_MAX_TOKENS


class RollingTokenMeter:
    """Tokens spent in any rolling hour, against one shared limit."""

    def __init__(
        self,
        limit: int = GUEST_TOKENS_PER_HOUR,
        window_seconds: float = 3600,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self.clock = clock
        self._spent: deque[tuple[float, int]] = deque()
        self._lock = threading.Lock()

    def used(self) -> int:
        with self._lock:
            return self._used()

    def has_room(self, tokens: int) -> bool:
        with self._lock:
            return self._used() + tokens <= self.limit

    def add(self, tokens: int) -> None:
        with self._lock:
            self._spent.append((self.clock(), tokens))

    def reserve(self, tokens: int) -> bool:
        """Check and hold ``tokens`` in one step; False if they don't fit (DD-100)."""
        with self._lock:
            if self._used() + tokens > self.limit:
                return False
            self._spent.append((self.clock(), tokens))
            return True

    def settle(self, reserved: int, used: int) -> None:
        """Replace a reservation with what the call really used."""
        self.add(used - reserved)

    def _used(self) -> int:
        cutoff = self.clock() - self.window_seconds
        while self._spent and self._spent[0][0] <= cutoff:
            self._spent.popleft()
        return sum(tokens for _, tokens in self._spent)
