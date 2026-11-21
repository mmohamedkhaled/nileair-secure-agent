# Design decisions: Khaled's slice

Owner: Mohamed Khaled (Agent & LLM). Covers the shared LLM client (`packages/llm_client/`), the harness (`services/harness/`) and the passenger web app (`services/webapp/`).

One entry per decision, newest at the bottom. Each entry gives the decision, why, the alternatives rejected, the controls or threats it serves, and who decided:

- **Khaled** — Khaled chose it explicitly.
- **Proposed, accepted** — the coding assistant proposed it as part of a task Khaled approved. Flagged for his review.
- **Open** — waiting for another team member.

Model settings have their own page with every value: [model-settings.md](model-settings.md). Decisions that change the Milestone 1 design are marked **Change since M1**; they feed the report's "what changed" section.

## Index

| ID | Decision | Decided |
|---|---|---|
| DD-01 | No temperature sent to either model (**Change since M1**) | Khaled |
| DD-02 | Thinking off for both models | Khaled |
| DD-03 | Effort: `medium` for the agent, `low` for the extractor | Khaled |
| DD-04 | No refusal fallback to another model | Khaled |
| DD-05 | No automatic retries; 30-second timeout | Proposed, accepted (implements M1, T-37) |
| DD-06 | API key read only from `ANTHROPIC_API_KEY` | Proposed, accepted |
| DD-07 | At most one tool call per model step | Proposed, accepted |
| DD-08 | Two error types, both handed to a human | Proposed, accepted |
| DD-09 | One client interface; FakeLLM implements it, additions only | Proposed, accepted |
| DD-10 | Draft receipt schema: enums, dates and integers only | Khaled asked for it; content open with Ganna |
| DD-11 | Official `anthropic` SDK 2.x, plain (non-streaming) requests | Proposed, accepted |
| DD-12 | Client tests drive the real SDK through a mock HTTP transport | Proposed, accepted |
| DD-13 | The PNR and the passenger's name never reach the model | Khaled |
| DD-14 | Minimisation by allow-list first, redaction second | Proposed, accepted |
| DD-15 | Booking allow-list: six flight fields per segment | Proposed, accepted |
| DD-16 | Text redaction patterns, including street addresses | Khaled (addresses); patterns proposed |
| DD-17 | Field-name redaction for structured data | Khaled |
| DD-18 | Typed placeholders such as `[REDACTED-CARD]` | Khaled |
| DD-19 | Exact-value redaction of values already known to be sensitive | Proposed, for review |
| DD-20 | Redaction runs on passenger-side content only | Proposed, for review |
| DD-21 | One final redaction pass over every request | Proposed, for review |
| DD-22 | Redaction is shared in `llm_client`; minimisation lives in the harness | Proposed, accepted |

---

## Task 1: shared LLM client (21 Nov 2026)

### DD-01 · No temperature sent to either model — **Change since M1**
- **Decision:** Send no `temperature`, `top_p` or `top_k`.
- **Why:** M1 specified 0.2 for the agent and 0 for the extractor. API version 2026-10-21, the default of SDK 2.x, rejects these fields on every model, and both of our models reject non-default values anyway.
- **Rejected:** Pinning an older API version to keep temperature. That would hold the SDK back for a setting that isn't a security control.
- **Controls:** None depend on it, so the threat model is unchanged.
- **Decided:** Khaled. In code: `llm_client/settings.py`.

### DD-02 · Thinking off for both models
- **Decision:** Agent: `thinking: {"type": "between_tools"}`. Extractor: `thinking: {"type": "disabled"}`.
- **Why:** Thinking tokens count against the 1,024-token limit per step (M1 R1), so with thinking on a step could run out of tokens in the middle of a tool call. Thinking off also keeps the rules for passing thinking blocks back simple. `between_tools` is the lowest setting Sonnet 5.5 accepts; it still returns short progress notes between tool calls.
- **Rejected:** Adaptive thinking at low effort. Its token use per step is less predictable under the 1,024 cap.
- **Decided:** Khaled.

### DD-03 · Effort: `medium` for the agent, `low` for the extractor
- **Decision:** `output_config.effort` is `medium` (agent) and `low` (extractor).
- **Why:** Effort is the remaining lever on how thorough the model is and how many tokens it spends. `between_tools` allows `high` or below. Extraction is a simple, schema-bound task.
- **Rejected:** `high` for the agent: more tokens per step against the per-case budget (C-14), with no measured gain.
- **Decided:** Khaled. Re-tune after the model-level runs if needed.

### DD-04 · No refusal fallback to another model
- **Decision:** The API's server-side fallback (re-running a declined request on another model) stays off. A refusal goes to a human.
- **Why:** It would silently switch models. M1 pins the model IDs and requires re-testing before any switch, and there is one provider for now.
- **Decided:** Khaled.

### DD-05 · No automatic retries; 30-second timeout
- **Decision:** `max_retries=0`, with a 30-second timeout per request.
- **Why:** M1 (T-37) sends timeouts, 429s and 5xx errors to a human, not into retry loops. The SDK retries twice by default.
- **Controls:** T-37, C-14.
- **Decided:** Proposed, accepted. Implements M1 as written.

### DD-06 · API key read only from `ANTHROPIC_API_KEY`
- **Decision:** The client reads the key from that one variable and passes it to the SDK explicitly. Our code never stores, logs or prints it.
- **Why:** Left alone, the SDK also looks for credentials in files on disk. Passing the key explicitly means it comes from one known place.
- **Rejected:** Letting the SDK find credentials itself.
- **Controls:** C-38 (secret scoping).
- **Decided:** Proposed, accepted.

### DD-07 · At most one tool call per model step
- **Decision:** `tool_choice: {"type": "auto", "disable_parallel_tool_use": true}`.
- **Why:** The 8-calls-per-turn limit (C-14) is then exact, and each call is validated, step-gated and audited on its own. Forcing a tool call (`any`/`tool`) is rejected on Sonnet 5.5.
- **Rejected:** Parallel tool calls: several proposed calls in one reply would complicate the limit and the audit trail.
- **Controls:** C-14, C-1, C-24.
- **Decided:** Proposed, accepted.

### DD-08 · Two error types, both handed to a human
- **Decision:** Every SDK error becomes `ProviderUnavailable` (timeout, network, 408, 429, 5xx) or `ProviderError` (everything else). Both share the base class `LLMError`.
- **Why:** The harness needs one `except` clause, and the two types are still separate in logs.
- **Rejected:** Exposing the SDK's 50+ error classes to the harness.
- **Controls:** T-37.
- **Decided:** Proposed, accepted.

### DD-09 · One client interface; FakeLLM implements it, additions only
- **Decision:** `llm_client.interface.LLMClient` has two methods, `chat` (with tools) and `extract_json` (no tools, one schema). `AnthropicClient` and `FakeLLM` both implement it. FakeLLM gained new fields and methods; its existing behaviour is unchanged, because teammates use it.
- **Why:** Tests run on exactly the interface production uses, with no API key.
- **Decided:** Proposed, accepted.

### DD-10 · Draft receipt schema: enums, dates and integers only
- **Decision:** `llm_client/receipt_schema.py` proposes the extractor's output: expense type, currency, date, total in cents, line items in cents, and a high/low confidence. There is no free-text field. Range checks are left to the validator.
- **Why:** C-28: text planted in a receipt has no field to travel in. Structured outputs can't express min/max bounds, so they belong in the validator (C-5).
- **Controls:** C-4, C-5, C-28, T-3, T-27.
- **Decided:** Khaled asked for a draft. The content is open with Ganna, who owns the final schema.

### DD-11 · Official `anthropic` SDK 2.x, plain requests
- **Decision:** `anthropic>=2.8,<3` (2.12.0 installed). Plain requests, not streaming. No batches, caching, server tools or other features; the reasons are in [model-settings.md](model-settings.md), section 4.
- **Why:** The official SDK, checked under C-27. Replies are capped at 1,024 tokens, and the chat sanitizer needs the whole reply before rendering anything.
- **Decided:** Proposed, accepted.

### DD-12 · Client tests drive the real SDK through a mock HTTP transport
- **Decision:** Tests build the real SDK client with a transport that records each request and returns canned responses.
- **Why:** Tests check the exact request body the API would receive and real SDK error handling, with no network and no key.
- **Rejected:** Replacing the SDK with a stub object, which wouldn't test the SDK's real error classes or retry setting.
- **Decided:** Proposed, accepted.

---

## Task 2: prompt minimisation and redaction (21 Nov 2026)

### DD-13 · The PNR and the passenger's name never reach the model
- **Decision:** The booking summary sent to the model has no PNR and no name. A `pnr` or person-name field in any tool result is replaced. The session's PNR is also redacted wherever it appears in text (DD-19).
- **Why:** No tool takes a PNR or a name. They come from the token and case state. Data the model never sees can't be leaked by an injected reply (backs up C-9 against T-8).
- **Controls:** C-15, T-13, T-8.
- **Decided:** Khaled.

### DD-14 · Minimisation by allow-list first, redaction second
- **Decision:** Tool results are first reduced to allow-listed fields (`harness/minimise.py`), then redacted (`llm_client/redaction.py`).
- **Why:** An allow-list also drops fields nobody has thought of yet, such as a field K3 adds later. Pattern-based redaction alone always misses some formats.
- **Rejected:** A deny-list of known personal fields as the only layer.
- **Controls:** C-15.
- **Decided:** Proposed, accepted.

### DD-15 · Booking allow-list: six flight fields per segment
- **Decision:** Only `flight_number`, `origin`, `destination`, `departs_at`, `cabin` and `status` of each segment reach the model.
- **Why:** That's enough for the agent to talk about the disruption. Eligibility (ticketing date, refunds) is decided in code, so the agent doesn't need those fields. The booked segment's internal `flight_id` isn't needed either, because rebooking uses the alternative flight's ID from `search_flights`.
- **Decided:** Proposed, accepted.

### DD-16 · Text redaction patterns
- **Decision:** Free text is redacted for:
  - emails;
  - card numbers that pass the Luhn check;
  - phone numbers starting `+`, `00` or a local `0`, checked by digit count;
  - passport-like IDs and 14-digit Egyptian national IDs;
  - street addresses: a house number, up to four capitalised words, then a street word.
- **Why:**
  - The Luhn check keeps booking references and other long numbers intact.
  - The digit-count check keeps dates and amounts intact.
  - Requiring capitalised words keeps text like "2 km from Tahrir Square" intact.
- **Known gaps (residual risk):**
  - free-form addresses with no street word;
  - addresses typed all in lower case;
  - phone numbers in unusual layouts.
- **Decided:** Khaled (addresses included); the patterns were proposed.

### DD-17 · Field-name redaction for structured data
- **Decision:** In tool results, a field whose name contains a sensitive word is replaced whole, whatever it holds: a string, a number or a nested object.
  - The words include email, phone, address, card, passport, pnr, payment and similar.
  - A person-name field counts too, but `hotel_name` does not.
  - Names are split into words, so `hotel` never matches `tel`.
  - Words are checked in a fixed order, so `emailAddress` counts as an email.
  - True/false flags such as `email_sent` and empty values are kept.
- **Why:** Structured data can hold personal data in formats no text pattern catches.
- **Controls:** C-15, T-13.
- **Decided:** Khaled asked for fields as well as text.

### DD-18 · Typed placeholders
- **Decision:** `[REDACTED-EMAIL]`, `-CARD`, `-PHONE`, `-ID`, `-ADDRESS`, plus `-PNR`, `-NAME` and `-PAYMENT` for the field rules. Placeholders contain no digits and no `@`, so redacting twice changes nothing.
- **Why:** The model still knows a value was there and of what kind, so it can say "I can't see your card number" instead of acting confused.
- **Decided:** Khaled (the last three were added for DD-17).

### DD-19 · Exact-value redaction of values already known to be sensitive
- **Decision:** The caller can pass exact values it knows are sensitive, such as this session's PNR. They are replaced in any letter case. Values under 4 characters are ignored.
- **Why:** It catches a known value in any format, where a pattern can't. A 6-character PNR pattern would also redact ordinary words.
- **Decided:** Proposed, for Khaled's review.

### DD-20 · Redaction runs on passenger-side content only
- **Decision:** Only `user` messages are redacted (passenger text and tool results). The model's own replies are passed back exactly as returned.
- **Why:** The API rejects edited thinking blocks. The model only ever saw redacted input, so its replies can't contain more.
- **Decided:** Proposed, for Khaled's review.

### DD-21 · One final redaction pass over every request
- **Decision:** `redact_messages` runs over the whole request just before every provider call, on top of redacting each piece as it enters the context. Task 4 wires it in.
- **Why:** If a later change forgets to redact something, the final pass still catches it.
- **Trade-off:** NileAir's own policy text is redacted too, so a customer-service phone number in a policy chunk reaches the model as `[REDACTED-PHONE]`. That's acceptable: the customer-service fallback message is fixed text shown by the web app (C-37), not something the agent writes.
- **Decided:** Proposed, for Khaled's review.

### DD-22 · Redaction is shared in `llm_client`; minimisation lives in the harness
- **Decision:** `redact_text`, `redact_data` and `redact_messages` are in `packages/llm_client/redaction.py`. The booking allow-list is in `services/harness/minimise.py`.
- **Why:** Ganna's extractor can reuse the redaction functions, while the allow-list is specific to the agent's task.
- **Decided:** Proposed, accepted.
