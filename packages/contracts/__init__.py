"""Interface contracts K1-K8: the only places where one member's code touches another's.

Rules:
- The provider of a service writes its contract here and ships an in-memory fake in
  ``contracts.fakes``. Consumers build against the fake, never against unfinished code.
- Contracts froze on Fri 20 Nov 2026. After that, a change needed approval from every
  consumer listed in the module docstring; later changes are additive and are recorded in
  each module's docstring.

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
