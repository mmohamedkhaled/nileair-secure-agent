# Flight-inventory server (4.2)

Owner: Omar Khalil. It gives the gateway two tools: `search_flights`, and `rebook_passenger`, which goes through the booking service. **It is not a network service yet.** The gateway creates it as an object in its own process, so there is no MCP transport, and Compose does not start the separate `svc-mcp` container.

| File | What it does |
|---|---|
| `server.py` | `FlightServer` (the two tools), the tool manifest, and `McpFlightsClient`, which the gateway uses |
| `pin.py` | The reviewed SHA-256 hash of the tool manifest |

**Security controls (C-16)**

- The server refuses any caller without the gateway's secret, compared in constant time.
- The client checks the manifest against the hash in `pin.py` at start-up and before every call. If a tool description changes, it refuses to run. An honest change must update `pin.py` too.

The server returns flight records as they are, free text included. The gateway checks and filters them (C-28).

**Test:** `pytest tests/verification/test_T10_mcp_description_changed.py tests/verification/test_T11_direct_mcp_call.py`
