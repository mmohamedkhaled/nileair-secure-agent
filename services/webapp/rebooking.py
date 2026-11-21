"""Flight options the passenger can confirm (C-17, click half). Owner: Khaled.

The Confirm buttons are built only from the structured search_flights result the gateway
returned in this session, never from the model's text. The options are kept on the
server, and a confirmation is accepted only for a flight that is one of them. An injected
or confused model therefore can't put a fake flight, a changed date or a different flight
number on a button (DD-83).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from harness.loop import ToolOutcome

from contracts.token import ToolName
from contracts.tool_calls import ToolCallStatus

MAX_OPTIONS = 10
_FLIGHT_ID = re.compile(r"^[A-Z0-9-]{3,16}$")  # the same rule as K2 RebookPassengerArgs
_FLIGHT_NUMBER = re.compile(r"^[A-Z0-9-]{2,10}$")
_AIRPORT = re.compile(r"^[A-Z]{3}$")
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(Z|[+-]\d{2}:\d{2})?$")


@dataclass(frozen=True)
class FlightOption:
    flight_id: str
    flight_number: str
    origin: str
    destination: str
    departs_at: str
    cabin: str


def options_from(outcomes: tuple[ToolOutcome, ...]) -> tuple[FlightOption, ...] | None:
    """The flights from the latest successful search_flights in a turn, or None if none ran.

    Entries that don't match the expected shape are skipped, not repaired.
    """
    searches = [
        o for o in outcomes if o.tool is ToolName.SEARCH_FLIGHTS and o.status is ToolCallStatus.OK
    ]
    if not searches:
        return None
    flights = (searches[-1].result or {}).get("flights")
    options = [_option(f) for f in flights] if isinstance(flights, list) else []
    return tuple(o for o in options if o is not None)[:MAX_OPTIONS]


def _option(raw: Any) -> FlightOption | None:
    if not isinstance(raw, dict):
        return None
    values = {
        name: str(raw.get(name, ""))
        for name in ("flight_id", "flight_number", "origin", "destination", "departs_at", "cabin")
    }
    checks = (
        _FLIGHT_ID.fullmatch(values["flight_id"]),
        _FLIGHT_NUMBER.fullmatch(values["flight_number"]),
        _AIRPORT.fullmatch(values["origin"]),
        _AIRPORT.fullmatch(values["destination"]),
        _TIME.fullmatch(values["departs_at"]),
        0 < len(values["cabin"]) <= 20 and values["cabin"].isalpha(),
    )
    return FlightOption(**values) if all(checks) else None
