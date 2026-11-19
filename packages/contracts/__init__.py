"""Interface contracts K1-K8: the only places where one member's code touches another's.

Rules (see docs/milestone-2/WORK_PLAN.md):
- The provider of a service writes its contract here and ships an in-memory fake in
  ``contracts.fakes``. Consumers build against the fake, never against unfinished code.
- Contracts freeze on Fri 20 Nov 2026. After that, a change needs approval from every
  consumer listed in the module docstring.

| ID | Module            | Provider | Consumers       |
|----|-------------------|----------|-----------------|
| K1 | token             | Khaled   | Khalil          |
| K2 | tool_calls        | Khalil   | Khaled          |
| K3 | core_services     | Mansour  | Khalil, Khaled  |
| K4 | retrieval         | Ganna    | Khalil          |
| K5 | case_facts        | Ganna    | Khalil          |
| K6 | audit             | Khalil   | Mansour, Rinal  |
| K7 | seed              | Ganna    | everyone        |
| K8 | runtime           | Rinal    | everyone        |
"""
