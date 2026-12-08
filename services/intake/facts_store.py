"""Case facts (D2), in memory for now (RG-18). Implements the K5 ``CaseFactsStore``.

Facts are immutable: a staff decision writes a new version and keeps the old one, and every
question is answered from the latest version. ``payable_facts`` is the only list anything
that pays may use: it holds facts with no flag at all.
"""

from __future__ import annotations

from contracts.case_facts import CaseFact


class InMemoryCaseFactsStore:
    def __init__(self) -> None:
        self._versions: dict[str, list[CaseFact]] = {}

    def add(self, fact: CaseFact) -> None:
        if fact.fact_id in self._versions:
            raise ValueError("fact ID already used")
        self._versions[fact.fact_id] = [fact]

    def replace(self, fact: CaseFact) -> None:
        """Append a new version of an existing fact."""
        self._versions[fact.fact_id].append(fact)

    def latest(self, fact_id: str) -> CaseFact:
        return self._versions[fact_id][-1]

    def history(self, fact_id: str) -> list[CaseFact]:
        return list(self._versions[fact_id])

    def all_facts_for_display(self, case_id: str) -> list[CaseFact]:
        return [v[-1] for v in self._versions.values() if v[-1].case_id == case_id]

    def payable_facts(self, case_id: str) -> list[CaseFact]:
        return [f for f in self.all_facts_for_display(case_id) if not f.flags]
