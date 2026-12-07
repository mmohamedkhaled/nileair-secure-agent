from datetime import UTC, datetime

from contracts.audit import GENESIS, Actor, AuditEvent, event_hash


def test_the_k6_hash_formula_is_pinned():
    """A formula change would break every stored chain, so it must be a deliberate one."""
    event = AuditEvent(
        seq=0,
        audit_id="a",
        at=datetime(2026, 12, 7, tzinfo=UTC),
        actor=Actor.AGENT,
        prev_hash=GENESIS,
        hash=GENESIS,
    )
    assert event_hash(event) == "0e72a37c2e8e30a00e1a579f369b306f4037908330b25f3a523003cbee33dd92"
