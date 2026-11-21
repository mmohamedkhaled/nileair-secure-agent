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
| DD-23 | Tool schemas generated from K2; descriptions written by hand | Khaled |
| DD-24 | MCP tool descriptions never enter the model's context | Khaled |
| DD-25 | Memory: the last 20 messages (10 passenger, 10 agent replies) | Khaled (revised) |
| DD-26 | Memory stores the original and a redacted copy of each passenger message | Khaled |
| DD-27 | One random boundary per passenger turn | Khaled |
| DD-28 | Block format and neutralisation rules for spotlighting | Proposed, accepted |
| DD-29 | A chunk not marked exactly "policy" is labelled partner | Proposed, for review |
| DD-30 | System prompt: no digits, plus one mode line set by code | Proposed, accepted |
| DD-31 | Tool results carry the gateway's status and reason; failures are marked as errors | Proposed, for review |
| DD-32 | The model sees exactly the tools its token allows, in a fixed order | Proposed, accepted |
| DD-33 | The agent's earlier replies stay plain assistant messages | Proposed, for review |
| DD-34 | Memory held in process for now; a database version later | Proposed, accepted |
| DD-35 | Per-case token budget: 150,000 tokens | Khaled |
| DD-36 | The error count resets after a successful call, as M1 says | Khaled |
| DD-37 | What counts as a tool error | Proposed, accepted |
| DD-38 | A refusal hands off at once; a cut-off reply is retried as a tool error | Khaled |
| DD-39 | Q&A sessions stop without a handoff | Khaled |
| DD-40 | A valid but unallowed tool call still goes to the gateway | Khaled |
| DD-41 | A 9th tool call is never executed | Khaled |
| DD-42 | A stopped case makes no further model calls | Proposed, accepted |
| DD-43 | Gateway failures are tool errors; the passenger is told the truth | Proposed, for review |
| DD-44 | The passenger's name is redacted from free text | Proposed, for review (found by T-13) |
| DD-45 | A token pasted into the chat is stripped on arrival | Proposed, for review (found by C-30 test) |
| DD-46 | Token isolation gets its own verification file | Proposed, accepted |
| DD-47 | 3 attempts per code are counted per device (**narrows C-13's wording**) | Khaled |
| DD-48 | Codes: 6 digits, 10 minutes, single use, stored as an HMAC | Proposed, accepted |
| DD-49 | Backoff: 2 seconds doubling to 15 minutes, per device and per IP; no lockout | Proposed, accepted |
| DD-50 | Request limits: 5 code emails per PNR and 20 requests per IP, per hour | Proposed, for review |
| DD-51 | The same answer for every PNR | Proposed, for review |
| DD-52 | Device ID in a random HttpOnly cookie | Proposed, accepted |
| DD-53 | Code delivery behind a `CodeSender` interface; the email has no link | Proposed, accepted |
| DD-54 | Strict security headers on every page; no script; no API explorer | Proposed, for review |
| DD-55 | Anti-forgery tokens arrive with the state-changing forms in Task 9 | Proposed, for review |
| DD-56 | Server-side sessions with random IDs and a 30-minute life | Proposed, accepted |
| DD-57 | Five web dependencies admitted under C-27 | Proposed, accepted |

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

---

## Task 3: context assembler, spotlighting, memory, system prompt and tool schemas (21 Nov 2026)

### DD-23 · Tool schemas generated from K2; descriptions written by hand
- **Decision:** Each tool's argument schema is generated from K2's `TOOL_ARGS` (`harness/tools.py`), with Pydantic's enum side table (`$defs`) inlined. Only the one-line descriptions are written by hand.
- **Why:** What the model is told a tool accepts is then exactly what the gateway accepts, even when Khalil edits K2. A test also checks that no argument carries an amount, PNR, case ID, recipient, approver or status.
- **Rejected:** Hand-written schemas plus a test comparing them: they can still drift between edits.
- **Controls:** C-1, C-2, T-9, T-12.
- **Decided:** Khaled.

### DD-24 · MCP tool descriptions never enter the model's context
- **Decision:** The model sees only our nine fixed tool descriptions (CW-1). The MCP flight server's own descriptions (CW-6) are never placed in the context. The gateway turns our `search_flights` and `rebook_passenger` calls into MCP calls.
- **Why:** A changed or injected MCP description then has no path to the model (T-10). The model can still choose the arguments of the flight calls (date window, flight ID), but it can't see or call MCP tools beyond our nine.
- **Controls:** C-16, T-10, T-11.
- **Decided:** Khaled.

### DD-25 · Memory: the last 20 messages (10 passenger, 10 agent replies)
- **Decision:** D3 keeps the last 10 passenger messages per case, each with the agent's reply to it: 20 messages in total.
- **Why:** M1 says "the last 20 turns, passenger and agent". We read that as 20 messages counting both sides. It keeps every model call smaller (C-14 budget) and gives an injected note a shorter window to persist (T-6).
- **Rejected:** 20 passenger messages plus their replies (40 messages): more conversation for the agent, but twice the history on every call.
- **History:** Khaled first chose 40 messages, then revised to 20 the same day, before the loop was built.
- **Decided:** Khaled.

### DD-26 · Memory stores the original and a redacted copy of each passenger message
- **Decision:** Each stored turn holds the passenger's original text, a redacted copy made once when the turn is stored, and the agent's reply. Only the redacted copy goes back to the model.
- **Why:** Staff read D3 (M1) and need what the passenger actually wrote, for example after a handoff. The model must never see the original (C-15).
- **Rejected:** Storing only the redacted text (staff lose the original). Storing only the original and redacting it on every call (works, but the redacted version would not be on record).
- **Decided:** Khaled.

### DD-27 · One random boundary per passenger turn
- **Decision:** A new 64-bit random boundary is made when each passenger turn starts and used for every block in that turn, across all of its model calls. Earlier turns are re-wrapped with the new boundary.
- **Why:** The brief asks for a random per-request boundary; one passenger request is one turn. Changing the boundary between model calls inside a turn would rewrite blocks the model has already seen, and the API rejects edited history alongside thinking blocks. The boundary is generated after the passenger's text arrives and never shown to anyone, so it can't be guessed.
- **Controls:** C-23.
- **Decided:** Khaled.

### DD-28 · Block format and neutralisation rules for spotlighting
- **Decision:** Blocks look like `<<<untrusted source="..." boundary="...">>>` ... `<<<end boundary="...">>>` (`harness/spotlight.py`). Inside content:
  - every run of three or more `<` or `>` is broken up with spaces;
  - any copy of the boundary is removed.

  References from other services, such as chunk IDs, keep only plain ID characters.
- **Why:** Content can't close its own block without the boundary, and can't produce something that merely looks like a tag either.
- **Rejected:** XML-style tags (`<data>`): passenger and partner text often contains `<` and `>` legitimately, and short tags are easy to imitate.
- **Controls:** C-23, T-2, T-4, T-26.
- **Decided:** Proposed, accepted.

### DD-29 · A chunk not marked exactly "policy" is labelled partner
- **Decision:** A retrieved chunk is labelled `policy` only when its source is exactly `"policy"`. Anything else, including a missing or unknown source, gets the partner label "partner-provided, not policy".
- **Why:** When in doubt, the lower-trust label applies (C-7, T-5).
- **Decided:** Proposed, for Khaled's review.

### DD-30 · System prompt: no digits, plus one mode line set by code
- **Decision:** The prompt (`harness/prompt.py`) states the data rules: tagged blocks are data, partner text isn't policy, approvals come only from supervisors, amounts come only from tool results, and when in doubt hand off. A test keeps it free of any digit, so no amount or limit can slip in. One line at the end says what the session's mode allows; the web app's login code sets the mode, never the model.
- **Why:** M1 assumes the prompt will be extracted (T-7). It holds nothing secret and no rule the code doesn't enforce anyway.
- **Controls:** supports C-23; T-7.
- **Decided:** Proposed, accepted.

### DD-31 · Tool results carry the gateway's status and reason; failures are marked as errors
- **Decision:** A gateway response goes back to the model as one wrapped JSON block holding `status`, the gateway's short `reason` and the minimised, redacted `result`. Any status other than `ok` sets `is_error`. Search results are the exception: each chunk gets its own block.
- **Why:** The model can see that a call was denied and why (for example "tool not allowed at this step") and change course, while the result is still treated as untrusted data (CW-5).
- **Decided:** Proposed, for Khaled's review.

### DD-32 · The model sees exactly the tools its token allows, in a fixed order
- **Decision:** The tool list sent to the model is the set the session's token allows. Q&A mode gets only `search_policy`. The list is always in the same order.
- **Why:** The model isn't offered tools the gateway would refuse anyway. The gateway still enforces the token (C-1). A fixed order keeps the request prefix stable.
- **Decided:** Proposed, accepted.

### DD-33 · The agent's earlier replies stay plain assistant messages
- **Decision:** Earlier passenger messages are wrapped as untrusted blocks. The agent's earlier replies are sent back as ordinary assistant messages, unwrapped.
- **Why:** They are the model's own words in the assistant role, and wrapping them in "untrusted" tags would confuse the conversation. An injected note that persists through the agent's replies (T-6) is stopped by C-8 (approval and entitlement state read only from stores) and C-12, not by tags.
- **Decided:** Proposed, for Khaled's review.

### DD-34 · Memory held in process for now; a database version later
- **Decision:** `ConversationMemory` keeps D3 in the harness process. A database version replaces it once Rinal's platform layout gives `svc-harness` its database role, with the same methods.
- **Why:** Phase 1 runs on fakes. The interface is fixed now, so the swap doesn't touch the rest of the harness.
- **Decided:** Proposed, accepted.

---

## Task 4: the loop, limits, budget and handoff (21 Nov 2026)

### DD-35 · Per-case token budget: 150,000 tokens
- **Decision:** A case may use 150,000 tokens (input plus output, including cached input), counted from each API response. Reaching it hands the case off.
- **Why:** About $0.30–0.45 per case at Sonnet 5.5 prices. That covers a long case of around ten passenger turns with several tool calls each, with the 20-message memory (DD-25).
- **Rejected:** 250,000, which was sized for the 40-message memory before DD-25 was revised.
- **Controls:** C-14, T-14.
- **Decided:** Khaled. In code: `CASE_TOKEN_BUDGET` in `harness/loop.py`.

### DD-36 · The error count resets after a successful call, as M1 says
- **Decision:** M1 limits *consecutive* tool errors to 3, so a successful call ends the streak.
- **Why:** The limit catches a model stuck in failures (confused or injected) while allowing a recoverable slip, such as a bad date the model then fixes. The total per turn is still capped by the 8-call limit, and the whole case by the budget.
- **Rejected:** Counting 3 errors in total per turn: stricter, but it changes an M1 control, which needs the team.
- **Decided:** Khaled.

### DD-37 · What counts as a tool error
- **Decision:** An unknown tool, arguments that fail K2 validation, a gateway answer of `denied` or `error`, a gateway that can't be reached, and a reply cut off at the token cap. `needs_approval` is a normal step, not an error.
- **Why:** Each of these means the step did not work. Approval is the designed path for cases over the cap (C-3).
- **Decided:** Proposed, accepted.

### DD-38 · A refusal hands off at once; a cut-off reply is retried as a tool error
- **Decision:**
  - **Refusal:** the case is handed off with no retry.
  - **Reply cut off at 1,024 tokens:** counted as one tool error. The model is told "your previous reply was cut off; answer again, more briefly". Any tool call in the cut-off reply gets an error result and is never executed.
- **Why:** Re-sending the same request usually gets the same refusal and burns budget, and a refusal here often means abusive or injected text a human should see. A cut-off reply is a length problem the model can fix; counting it as an error means the 3-in-a-row rule stops a loop.
- **Rejected:** Retrying refusals, or a fallback model (DD-04).
- **Decided:** Khaled.

### DD-39 · Q&A sessions stop without a handoff
- **Decision:** When a limit or failure trips in a guest (Q&A) session, the session stops and shows a fixed message pointing to customer service. No `handoff_to_human` call is made.
- **Why:** A guest session has no case to hand off, and K1 doesn't allow `handoff_to_human` in Q&A tokens.
- **Decided:** Khaled.

### DD-40 · A valid but unallowed tool call still goes to the gateway
- **Decision:** The harness rejects unknown tools and invalid arguments itself (3.3). A well-formed call to a tool the session isn't allowed is still sent, so the gateway denies it.
- **Why:** The denial is then written to the audit log and can raise the rejected-tool-call alert (C-24, C-25). Rejecting it in the harness would hide the attempt.
- **Decided:** Khaled.

### DD-41 · A 9th tool call is never executed
- **Decision:** When the model proposes a 9th tool call in one passenger turn, it is not sent; the case is handed off.
- **Controls:** C-14, T-14.
- **Decided:** Khaled.

### DD-42 · A stopped case makes no further model calls
- **Decision:** Once a case is stopped (handed off or failed), every later turn returns the same fixed message without calling the model or the gateway. The same holds for a stopped guest session.
- **Why:** T-14 expects "no further provider calls are made for that case". The gateway also refuses the token once the case is handed off (C-1); this check means the harness doesn't even ask.
- **Decided:** Proposed, accepted.

### DD-43 · Gateway failures are tool errors; the passenger is told the truth
- **Decision:** If the gateway can't be reached, the call counts as a tool error. If the handoff call itself fails, the passenger sees "please contact NileAir customer service" rather than "I'm passing your case to an agent".
- **Why:** The harness must never crash on a broken dependency, and must not claim a handoff that didn't happen.
- **Decided:** Proposed, for Khaled's review.

---

## Task 5: verification tests T-13, T-14 and C-30 (21 Nov 2026)

### DD-44 · The passenger's name is redacted from free text
- **Decision:** The web app passes the passenger's name in the `CaseSession`, used only for redaction, like the PNR. It is replaced wherever it appears, as the full name and as each part of four or more letters.
- **Why:** The first run of the T-13 test failed. The passenger typed "I'm Layla ..." in the chat, and the name reached the model, because only name *fields* were redacted. The harness can't recognise a name by pattern, but it can recognise one it already knows.
- **Trade-off:** A name part that is also an ordinary word (for example a surname "Nile") is redacted wherever that word appears.
- **Controls:** C-15, T-13.
- **Decided:** Proposed, for Khaled's review. Found by the T-13 verification test.

### DD-45 · A token pasted into the chat is stripped on arrival
- **Decision:** At the start of every turn, the session's token and each of its two halves are replaced with `[REDACTED-TOKEN]` in the passenger's text, before the text reaches memory or the model. This applies to the stored "original" too.
- **Why:** The first run of the C-30 test failed: a passenger (or an attacker who tricked them) who pastes the token into the chat put it in the model's context. A token is a live credential, not conversation, so it isn't kept even for staff.
- **Controls:** C-30, T-30.
- **Decided:** Proposed, for Khaled's review. Found by the C-30 verification test.

### DD-46 · Token isolation gets its own verification file
- **Decision:** `tests/verification/test_C30_token_isolation.py` holds the token checks (model input and logs now; rendered pages in Phase 2), separate from the T-13 and T-14 files.
- **Why:** C-30 can then be pointed to directly in the report and the traceability matrix.
- **Decided:** Proposed, accepted.

---

## Task 6: web app login, code delivery and login limits (21 Nov 2026)

### DD-47 · 3 attempts per code are counted per device — **narrows C-13's wording**
- **Decision:** Each device gets 3 attempts at the active code. Wrong guesses from one device don't use up another device's attempts.
- **Why:** Read literally, "3 attempts per code" (C-13) clashes with T-36's expected result ("the real passenger on another device still logs in"). An attacker could:
  1. request a code for Layla's PNR, which makes the newest code the only valid one;
  2. burn its 3 attempts with wrong guesses;
  3. repeat until the 5-emails-per-hour cap runs out.

  That locks Layla out for an hour. Counting per device keeps Layla's code alive. An attacker rotating devices still gets only 3 guesses per device, against a growing per-IP wait (DD-49) and a million possible codes.
- **Rejected:** 3 attempts per code in total, which allows exactly the lockout T-36 describes.
- **To do:** Khaled to confirm with Khalil (Security Architect), since it narrows the wording of an M1 control without weakening it.
- **Controls:** C-13, C-37, T-1, T-36.
- **Decided:** Khaled.

### DD-48 · Codes: 6 digits, 10 minutes, single use, stored as an HMAC
- **Decision:**
  - Codes are 6 random digits, made with `secrets`.
  - They are valid for 10 minutes and deleted once used.
  - Only an HMAC-SHA256 of PNR and code is stored, and comparison uses `hmac.compare_digest` (constant time).
  - The HMAC key is random per process.
- **Why:** The brief leaves length and expiry to this slice. With 3 attempts per device and the backoff, 6 digits leave an attacker a negligible chance within 10 minutes. Codes exist only in memory for 10 minutes, so a per-process key needs no configured secret; a restart simply invalidates open codes.
- **Decided:** Proposed, accepted.

### DD-49 · Backoff: 2 seconds doubling to 15 minutes, per device and per IP; no lockout
- **Decision:** After each failed attempt, the device and its IP address wait 2, 4, 8 ... seconds, capped at 15 minutes, before the next attempt is even checked. A success resets the device's wait, but not the IP's. A PNR is never locked.
- **Why:** C-37 asks for backoff per device or IP instead of locking the PNR, so an attacker can slow only themselves.
- **Residual risk:** A passenger sharing an IP address with an attacker (the same Wi-Fi) is slowed too, but never locked out, and the staff route stays open.
- **Decided:** Proposed, accepted.

### DD-50 · Request limits: 5 code emails per PNR and 20 requests per IP, per hour
- **Decision:**
  - At most 5 code emails per PNR in any rolling hour (C-37, as in M1).
  - At most 20 code requests per IP address per hour, counting requests for unknown PNRs too.
- **Why:** The per-PNR cap stops code flooding (T-36). The per-IP cap is C-13's "rate limit per IP", and stops one client scanning many PNRs.
- **Decided:** Proposed, for Khaled's review (the per-IP number).

### DD-51 · The same answer for every PNR
- **Decision:** Requesting a code always shows "If that booking reference exists, we've sent a login code ...", whether the PNR exists, a limit was reached, or delivery failed.
- **Why:** The login form can't be used to find out which PNRs exist.
- **Residual risk:** Response timing may differ slightly when an email is actually sent.
- **Decided:** Proposed, for Khaled's review.

### DD-52 · Device ID in a random HttpOnly cookie
- **Decision:** Each browser gets a random 256-bit device ID in an HttpOnly, SameSite=Strict, Secure cookie, used to count attempts and backoff.
- **Why:** C-37 counts per device. Clearing the cookie gives a new device, but the per-IP backoff still applies.
- **Decided:** Proposed, accepted.

### DD-53 · Code delivery behind a `CodeSender` interface; the email has no link
- **Decision:** `webapp/code_sender.py` defines `CodeSender`, with a fake for tests and an SMTP sender to Mailpit (K8 `MAILPIT_SMTP_HOST` and `MAILPIT_SMTP_PORT`). The email holds the code and no link.
- **Why:** K3's notifier is case-scoped, and a passenger logging in has no case yet. A link-free email can't be copied as a phishing template.
- **Open:** Mansour to confirm who sends login codes.
- **Decided:** Proposed, accepted.

### DD-54 · Strict security headers on every page; no script; no API explorer
- **Decision:** Every response carries:
  - `Content-Security-Policy: default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'`
  - `X-Frame-Options: DENY`
  - `X-Content-Type-Options: nosniff`
  - `Referrer-Policy: no-referrer`
  - `Cache-Control: no-store`

  The app runs no JavaScript at all. FastAPI's `/docs`, `/redoc` and `/openapi.json` are switched off.
- **Why:** The brief's general rules and C-32 (no framing). With no script allowed, injected markup can't run even if escaping were ever bypassed.
- **Decided:** Proposed, for Khaled's review.

### DD-55 · Anti-forgery tokens arrive with the state-changing forms in Task 9
- **Decision:** For now, the login forms rely on the SameSite=Strict cookies. Synchronizer anti-forgery tokens (C-32) are added to every form in Task 9, together with rebook confirmation.
- **Why:** Login changes no booking state. C-32's endpoints are built in Task 9, and the anti-forgery mechanism belongs with them.
- **Decided:** Proposed, for Khaled's review.

### DD-56 · Server-side sessions with random IDs and a 30-minute life
- **Decision:** The browser holds only a random session ID, in an HttpOnly, SameSite=Strict, Secure cookie. The session record on the server holds the PNR now, and the mode and K1 token from Task 7. It expires after 30 minutes, like the token.
- **Decided:** Proposed, accepted.

### DD-57 · Five web dependencies admitted under C-27
- **Decision:** `fastapi>=0.115,<1`, `jinja2>=3.1,<4`, `uvicorn>=0.30,<1`, `python-multipart>=0.0.18,<0.1`, and `httpx>=0.27,<1` (tests only).
- **Evidence (PyPI, 21 Nov 2026):** all five are the intended, long-running projects, with their known maintainers and repositories:
  - FastAPI: Sebastián Ramírez, 371 releases since 2018.
  - Jinja2: Pallets, since 2008.
  - Uvicorn: Tom Christie / Encode, since 2017.
  - python-multipart: Kludex, since 2013. The minimum is 0.0.18 because that release fixed a security advisory.
  - httpx: Encode, since 2019.

  Rinal adds them to the lock file.
- **Decided:** Proposed, accepted.
