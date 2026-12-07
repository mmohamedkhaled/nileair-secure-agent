"""MCP flight-inventory server (4.2). Owner: Khalil. Called only by the gateway (C-16).

Two tools, ``search_flights`` and ``rebook_passenger`` (rebooking goes through K3). The
server accepts only the gateway's identity, a shared secret mounted into svc-gateway and
svc-mcp alone (K8), and publishes a tool manifest whose hash the gateway pins.

shortcut: in-process object with a secret check, not a network MCP transport. Upgrade when
Rinal's Compose network exists: same methods behind HTTP, secret as a Docker secret.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import date
from typing import Any

from contracts.core_services import CoreServices, RebookResult

MANIFEST = {
    "search_flights": {
        "description": "List flights on a route, cabin and date window.",
        "params": ["origin", "destination", "cabin", "date_from", "date_to"],
    },
    "rebook_passenger": {
        "description": "Move a case's passenger to another flight.",
        "params": ["case_id", "flight_id"],
    },
}


def manifest_hash(manifest: dict | None = None) -> str:
    body = json.dumps(MANIFEST if manifest is None else manifest, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()


class McpAuthError(Exception):
    pass


class FlightServer:
    def __init__(self, inventory: list[dict[str, Any]], core: CoreServices, secret: str) -> None:
        self.inventory, self.core, self._secret = inventory, core, secret
        self.manifest = MANIFEST  # tests swap this to simulate a changed description

    def _check(self, identity: str | None) -> None:
        if not identity or not hmac.compare_digest(identity, self._secret):
            raise McpAuthError("not the gateway")

    def list_tools(self, identity: str | None) -> dict:
        self._check(identity)
        return self.manifest

    def search_flights(self, identity, origin, destination, cabin, date_from: date, date_to: date):
        self._check(identity)
        return [
            f
            for f in self.inventory
            if f["origin"] == origin
            and f["destination"] == destination
            and f["cabin"] == cabin
            and date_from <= date.fromisoformat(f["departs_at"][:10]) <= date_to
        ]

    def rebook_passenger(self, identity, case_id: str, flight_id: str) -> RebookResult:
        self._check(identity)
        return self.core.rebook(case_id, flight_id)


class McpFlightsClient:
    """The gateway's side: refuses to start, or to call, if the manifest hash changed."""

    def __init__(self, server: FlightServer, secret: str, pinned_hash: str) -> None:
        self.server, self.secret, self.pinned = server, secret, pinned_hash
        self._verify()

    def _verify(self) -> None:
        if manifest_hash(self.server.list_tools(self.secret)) != self.pinned:
            raise McpAuthError("MCP tool manifest changed")  # C-16

    def search(self, origin, destination, cabin, date_from, date_to):
        self._verify()
        return self.server.search_flights(
            self.secret, origin, destination, cabin, date_from, date_to
        )

    def rebook(self, case_id: str, flight_id: str) -> RebookResult:
        self._verify()
        return self.server.rebook_passenger(self.secret, case_id, flight_id)
