"""Agent harness (DFD process 3, service svc-harness). Owner: Mohamed Khaled.

A planner-executor loop: the context assembler (3.1) builds the model's context, the model
caller (3.2) sends it, and the tool-call parser (3.3) turns the reply into a validated tool
call or a final answer. The model proposes; the gateway disposes.

Modules so far:
- ``loop``: the entry point ``Harness.run_turn``: model caller (3.2), tool-call parser (3.3)
  and the C-14 loop limits.
- ``context``: the context assembler (3.1) for one passenger turn.
- ``spotlight``: C-23 delimited, source-tagged blocks for untrusted content.
- ``prompt``: the system prompt (CW-1).
- ``tools``: the tool schemas the model sees, generated from K2 (CW-1).
- ``memory``: conversation memory, D3 (CW-7).
- ``minimise``: C-15 prompt minimisation (allow-listed fields only) for tool results.

The decisions behind each module are in docs/milestone-2/design-decisions.md.
"""
