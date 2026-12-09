"""Alert rules and the sliding-window engine (C-25). Owner: Rinal.

Thresholds are first settings, chosen against M1's limits; tune them on the demo data
(M1 Section 11: "thresholds will be tuned"). Each rule counts signals of one kind in a
window, over the whole system or per case or session, and fires once per window per key,
so a flood produces one alert, not thousands.

Default rules (rationale and response for each: the monitoring runbook):

- voucher-rate: 21+ vouchers in 10 min, all cases (a poisoned rate sheet, T-4)
- voucher-rate-case: 4+ vouchers on one case in 1 h
- spend-80 / spend-100: the day's vouchers reach 80% / 100% of the $5,000 cap (BO-5)
- hidden-text: any hidden-text flag; hidden-text-burst: 3+ in 1 h (T-3)
- approval-volume / handoff-volume: 11+ in 1 h (T-31 at scale, T-37)
- rejected-calls-session: 5+ rejected calls in one session in 10 min (injection probing)
- rejected-calls: 30+ rejected calls in 10 min, all sessions (a campaign)
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from alerts.signals import Kind, Signal
from contracts.core_services import DAILY_CAP_CENTS  # $5,000 a day (BO-5): K3's own cap

RUNBOOK = "docs/milestone-2/runbook-monitoring-and-incidents.md"


class Severity(StrEnum):
    INFO = "info"
    HIGH = "high"
    CRITICAL = "critical"


class Scope(StrEnum):
    SYSTEM = "system"
    CASE = "case"
    SESSION = "session"


@dataclass(frozen=True)
class Rule:
    name: str
    kind: Kind
    window: timedelta
    threshold: int  # fires when the count in the window reaches this
    severity: Severity
    scope: Scope = Scope.SYSTEM
    anchor: str = ""  # section of the runbook


@dataclass(frozen=True)
class Alert:
    rule: str
    severity: Severity
    key: str  # "system", or the case or session ID
    count: int
    window_minutes: int
    at: datetime
    runbook: str

    def line(self) -> str:
        return (
            f"[{self.severity.upper()}] {self.rule}: {self.count} in {self.window_minutes} min "
            f"({self.key}). Runbook: {self.runbook}"
        )


_M = timedelta(minutes=1)
DEFAULT_RULES: tuple[Rule, ...] = (
    Rule("voucher-rate", Kind.VOUCHER_ISSUED, 10 * _M, 21, Severity.HIGH,
         anchor="voucher-rate"),
    Rule("voucher-rate-case", Kind.VOUCHER_ISSUED, 60 * _M, 4, Severity.HIGH, Scope.CASE,
         anchor="voucher-rate"),
    Rule("hidden-text", Kind.HIDDEN_TEXT_FLAG, 60 * _M, 1, Severity.INFO, anchor="hidden-text"),
    Rule("hidden-text-burst", Kind.HIDDEN_TEXT_FLAG, 60 * _M, 3, Severity.HIGH,
         anchor="hidden-text"),
    Rule("approval-volume", Kind.APPROVAL_FILED, 60 * _M, 11, Severity.HIGH,
         anchor="approval-and-handoff-volume"),
    Rule("handoff-volume", Kind.HANDOFF, 60 * _M, 11, Severity.HIGH,
         anchor="approval-and-handoff-volume"),
    Rule("rejected-calls-session", Kind.REJECTED_CALL, 10 * _M, 5, Severity.HIGH,
         Scope.SESSION, anchor="rejected-tool-calls"),
    Rule("rejected-calls", Kind.REJECTED_CALL, 10 * _M, 30, Severity.CRITICAL,
         anchor="rejected-tool-calls"),
)  # fmt: skip

SPEND_LEVELS = ((0.8, "spend-80", Severity.HIGH), (1.0, "spend-100", Severity.CRITICAL))

Sink = Callable[["Alert"], None]


class AlertEngine:
    def __init__(
        self,
        sinks: Iterable[Sink],
        rules: Iterable[Rule] = DEFAULT_RULES,
        daily_cap_cents: int = DAILY_CAP_CENTS,
    ) -> None:
        self.rules = tuple(rules)
        self.sinks = tuple(sinks)
        self.cap = daily_cap_cents
        self._seen: dict[tuple[str, str], deque[datetime]] = defaultdict(deque)
        self._fired: dict[tuple[str, str], datetime] = {}
        self._spend_fired: dict[str, str] = {}  # level -> the day it fired
        self.alerts: list[Alert] = []

    def feed(self, signal: Signal) -> list[Alert]:
        if signal.kind is Kind.SPEND_TODAY:
            return self._spend(signal)
        out = []
        for rule in self.rules:
            if rule.kind is not signal.kind:
                continue
            key = self._key(rule, signal)
            if key is None:
                continue
            seen = self._seen[(rule.name, key)]
            seen.append(signal.at)
            while seen and signal.at - seen[0] > rule.window:
                seen.popleft()
            last = self._fired.get((rule.name, key))
            if len(seen) >= rule.threshold and (last is None or signal.at - last > rule.window):
                self._fired[(rule.name, key)] = signal.at
                minutes = int(rule.window.total_seconds() // 60)
                out.append(
                    self._emit(
                        Alert(
                            rule.name,
                            rule.severity,
                            key,
                            len(seen),
                            minutes,
                            signal.at,
                            f"{RUNBOOK}#{rule.anchor}",
                        )  # fmt: skip
                    )
                )
        return out

    def raise_alert(self, name: str, severity: Severity, at: datetime, anchor: str) -> Alert:
        """For checks that are not counts, such as a broken audit chain."""
        return self._emit(Alert(name, severity, "system", 1, 0, at, f"{RUNBOOK}#{anchor}"))

    def _spend(self, s: Signal) -> list[Alert]:
        out, day = [], s.at.date().isoformat()
        for share, name, severity in SPEND_LEVELS:
            if s.value >= share * self.cap and self._spend_fired.get(name) != day:
                self._spend_fired[name] = day
                alert = Alert(name, severity, "system", s.value, 24 * 60, s.at, f"{RUNBOOK}#spend")
                out.append(self._emit(alert))
        return out

    @staticmethod
    def _key(rule: Rule, s: Signal) -> str | None:
        if rule.scope is Scope.SYSTEM:
            return "system"
        return s.case_id if rule.scope is Scope.CASE else s.session_id

    def _emit(self, alert: Alert) -> Alert:
        self.alerts.append(alert)
        for sink in self.sinks:
            try:
                sink(alert)
            except Exception:  # noqa: BLE001, S110 - one failing sink must not stop the others
                pass
        return alert
