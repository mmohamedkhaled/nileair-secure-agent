"""Fixed exchange rates and per-type caps, read from ``rates.toml`` (RG-05, RG-06).

``usd_cents`` takes the receipt's date, so a dated rate feed can replace the file later
without changing the validator; today every date uses the same table.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

DEFAULT_PATH = Path(__file__).with_name("rates.toml")


@dataclass(frozen=True)
class ReceiptPolicy:
    usd_per_unit: dict[str, Decimal]
    meal_per_day: int
    transport_per_day: int
    other_receipted_per_case: int

    @classmethod
    def load(cls, path: Path | None = None) -> ReceiptPolicy:
        data = tomllib.loads((path or DEFAULT_PATH).read_text(encoding="utf-8"))
        caps = data["caps_usd_cents"]
        return cls(
            usd_per_unit={code: Decimal(rate) for code, rate in data["usd_per_unit"].items()},
            meal_per_day=int(caps["meal_per_day"]),
            transport_per_day=int(caps["transport_per_day"]),
            other_receipted_per_case=int(caps["other_receipted_per_case"]),
        )

    def usd_cents(self, amount_cents: int, currency: str, on_date: date) -> int:
        """Minor units of ``currency`` to USD cents, rounded half up. Unknown currency: KeyError."""
        rate = self.usd_per_unit[currency]
        return int((Decimal(amount_cents) * rate).quantize(Decimal(1), rounding=ROUND_HALF_UP))
