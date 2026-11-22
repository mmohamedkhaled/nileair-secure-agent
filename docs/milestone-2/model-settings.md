# Model settings

Owner: Mohamed Khaled (Agent & LLM). Covers the shared LLM client in `packages/llm_client/`, which the harness (process 3) and the extractor (process 2) both use.

The values live in code in [`packages/llm_client/settings.py`](../../packages/llm_client/settings.py). This page explains each one. **Change the two together.** Tests in `tests/llm_client/` check that the client sends these values.

Last checked against the Claude API documentation and the `anthropic` Python SDK 2.12.0 on 21 Nov 2026.

## 1. Models

| Role | Model ID | Set by | Used for |
|---|---|---|---|
| Agent | `claude-sonnet-5-5` | `NILEAIR_AGENT_MODEL` | The harness's planner–executor loop (3.2) |
| Extractor | `claude-haiku-5-5` | `NILEAIR_EXTRACTOR_MODEL` | Reading receipts into typed facts (C-4) |

Model IDs are configuration, not code (K8), and are pinned (M1, R7). There is no default in code: if a variable is unset, the client refuses to start. Several settings below are specific to these two models (for example `between_tools` exists only on Sonnet 5.5). **Re-check this page and re-run the tests before switching either model.**

## 2. Settings sent on every request

| Setting | Agent (`chat`) | Extractor (`extract_json`) | Why |
|---|---|---|---|
| `max_tokens` | 1,024 | 1,024 | M1 R1: 1,024 output tokens per step. A reply that hits the cap is asked again, more briefly (section 5) |
| `thinking` | `{"type": "between_tools"}` | `{"type": "disabled"}` | Thinking off. Thinking tokens count against `max_tokens`, so with thinking on a step could run out of tokens in the middle of a tool call. `between_tools` is Sonnet 5.5's lowest setting (`disabled` is rejected on it); it still returns short progress notes between tool calls as `thinking` blocks |
| Effort (`output_config.effort`) | `medium` | `low` | How thorough the model is and how many tokens it spends. `between_tools` allows `high` or below. Extraction is a simple, schema-bound task |
| `temperature`, `top_p`, `top_k` | not sent | not sent | API version 2026-10-21 rejects them on every model, and both models reject non-default values. **Change since M1**, which specified 0.2 (agent) and 0 (extractor) |
| `tools` | The K2 tool schemas, limited to the token's mode (built in Task 3) | none | The extractor has no tools (C-4, dual-LLM pattern) |
| `tool_choice` | `{"type": "auto", "disable_parallel_tool_use": true}` | not sent | At most one tool call per step, so the 8-calls-per-turn limit (C-14) is exact and each call is validated and audited on its own. Forcing a tool (`any`/`tool`) is rejected on Sonnet 5.5 |
| Output format (`output_config.format`) | not used | `json_schema` with one schema | Forces the reply into a single JSON shape. Draft schema: [`receipt_schema.py`](../../packages/llm_client/receipt_schema.py) (for Ganna) |
| `system` | The harness system prompt (CW-1) | The extractor's prompt (Ganna) | Holds no secrets and no limits the code doesn't already enforce (T-7) |
| `stop_sequences` | not used | not used | Not needed |
| `metadata.user_id` | not sent | not sent | Prompt minimisation (C-15): no identifier is sent that the task doesn't need |

## 3. Client settings

| Setting | Value | Why |
|---|---|---|
| API key | `ANTHROPIC_API_KEY` only | Read from the environment and passed to the SDK explicitly, so the SDK never falls back to credential files on disk. Never stored in our objects, logged or printed |
| Retries (`max_retries`) | 0 | T-37: a timeout, 429 or 5xx goes to a human straight away, not into a retry loop. The SDK retries twice by default |
| Timeout | 30 seconds per request, plus a 120-second deadline per passenger turn | A hung request becomes an outage (T-37) instead of a stuck passenger. The SDK's 30 seconds applies to each phase (connecting, sending, each wait for data), not to the request as a whole, so the harness also stops any turn that runs past 120 seconds and treats it as an outage (DD-108) |
| API version | `2026-10-21` | The default of SDK 2.x |
| Streaming | off | Replies are capped at 1,024 tokens, so a plain request is quick enough. The chat sanitizer (C-9) needs the complete reply before anything is rendered |
| SDK | `anthropic>=2.8,<3` (2.12.0 installed) | Official SDK. Licence Apache-2.0. Brings in `httpx2` (BSD-3-Clause) |

## 4. API features we don't use

| Feature | Why not |
|---|---|
| Message Batches API | Batches run asynchronously and can take up to 24 hours; a passenger is waiting for a reply. Could be considered for offline evaluation runs, but the C-23 model-level trials go through the same client as production so they test the real code path |
| Prompt caching | Not enabled yet. The system prompt and tool schemas are probably below the minimum cacheable size. A possible cost saving later; cached tokens would still count toward the case budget |
| Server-side refusal fallback | Would silently switch to a different model. M1 pins the model and requires re-testing before any switch, and a refusal goes to a human |
| Server tools (web search, web fetch, code execution) | The agent must reach nothing outside the gateway (TB-8), and no external services are allowed |
| MCP connector | The flight-inventory MCP server is reached only through the gateway (C-16), never by the model directly |
| Strict tool use (`strict: true`) | Strict mode can't express K2's length and pattern rules, so the harness validates every call against K2 `TOOL_ARGS` in code (3.3) anyway |
| Compaction, context editing | Memory is capped at the last 20 turns of the case (D3), so the context stays small |
| Message threads | Beta, and not covered by zero data retention. The harness rebuilds the context on every request for spotlighting (C-23) |
| Mid-conversation system messages | Not needed. Untrusted content is spotlighted in delimited blocks instead (C-23) |
| Files API, PDF and image input | Raw uploads never reach the agent; it sees only validated facts (C-4, C-28). The extractor's input format is Ganna's decision |
| Token counting endpoint | The budget counts real usage from each response (C-14) |
| Fast mode, Priority Tier | Not offered for Sonnet 5.5 |

## 5. How replies are handled

The client returns the reply. The harness loop (`services/harness/loop.py`) decides what happens next; the client executes nothing.

| `stop_reason` | Meaning | Handling |
|---|---|---|
| `end_turn` | The model finished | Final reply, sent through the sanitizer (C-9) |
| `tool_use` | The model proposed a tool call | Validated against K2, then sent to the gateway with the token attached outside the context (3.3) |
| `max_tokens` | Cut off at 1,024 tokens | Counted as a tool error and asked again, more briefly; a tool call in a cut-off reply is never executed. Three in a row hand the case off (DD-38) |
| `refusal` | The model declined | Handoff to a human, no fallback model |

The assistant's content blocks are kept exactly as returned and appended to the conversation unchanged, because the API rejects edited thinking blocks. Within one passenger turn the history is only ever appended to. Across turns, memory keeps only the passenger's and the agent's text, so no thinking block is ever replayed after the context is rebuilt.

**Errors.** The client turns every SDK error into one of two types, and the harness hands the case to a human on either:

| Error | Raised for |
|---|---|
| `ProviderUnavailable` | Timeout, network failure, HTTP 408, 429 or any 5xx (T-37) |
| `ProviderError` | Missing configuration, HTTP 400/401/403/404, or an extractor reply that isn't a complete JSON object |

**Usage.** Each reply carries `input_tokens` (including any cached input) and `output_tokens`, taken from the API response. The harness adds them to the per-case token budget (C-14).

## 6. Data sent to the provider

Every request crosses TB-11 to the provider. C-15 limits what crosses, in two layers:

1. **Minimisation:** only allow-listed fields reach the model, for every tool. For the booking that means six flight fields per segment, with no PNR, name, email, ticketing or payment data. Flight results keep the six option fields, with no free-text remarks; tools whose results the model doesn't need return only the gateway's status ([`harness/minimise.py`](../../services/harness/minimise.py), DD-98).
2. **Redaction:** emails, Luhn-valid card numbers, phone numbers, passport-like and national IDs, and street addresses are replaced in text, after look-alike characters are normalised (DD-103). Fields whose names mark them as personal data are replaced whole, and the session's known PNR, the passenger's name and the session's token are replaced wherever they appear ([`llm_client/redaction.py`](../../packages/llm_client/redaction.py)).

The decisions behind both layers are DD-13 to DD-22 in [design-decisions.md](design-decisions.md). The provider's retention terms are recorded in M1, R7. All data in this project is synthetic.

## 7. Changes since Milestone 1

Each change is also an entry in [design-decisions.md](design-decisions.md).

- **Temperature removed** (M1: 0.2 agent, 0 extractor). The current API rejects it; see section 2.
- **Thinking and effort set explicitly.** M1 didn't specify them; the current models think by default.
- **One tool call per step** (`disable_parallel_tool_use`). M1 didn't specify it.

## 8. Open items

- **Ganna:** agree the `extract_json` interface and the draft receipt schema (currencies, the `confidence` field, line items).
- **Rinal:** add `anthropic` and `httpx2` to the lock file and SBOM (note the SDK's Apache-2.0 licence).
