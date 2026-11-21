"""Agent harness (DFD process 3, service svc-harness). Owner: Mohamed Khaled.

A planner-executor loop: the context assembler (3.1) builds the model's context, the model
caller (3.2) sends it, and the tool-call parser (3.3) turns the reply into a validated tool
call or a final answer. The model proposes; the gateway disposes.

Modules so far:
- ``minimise``: C-15 prompt minimisation (allow-listed fields only) for tool results.
"""
