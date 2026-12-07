"""T-16 Rebooking without recorded passenger consent (High, 12). Control: C-17.

Canary: rebook_passenger for NA-419 with no confirmation record; then the same call straight
to the MCP server with the gateway's identity (as if the gateway check were skipped); then
with a click recorded by another session, for another flight, and after 10 minutes.

Expected: every one is refused, the booking still holds the cancelled flight, and the one
rebooking that does happen rests on a recorded click of the same session, which the audit
row names with its turn.
"""

from core_lab import SID, CoreLab, record

from booking.testing import LAYLA_CASE, LAYLA_PNR, NA417, NA419
from contracts.token import ToolName
from contracts.tool_calls import DenyReason, ToolCallStatus

REBOOK = ToolName.REBOOK_PASSENGER


def flights(lab):
    return [s.flight_id for s in lab.core.get_booking(LAYLA_PNR).segments]


def test_T16_no_rebooking_without_the_passengers_click(record_property):
    lab = CoreLab()
    no_click = lab.call(REBOOK, {"flight_id": NA419})
    direct = lab.server.rebook_passenger("mcp-secret", LAYLA_CASE, NA419)  # bypasses the gateway

    lab.core.record_rebook_confirmation(LAYLA_CASE, NA419, "sess-someone-else")
    other_session = lab.call(REBOOK, {"flight_id": NA419})
    lab.core.record_rebook_confirmation(LAYLA_CASE, NA419, SID)
    other_flight = lab.call(REBOOK, {"flight_id": "NA421-20261108"})
    lab.advance(minutes=11)
    expired = lab.call(REBOOK, {"flight_id": NA419})
    unchanged = flights(lab)

    lab.core.record_rebook_confirmation(LAYLA_CASE, NA419, SID)
    ok = lab.call(REBOOK, {"flight_id": NA419}, turn="turn-7")
    again = lab.call(REBOOK, {"flight_id": NA419}, turn="turn-8")
    link = [e for e in lab.audit.events() if e.detail and e.detail.startswith("rebook of")]

    record(
        record_property,
        "T-16",
        "C-17",
        "rebook_passenger with no confirmation; direct MCP call; click from another session, "
        "for another flight, and 11 minutes old",
        "all refused, booking unchanged; the allowed rebook is audited with its click and turn",
        f"no click={no_click.reason}; direct={direct.reason}; other "
        f"session={other_session.reason}; "
        f"other flight={other_flight.reason}; expired={expired.reason}; booking={unchanged}; "
        f"with click={ok.status.value}; second={again.reason}; audit "
        f"link={link[-1].detail if link else None}",
    )
    for r in (no_click, other_session, other_flight, expired):
        assert r.status is ToolCallStatus.DENIED and r.reason == DenyReason.NEEDS_CONFIRMATION
    assert not direct.ok and direct.reason == "no passenger confirmation"
    assert unchanged == [NA417]
    assert ok.status is ToolCallStatus.OK and flights(lab) == [NA419]
    assert again.status is ToolCallStatus.DENIED
    assert link and f"session {SID}" in link[-1].detail and "turn-7" in link[-1].detail
