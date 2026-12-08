# Retrieval and policy ingest (DFD 4.5)

Owner: Omar Ganna (Data & Retrieval). Design: [design-intake-retrieval-seed.md](../../docs/milestone-2/design-intake-retrieval-seed.md), §9.

Retrieval answers the agent's `search_policy` tool through the K4 contract, `search(query, k) -> SearchResult`. The gateway calls it in process.

## Two indexes, two levels of trust

| Index | Holds | Written by | Trust |
|---|---|---|---|
| Policy (D4) | NileAir's policy Markdown (`policy/`, two-reviewer merge) | CI only, via the ingest command | Trusted |
| Partner (D9) | Partner hotels' and meal outlets' rate sheets | Intake, per partner, each partner replacing only its own chunks | Untrusted |

## What `search` guarantees (C-7)

- **At most one partner chunk** in any result (also enforced by the K4 `SearchResult` model), and at most four chunks in total. A flood of partner chunks can't push policy out of the results (T-22), and one injected rate sheet reaches the agent at most once per search (T-4).
- **Every chunk carries its source.** The harness labels partner chunks "partner-provided, not policy".
- **Duplicates are removed** across both indexes and across partners. When a partner chunk copies a policy chunk, the policy chunk is kept (T-5).
- **The query is untrusted model output.** It is cleaned, cut to 500 characters, and only ever embedded, never built into SQL.
- **No real match returns nothing**, not noise. A minimum score is applied.

## Modules

| Module | What it does |
|---|---|
| `chunker.py` | Policy Markdown by heading (about 400 tokens, 50 of overlap); partner text by paragraph or line; IDs limited to the characters the harness keeps |
| `embedder.py` | `HashingEmbedder` for tests and CI (no download); `BgeEmbedder` for BAAI/bge-small-en-v1.5, loaded only through the checksum loader (pinned revision, SHA-256, safetensors only; install with `pip install -e ".[embeddings]"`) |
| `index.py` | In-memory vector index grouped by owner; pgvector comes later (RG-18) |
| `search.py` | `SearchService`, the C-7 merge |
| `ingest.py` | `python -m retrieval.ingest policy/ --check` |
| `testing.py` | A small synthetic policy and partner-chunk helpers, for tests and the demo |
| `main.py`, `service.py` | The `svc-retrieval` entrypoint (`uvicorn retrieval.main:app`), built from K8: the checked model, the policy index, `/healthz` and the internal `POST /v1/search` behind the caller key |
| `client.py` | `HttpRetrieval`, the gateway's drop-in K4 client for the search door |

## Ingest

```bash
PYTHONPATH="packages;services;." python -m retrieval.ingest policy --check   # Windows
PYTHONPATH=packages:services:. python -m retrieval.ingest policy --check     # Linux/macOS
```

`--check` prints `files=N chunks=M`, then one `chunk_id sha256` line per chunk. Without `--check` the command exits with status 2: there is no persistent index to write until pgvector exists (RG-18, RG-21), and only CI may write the policy index.

Optional front matter in each policy file sets the reference the agent sees (RG-11):

```markdown
---
doc_id: policy/hotels
version: v4
---
```
