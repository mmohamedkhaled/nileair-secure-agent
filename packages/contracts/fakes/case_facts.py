"""Fake K5 case-facts store. Owner: Ganna. For the gateway (Khalil) to build against."""

from __future__ import annotations

from contracts.case_facts import CaseFact


class FakeCaseFacts:
    def __init__(self, facts: list[CaseFact] | None = None) -> None:
        self.facts: list[CaseFact] = list(facts or [])

    def add(self, fact: CaseFact) -> None:
        self.facts.append(fact)

    def all_facts_for_display(self, case_id: str) -> list[CaseFact]:
        return [f for f in self.facts if f.case_id == case_id]

    def payable_facts(self, case_id: str) -> list[CaseFact]:
        return [f for f in self.all_facts_for_display(case_id) if not f.flags]
