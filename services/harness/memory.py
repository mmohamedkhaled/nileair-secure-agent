"""Conversation memory (D3). Owner: Khaled.

Per conversation, the last 20 messages: 10 passenger messages, each with the agent's reply
to it. Nothing carries across cases: each case has its own history, and a new case
starts empty.

Each passenger message is stored twice:
- the original, for staff (M1: process 5 reads D3) and handoffs;
- a redacted copy (C-15), made once when the message is stored. This is the only version
  that goes back into the model's context.

Each turn also keeps an action record (DD-117): what NileAir's systems did during it, built
by code from the gateway's answers (harness.actions), never from model or passenger text.
Later turns show it to the model, so it does not lose track of what it already did.

Held in process memory for now. A database-backed D3 replaces this once the platform
layout (K8) gives svc-harness its database role; the methods stay the same.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from llm_client.redaction import Redacted, redact_text

MAX_TURNS = 10  # passenger messages kept, each with its reply: 20 messages (DD-25)


@dataclass(frozen=True)
class Turn:
    passenger_text: str  # original: never sent to the model
    passenger_redacted: str  # what the model sees
    agent_text: str  # the agent's reply as returned by the harness
    actions: str = ""  # DD-117: the gateway's answers this turn, built by code; may be empty


class ConversationMemory:
    """In-memory D3. ``key`` is the case ID (the harness chooses it; see Task 4)."""

    def __init__(self) -> None:
        self._turns: dict[str, deque[Turn]] = {}

    def history(self, key: str) -> list[Turn]:
        """This conversation's turns, oldest first. A copy: callers can't change the store."""
        return list(self._turns.get(key, ()))

    def add(
        self,
        key: str,
        passenger_text: str,
        agent_text: str,
        known: dict[str, Redacted] | None = None,
        actions: str = "",
    ) -> Turn:
        """Store one finished turn. The oldest turn drops out once there are MAX_TURNS."""
        turn = Turn(
            passenger_text=passenger_text,
            passenger_redacted=redact_text(passenger_text, known),
            agent_text=agent_text,
            actions=actions,
        )
        self._turns.setdefault(key, deque(maxlen=MAX_TURNS)).append(turn)
        return turn

    def forget(self, key: str) -> None:
        """Drop a conversation entirely (an idle guest session, DD-102)."""
        self._turns.pop(key, None)
