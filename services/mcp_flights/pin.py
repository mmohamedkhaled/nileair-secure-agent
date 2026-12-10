"""The reviewed hash of the MCP tool manifest (C-16, T-10, RQ-31).

The gateway pins *this recorded value*, not a hash computed from the server's own code. An
edit to ``MANIFEST`` in ``server.py`` therefore no longer moves the pin along with it: the
client refuses to start until this file is changed too, and a change here is a second line
in the diff for the reviewer (CODEOWNERS: Khalil). Recompute with
``python -c "from mcp_flights.server import manifest_hash; print(manifest_hash())"``.
"""

PINNED_MANIFEST_SHA256 = "81b984593483391aa696d619388daf33bc00f0efe11b7c82b5aad2c4bc4dd100"
