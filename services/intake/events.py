"""Intake's structured events for the alert service (R-05b, RG-23, C-25).

One JSON object per line, appended to a file that ``svc-alerts`` reads (``--intake-events``):

    {"event": "intake.hidden_text_flag", "case_id": "...", "sha256": "<64 hex>", "at": "<ISO>"}

A partner upload's line has no ``case_id`` and carries ``partner_id`` instead; the alert
service ignores fields it does not know. A line holds IDs, a hash and a time only, never any
text from a document. Writing is best effort: a failure is logged and never raised, because
the flag on the fact already keeps the receipt from being paid.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

HIDDEN_TEXT_FLAG = "intake.hidden_text_flag"

logger = logging.getLogger("intake")


class EventLog:
    def __init__(
        self, path: Path, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self.path, self.clock = Path(path), clock
        self._lock = threading.Lock()  # uploads run in worker threads

    def hidden_text(
        self, sha256: str, *, case_id: str | None = None, partner_id: str | None = None
    ) -> None:
        fields = {"case_id": case_id, "sha256": sha256, "at": self.clock().isoformat()}
        fields["partner_id"] = partner_id
        self._append({"event": HIDDEN_TEXT_FLAG, **{k: v for k, v in fields.items() if v}})

    def _append(self, event: dict[str, str]) -> None:
        line = json.dumps(event) + "\n"
        try:
            with self._lock, self.path.open("a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            logger.error("intake.event_write_failed event=%s", event["event"])
