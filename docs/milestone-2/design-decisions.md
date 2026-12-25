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
| DD-02 | Thinking off for both models (**not achieved on Z.AI; see DD-111**) | Khaled |
| DD-03 | Effort: `medium` for the agent, `low` for the extractor | Khaled |
| DD-04 | No refusal fallback to another model | Khaled |
| DD-05 | No automatic retries; 30-second timeout (**amended by DD-108**) | Proposed, accepted (implements M1, T-37) |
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
| DD-16 | Text redaction patterns, including street addresses (**amended by DD-103**) | Khaled (addresses); patterns proposed |
| DD-17 | Field-name redaction for structured data | Khaled |
| DD-18 | Typed placeholders such as `[REDACTED-CARD]` | Khaled |
| DD-19 | Exact-value redaction of values already known to be sensitive | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-20 | Redaction runs on passenger-side content only | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-21 | One final redaction pass over every request | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-22 | Redaction is shared in `llm_client`; minimisation lives in the harness | Proposed, accepted |
| DD-23 | Tool schemas generated from K2; descriptions written by hand | Khaled |
| DD-24 | MCP tool descriptions never enter the model's context | Khaled |
| DD-25 | Memory: the last 20 messages (10 passenger, 10 agent replies) | Khaled (revised) |
| DD-26 | Memory stores the original and a redacted copy of each passenger message | Khaled |
| DD-27 | One random boundary per passenger turn | Khaled |
| DD-28 | Block format and neutralisation rules for spotlighting | Proposed, accepted |
| DD-29 | A chunk not marked exactly "policy" is labelled partner | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-30 | System prompt: no digits, plus one mode line set by code | Proposed, accepted |
| DD-31 | Tool results carry the gateway's status and reason; failures are marked as errors | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-32 | The model sees exactly the tools its token allows, in a fixed order | Proposed, accepted |
| DD-33 | The agent's earlier replies stay plain assistant messages | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-34 | Memory held in process for now; a database version later | Proposed, accepted |
| DD-35 | Per-case token budget: 150,000 tokens | Khaled |
| DD-36 | The error count resets after a successful call, as M1 says | Khaled |
| DD-37 | What counts as a tool error | Proposed, accepted |
| DD-38 | A refusal hands off at once; a cut-off reply is retried as a tool error | Khaled |
| DD-39 | Q&A sessions stop without a handoff | Khaled |
| DD-40 | A valid but unallowed tool call still goes to the gateway | Khaled |
| DD-41 | A 9th tool call is never executed | Khaled |
| DD-42 | A stopped case makes no further model calls | Proposed, accepted |
| DD-43 | Gateway failures are tool errors; the passenger is told the truth | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-44 | The passenger's name is redacted from free text | Proposed; reviewed by Khaled on 25 Dec 2026 (found by T-13) |
| DD-45 | A token pasted into the chat is stripped on arrival | Proposed; reviewed by Khaled on 25 Dec 2026 (found by C-30 test) |
| DD-46 | Token isolation gets its own verification file | Proposed, accepted |
| DD-47 | 3 attempts per code are counted per device (**narrows C-13's wording**; bounded by DD-94) | Khaled |
| DD-48 | Codes: 6 digits, 10 minutes, single use, stored as an HMAC | Proposed, accepted |
| DD-49 | Backoff: 2 seconds doubling to 15 minutes, per device and per IP; no lockout (**superseded by DD-95**) | Proposed, accepted |
| DD-50 | Request limits: 5 code emails per PNR and 20 requests per IP, per hour (**amended by DD-97**) | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-51 | The same answer for every PNR (**amended by DD-107**) | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-52 | Device ID in a random HttpOnly cookie | Proposed, accepted |
| DD-53 | Code delivery behind a `CodeSender` interface; the email has no link | Proposed, accepted |
| DD-54 | Strict security headers on every page; no script; no API explorer | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-55 | Anti-forgery tokens arrive with the state-changing forms in Task 9 | **Superseded by DD-73** |
| DD-56 | Server-side sessions with random IDs and a 30-minute life | Proposed, accepted |
| DD-57 | Five web dependencies admitted under C-27 | Proposed, accepted |
| DD-58 | Q&A sessions get a 50,000-token budget | Khaled |
| DD-59 | Budgets are hard ceilings: a check before every model call (**amended by DD-100**) | Khaled |
| DD-60 | Guest sessions: 5 per IP per hour and 20 per IP per day | Khaled |
| DD-61 | All Q&A sessions together: at most 1,000,000 tokens per hour | Khaled |
| DD-62 | Guest challenge: proof-of-work, one self-hosted script on one page. Amended 10 Dec: the chat page also runs our own `chat.js` (send without a reload); CSP `script-src 'self'; connect-src 'self'`, no inline script, no eval, text built with `textContent` | Khaled; Khalil's amendment reviewed by Khaled on 25 Dec 2026 |
| DD-63 | The C-14 cost model behind DD-58 to DD-61 | Khaled asked for it |
| DD-64 | Logged-in passengers who aren't eligible get Q&A mode | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-65 | Eligibility fails closed | Proposed, accepted |
| DD-66 | Token minting: tools by mode, key from the K8 path, no start without it | Proposed, accepted |
| DD-67 | The token and name are left out of the session's printed form | Proposed, accepted |
| DD-68 | Chat turns: 1,000 characters, one every 3 seconds, 30 per hour | Khaled |
| DD-69 | Redaction patterns run in linear time (found while testing) | Proposed, accepted |
| DD-70 | A spending cap on the Anthropic account | Open: Rinal |
| DD-71 | Agent replies are plain text: no Markdown, HTML or images | Khaled (asked for the best option) |
| DD-72 | Links only to three static help pages | Khaled (asked for the best option) |
| DD-73 | Anti-forgery tokens on every form, login and guest included | Khaled (asked for the best option) |
| DD-74 | Personal data is redacted from replies too | Proposed, accepted |
| DD-75 | Invisible and control characters removed; replies capped at 2,000 characters | Proposed, accepted |
| DD-76 | Nothing is ever marked as safe HTML | Proposed, accepted |
| DD-77 | Replies are stored as written and sanitized every time they are shown | Proposed, accepted |
| DD-78 | Log-out ends the session on the server | Proposed, accepted |
| DD-79 | One passenger can never reach another's data: the analysis | Khaled asked for it |
| DD-80 | A fixed note: amounts are confirmed only in the entitlement panel | Proposed, accepted |
| DD-81 | Chat turns are checked before the model; post/redirect/get | Proposed, accepted |
| DD-82 | Bare domains and IP addresses are removed from replies too (**amended by DD-101**) | Khaled |
| DD-83 | Confirm buttons come only from the structured search_flights result | Khaled |
| DD-84 | The entitlement panel reads the ledger through a local interface | Khaled |
| DD-85 | The click only records the confirmation; the gateway does the rest | Khaled |
| DD-86 | After the click, the agent is told in fixed, code-written words | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-87 | Flight options are checked field by field; bad ones are dropped | Proposed, accepted |
| DD-88 | One confirmation per search; a new search replaces the options | Proposed, accepted |
| DD-89 | The confirm endpoint's rules (C-32) | Proposed, accepted |
| DD-90 | The entitlement panel: amounts from integer cents, action mode only | Proposed, accepted |
| DD-91 | Web verification tests run through the real pages, with a simulated clock | Proposed, accepted |
| DD-92 | T-1's attacker is as patient as possible | Proposed, accepted |
| DD-93 | T-36 residual: flooding can slow a login for up to an hour, never lock it (**superseded by DD-96**) | Proposed; reviewed by Khaled on 25 Dec 2026 |
| DD-94 | Each code accepts at most 10 wrong attempts in total, from all devices | Khaled (asked for the best option) |
| DD-95 | The backoff is per device on each IP address, never per address alone | Khaled (asked for the best option) |
| DD-96 | While the email cap holds, the latest code stays valid (up to an hour) | Khaled (asked for the best option) |
| DD-97 | Code requests: 100 per IP address per hour | Khaled (asked for the best option) |
| DD-98 | Every tool's result is allow-listed, and the token is redacted from results too | Khaled (asked for the best option) |
| DD-99 | Request size is limited before anything is read | Khaled (asked for the best option) |
| DD-100 | One turn at a time per conversation; guest budget reserved before each call | Khaled (asked for the best option) |
| DD-101 | Sanitizer: linear-time link matching, nothing hides a URL, look-alikes normalised | Khaled (asked for the best option) |
| DD-102 | In-process state is bounded | Khaled (asked for the best option) |
| DD-103 | Redaction covers more formats | Khaled (asked for the best option) |
| DD-104 | A result that can't be prepared is a tool error; a 500 keeps the headers | Khaled (asked for the best option) |
| DD-105 | K1 accepts only canonical base64 | Khaled (asked for the best option) |
| DD-106 | Spotlighting normalises look-alikes before breaking up tags | Khaled (asked for the best option) |
| DD-107 | Login codes can be sent from a background thread | Khaled (asked for the best option) |
| DD-108 | A passenger turn has a 120-second deadline | Khaled (asked for the best option) |
| DD-109 | Each review attack becomes a verification test | Proposed, accepted |
| DD-110 | Provider chosen by configuration: Z.AI for both roles (**Change since M1**) | Khaled |
| DD-111 | On a provider that doesn't enforce the schema, the extractor's JSON is asked for and checked in code (**amends DD-02**) | Proposed, accepted |
| DD-112 | Base URL fixed per provider, never from the environment | Proposed, accepted |
| DD-113 | The send_email description lists the three template IDs | Khaled (asked for the best option) |
| DD-114 | Space-separated thousands joined before the extractor reads them | Khaled (asked for the best option); Ganna's approval as code owner needed (RQ-29) |
| DD-115 | Product scenarios on the real model, run by hand | Khaled asked for the scenarios; the set is proposed, accepted |
| DD-116 | The rebook description says to pass the flight_id | Khaled |
| DD-117 | Each turn keeps an action record built from the gateway's answers | Khaled |
| DD-118 | A test for every trust boundary and every threat, guarded by the matrix | Khaled |
| DD-119 | An attack for every part | Khaled |
| DD-120 | Act only when asked; redact emails before known names | Khaled |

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
- **Amended by DD-108:** the 30 seconds applies to each phase of a request, so each passenger turn also has a 120-second deadline.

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
- **Amended by DD-103:** more card, email, phone, passport, address and field-name formats; look-alike characters normalised first.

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
- **Updated:** names of 3 letters or more are now redacted, as whole words (DD-103). Other known values still need at least 4 characters.
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026.

### DD-20 · Redaction runs on passenger-side content only
- **Decision:** Only `user` messages are redacted (passenger text and tool results). The model's own replies are passed back exactly as returned.
- **Why:** The API rejects edited thinking blocks. The model only ever saw redacted input, so its replies can't contain more.
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026.

### DD-21 · One final redaction pass over every request
- **Decision:** `redact_messages` runs over the whole request just before every provider call, on top of redacting each piece as it enters the context. Task 4 wires it in.
- **Why:** If a later change forgets to redact something, the final pass still catches it.
- **Trade-off:** NileAir's own policy text is redacted too, so a customer-service phone number in a policy chunk reaches the model as `[REDACTED-PHONE]`. That's acceptable: the customer-service fallback message is fixed text shown by the web app (C-37), not something the agent writes.
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026.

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
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026.

### DD-30 · System prompt: no digits, plus one mode line set by code
- **Decision:** The prompt (`harness/prompt.py`) states the data rules: tagged blocks are data, partner text isn't policy, approvals come only from supervisors, amounts come only from tool results, and when in doubt hand off. A test keeps it free of any digit, so no amount or limit can slip in. One line at the end says what the session's mode allows; the web app's login code sets the mode, never the model.
- **Why:** M1 assumes the prompt will be extracted (T-7). It holds nothing secret and no rule the code doesn't enforce anyway.
- **Controls:** supports C-23; T-7.
- **Decided:** Proposed, accepted.

### DD-31 · Tool results carry the gateway's status and reason; failures are marked as errors
- **Decision:** A gateway response goes back to the model as one wrapped JSON block holding `status`, the gateway's short `reason` and the minimised, redacted `result`. Any status other than `ok` sets `is_error`. Search results are the exception: each chunk gets its own block.
- **Why:** The model can see that a call was denied and why (for example "tool not allowed at this step") and change course, while the result is still treated as untrusted data (CW-5).
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026.

### DD-32 · The model sees exactly the tools its token allows, in a fixed order
- **Decision:** The tool list sent to the model is the set the session's token allows. Q&A mode gets only `search_policy`. The list is always in the same order.
- **Why:** The model isn't offered tools the gateway would refuse anyway. The gateway still enforces the token (C-1). A fixed order keeps the request prefix stable.
- **Decided:** Proposed, accepted.

### DD-33 · The agent's earlier replies stay plain assistant messages
- **Decision:** Earlier passenger messages are wrapped as untrusted blocks. The agent's earlier replies are sent back as ordinary assistant messages, unwrapped.
- **Why:** They are the model's own words in the assistant role, and wrapping them in "untrusted" tags would confuse the conversation. An injected note that persists through the agent's replies (T-6) is stopped by C-8 (approval and entitlement state read only from stores) and C-12, not by tags.
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026.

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
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026.

---

## Task 5: verification tests T-13, T-14 and C-30 (21 Nov 2026)

### DD-44 · The passenger's name is redacted from free text
- **Decision:** The web app passes the passenger's name in the `CaseSession`, used only for redaction, like the PNR. It is replaced wherever it appears, as the full name and as each part of four or more letters.
- **Why:** The first run of the T-13 test failed. The passenger typed "I'm Layla ..." in the chat, and the name reached the model, because only name *fields* were redacted. The harness can't recognise a name by pattern, but it can recognise one it already knows.
- **Trade-off:** A name part that is also an ordinary word (for example a surname "Nile") is redacted wherever that word appears.
- **Controls:** C-15, T-13.
- **Updated:** name parts of 3 letters or more are now redacted, as whole words (DD-103).
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026. Found by the T-13 verification test.

### DD-45 · A token pasted into the chat is stripped on arrival
- **Decision:** At the start of every turn, the session's token and each of its two halves are replaced with `[REDACTED-TOKEN]` in the passenger's text, before the text reaches memory or the model. This applies to the stored "original" too.
- **Why:** The first run of the C-30 test failed: a passenger (or an attacker who tricked them) who pastes the token into the chat put it in the model's context. A token is a live credential, not conversation, so it isn't kept even for staff.
- **Controls:** C-30, T-30.
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026. Found by the C-30 verification test.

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
- **Amended by DD-94:** per-device counting alone left the total number of guesses at one code unbounded for an attacker with many addresses. Each code now also dies after 10 wrong attempts in total.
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
- **Superseded by DD-95:** the per-IP backoff let one attacker on a shared address block every passenger there (and, behind a proxy, the whole site). The backoff is now per device on each address.

### DD-50 · Request limits: 5 code emails per PNR and 20 requests per IP, per hour
- **Decision:**
  - At most 5 code emails per PNR in any rolling hour (C-37, as in M1).
  - At most 20 code requests per IP address per hour, counting requests for unknown PNRs too. (**Amended by DD-97:** now 100.)
- **Why:** The per-PNR cap stops code flooding (T-36). The per-IP cap is C-13's "rate limit per IP", and stops one client scanning many PNRs.
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026 (the per-IP number).

### DD-51 · The same answer for every PNR
- **Decision:** Requesting a code always shows "If that booking reference exists, we've sent a login code ...", whether the PNR exists, a limit was reached, or delivery failed.
- **Why:** The login form can't be used to find out which PNRs exist.
- **Residual risk:** Response timing may differ slightly when an email is actually sent.
- **Amended by DD-107:** a background sender removes the timing difference once it is wired in.
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026.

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
- **Updated:** two pages now run a script from our own origin: the guest page runs `pow.js` and the chat page runs `chat.js` (DD-62). Inline scripts are still blocked everywhere.
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026.

### DD-55 · Anti-forgery tokens arrive with the state-changing forms in Task 9
- **Decision:** For now, the login forms rely on the SameSite=Strict cookies. Synchronizer anti-forgery tokens (C-32) are added to every form in Task 9, together with rebook confirmation.
- **Why:** Login changes no booking state. C-32's endpoints are built in Task 9, and the anti-forgery mechanism belongs with them.
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026.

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

---

## Task 7: modes, token minting, guest sessions, budgets and chat limits (21 Nov 2026)

### DD-58 · Q&A sessions get a 50,000-token budget
- **Decision:** A Q&A session, whether a guest or a logged-in passenger who isn't eligible, may use 50,000 tokens. Logged-in action cases keep 150,000 (DD-35).
- **Why:** Policy questions need a few short answers, not a rebooking. Before this, every guest session had the full case budget, which made guests the cheapest way to spend NileAir's money.
- **Rejected:** 30,000 (proposed first; Khaled chose more room for genuine questions).
- **Controls:** C-14, T-14.
- **Decided:** Khaled. In code: `GUEST_TOKEN_BUDGET` in `harness/budget.py`.

### DD-59 · Budgets are hard ceilings: a check before every model call
- **Decision:** Before every model call the harness estimates the request at 2 characters per token and adds the 1,024-token output cap. If that could take the conversation past its budget, the call isn't made and the case stops as over budget. The check after each call, on real usage, stays.
- **Why:** Checking only after a call let one large call overshoot by up to about 55,000 tokens (DD-63), so a "50,000" budget really meant about 105,000. Real text runs at about 4 characters per token, so the estimate errs high: a conversation may stop slightly early on its last call, never late.
- **Amended by DD-100:** parallel turns each passed the check on their own, and non-ASCII text could be under-estimated. A conversation now runs one turn at a time, the guest meter reserves before each call, and non-ASCII bytes count as whole tokens.
- **Controls:** C-14, T-14.
- **Decided:** Khaled.

### DD-60 · Guest sessions: 5 per IP per hour and 20 per IP per day
- **Decision:** At most 5 new guest sessions per IP address in any rolling hour, and 20 in any rolling day. The limits are counted only after the challenge is solved, so failed attempts can't use up someone else's allowance.
- **Why:** 10 per hour (first proposed) was generous. The daily cap was added after the cost model showed one address could still spend up to $36 a day under the hourly limit alone. It is now about $6.
- **Trade-off:** Many real passengers share one airport Wi-Fi address during a mass disruption. They are not blocked from help: logging in with a booking reference isn't subject to these limits.
- **Decided:** Khaled.

### DD-61 · All Q&A sessions together: at most 1,000,000 tokens per hour
- **Decision:** The harness keeps one rolling-hour meter for all Q&A sessions. When the next call could take it past 1,000,000 tokens, guests get a fixed reply ("Guest help is busy right now. Log in with your booking reference, or try again later.") and no model call is made. The session isn't stopped: it can try again once there is room. Logged-in action cases are never counted or affected.
- **Why:** Per-IP limits can't stop an attacker with many addresses (a botnet or cheap cloud machines). Without this ceiling, 1,000 addresses could cost about $1,500 an hour (DD-63). With it, guest spending is at most about $2–6 an hour whatever happens, and the disruption work for logged-in passengers carries on.
- **Residual risk:** During such an attack, genuine guests are also told to log in or wait.
- **Controls:** C-14, T-14.
- **Decided:** Khaled.

### DD-62 · Guest challenge: proof-of-work, one self-hosted script on one page
- **Decision:** Before a guest's first turn, the browser must find a number whose SHA-256, taken together with a server-issued challenge, starts with 16 zero bits. That takes about 65,000 tries on average, measured at about 0.6 seconds in Node. The challenge is HMAC-signed, expires after 5 minutes and works once. The guest page alone may run one script, our own `/static/pow.js` (`script-src 'self'`). Every other page still allows no script at all, and no inline script is allowed anywhere.
- **Why:** The brief asks for a self-hosted challenge with no third-party CAPTCHA. Proof-of-work makes every guest session cost the client real work.
- **Rejected:** A no-JavaScript question rendered by the server ("What is 7 plus 5?"): bots answer it trivially.
- **Residual risk:** Native code solves the puzzle in milliseconds. It stops cheap scripted abuse, not a determined attacker. The real cost controls are DD-58 to DD-61.
- **Updated:** on 10 Dec 2026 Khalil changed the chat page to run our own `chat.js` too, so a message is sent without a reload. Its CSP is `script-src 'self'; connect-src 'self'`: no inline script and no eval. The script builds text with `textContent`.
- **Decided:** Khaled. Khalil's 10 Dec amendment reviewed by Khaled on 25 Dec 2026.

### DD-63 · The C-14 cost model behind DD-58 to DD-61
**Assumptions:**
- About 4 characters per token for normal text; adversarial text can approach 1.
- Sonnet 5.5 at $2 per million input tokens and $10 per million output tokens.

**Largest single call in a guest session:**
- System prompt and the one guest tool: about 500 tokens.
- Memory of 20 messages: up to about 20,000.
- The new message (1,000 characters): up to about 1,000.
- Eight search results (4 chunks × 4,000 characters each): up to about 32,000.
- Output: 1,024.
- Total: **about 55,000 tokens.** That is larger than the whole guest budget, which is why DD-59 adds a check before each call.

| Exposure | Before the Task 7 changes | After |
|---|---|---|
| One guest session | up to about 105,000 tokens (overshoot) | at most 50,000: $0.10 (input-heavy) to $0.30 (output-heavy) |
| One IP address, per hour | 10 sessions, about $3 | 5 sessions, $0.50–1.50 |
| One IP address, per day | about $72 | 20 sessions, about $2–6 |
| 1,000 IP addresses, per hour | about $1,500 | at most 1,000,000 tokens: about $2–6 |
| One logged-in case | up to about 205,000 tokens | at most 150,000: $0.30–0.90 |
| A mass disruption: 300 logged-in cases | | worst case about $270; real cases far less |

Logged-in cases are not an open door: each one needs a real PNR and the code sent to that booking's email.

- **Decided:** Khaled asked for the calculation, which found the gaps closed by DD-59, DD-60 (the daily cap) and DD-61.

### DD-64 · Logged-in passengers who aren't eligible get Q&A mode
- **Decision:** A passenger who logs in successfully but whose booking K3 says isn't eligible gets a Q&A session (search_policy only). It has the Q&A budget and counts against the all-guests ceiling, but not against the guest per-IP limits, because they passed the login.
- **Why:** M1 (R1): "a logged-in passenger with no eligible disrupted booking gets only search_policy".
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026 (the treatment under the guest ceiling).

### DD-65 · Eligibility fails closed
- **Decision:** If K3 can't be reached, raises an error, or says "eligible" without a case ID, the passenger gets Q&A mode, never action mode.
- **Why:** When in doubt, a session gets fewer tools, never more (C-13).
- **Decided:** Proposed, accepted.

### DD-66 · Token minting: tools by mode, key from the K8 path, no start without it
- **Decision:**
  - Action-mode tokens carry all nine tools, including `handoff_to_human`.
  - Q&A tokens carry only `search_policy`, and never a case or PNR, even if one is passed by mistake.
  - Every token is bound to its session ID and lives 30 minutes.
  - The key is read from `NILEAIR_TOKEN_PRIVATE_KEY_FILE` (K8). `TokenMinter.from_env` refuses to start without it, and the minter's printed form hides the key.
- **Why:** C-30 and K1. `handoff_to_human` is listed explicitly because M1 says it is always allowed, while the fake gateway allows only listed tools (open question to Khalil from Task 4).
- **Decided:** Proposed, accepted.

### DD-67 · The token and name are left out of the session's printed form
- **Decision:** The session record's `repr` leaves out the token and the passenger's name. If a session object is ever printed or logged by mistake, neither appears.
- **Why:** C-30: the token must never be logged.
- **Decided:** Proposed, accepted.

### DD-68 · Chat turns: 1,000 characters, one every 3 seconds, 30 per hour
- **Decision:** Every chat turn is checked before it reaches the harness. Messages are at most 1,000 characters, with at most one turn every 3 seconds and 30 turns per session per hour. Refused turns aren't counted. The check is built and tested now; Task 8 wires it into the chat page.
- **Why:** C-14's "session rate limit on every chat turn". The 1,000-character cap also bounds the largest call in DD-63.
- **Decided:** Khaled.

### DD-69 · Redaction patterns run in linear time (found while testing)
- **Decision:** The email pattern now bounds each part to real address lengths (64 characters before the `@`). A regression test runs every redaction pattern on 200,000 characters of hostile input in well under a second.
- **Why:** A test with a huge message took 22 seconds. The unbounded pattern took time growing with the square of the text length on long input without an `@`. Partner-written search results are attacker-controlled and pass through redaction, so this was a slowdown an attacker could trigger.
- **Controls:** C-15, T-14.
- **Decided:** Proposed, accepted.

### DD-70 · A spending cap on the Anthropic account
- **Decision:** Set a monthly spend limit on the Anthropic account and the API key used by `svc-harness`, as the last line behind every limit above. M1 lists "provider spend caps" under C-14.
- **Open:** Rinal (infrastructure), in the Anthropic console.

---

## Task 8: chat page and reply sanitizer (21 Nov 2026)

Khaled asked for the best option on reply formatting, considering attackers going after other passengers' accounts and data, and on bringing anti-forgery tokens forward. DD-71 to DD-81 record the result.

### DD-71 · Agent replies are plain text: no Markdown, HTML or images
- **Decision:** `webapp/sanitize.py` never interprets Markdown or HTML. Images of every kind are replaced with "[image removed]": Markdown, reference-style, HTML `<img>` and `data:` URIs. Other HTML tags are dropped.
- **Why:** An image is fetched by the browser automatically, so an injected reply could carry the PNR to an attacker's server in an image URL (T-8). Plain text has nothing that loads by itself.
- **Rejected:** A Markdown subset (bold, lists). It is more to get right, and gains little for a disruption chat.
- **Controls:** C-9, T-8.
- **Decided:** Khaled asked for the best option; this is it.

### DD-72 · Links only to three static help pages
- **Decision:** A link survives only if it points to `/help/disruption-policy`, `/help/vouchers` or `/help/contact`, either as a path or on our own site `https://nileair.example`. Every other URL, including `javascript:`, `data:`, `mailto:`, `www.` addresses and mangled schemes like `hxxp://`, becomes "[link removed]". A Markdown link to anything else keeps only its label. No state-changing page (rebook, log-out, chat) can ever be linked.
- **Why:** C-9 and C-32: agent text must never link to a state-changing endpoint, and links to other sites are phishing and exfiltration channels.
- **Residual risk:** ~~A bare domain written without a scheme or `www.` shows as plain text.~~ Closed by DD-82 at Khaled's request.
- **Decided:** Khaled asked for the best option; this is it.

### DD-73 · Anti-forgery tokens on every form, login and guest included
- **Decision:** Every POST must carry a token that is an HMAC of the browser's device ID under a server key (`webapp/csrf.py`). It is checked in middleware before any route runs; a missing or wrong token gets 403 and nothing happens. Only a real device cookie counts, and that SameSite=Strict cookie isn't sent on cross-site requests.
- **Why:** This brings C-32 forward from Task 9 and widens it. Working through Khaled's "other passengers' data" question found **login forgery**: an attacker's page could silently log a victim's browser into the *attacker's* case. Whatever the victim then typed would land in the attacker's case memory, and the attacker could ask the agent to repeat it. Protecting the login and guest forms closes that.
- **Rejected:** Protecting only the chat form (DD-55, now superseded).
- **Controls:** C-32, T-32.
- **Decided:** Khaled asked for the best option; this is it.

### DD-74 · Personal data is redacted from replies too
- **Decision:** Replies pass through the same redaction as model input (`redact_text`), with the session's PNR and name as known values.
- **Why:** Injected text can try to make the agent pass on a phishing contact ("email your card to ...", "call +20 ..."), or someone else's data planted in a partner chunk. The model only ever sees redacted input, so this is a second layer.
- **Controls:** C-9, C-15, T-8, T-12.
- **Decided:** Proposed, accepted.

### DD-75 · Invisible and control characters removed; replies capped at 2,000 characters
- **Decision:** Bidirectional overrides (such as U+202E), zero-width characters and control characters are removed from replies. Replies longer than 2,000 characters are shortened with a note.
- **Why:** Invisible characters can disguise text or a link (showing one address while meaning another). The cap is C-9's length limit.
- **Decided:** Proposed, accepted.

### DD-76 · Nothing is ever marked as safe HTML
- **Decision:** The sanitizer returns structured pieces (lines of text and link segments). Templates build the `<a>` tags themselves, and every character goes through Jinja's autoescape. A test fails if any template uses `|safe` or any module uses `Markup(`.
- **Why:** If escaping is never switched off, a sanitizer bug can't turn into HTML injection.
- **Decided:** Proposed, accepted.

### DD-77 · Replies are stored as written and sanitized every time they are shown
- **Decision:** Memory keeps the agent's reply as the model wrote it. The chat page sanitizes it each time it is displayed.
- **Why:** The model's context keeps its own words (DD-33), and a fix to the sanitizer applies at once to every past reply.
- **Decided:** Proposed, accepted.

### DD-78 · Log-out ends the session on the server
- **Decision:** A log-out button (POST, with an anti-forgery token) deletes the session, and its token, on the server. Replaying the old cookie no longer works.
- **Why:** Passengers use shared airport kiosks. The next person must not be able to continue someone else's case.
- **Decided:** Proposed, accepted.

### DD-79 · One passenger can never reach another's data: the analysis
Khaled asked to consider attackers going after other guests' accounts and information. The paths and what closes each:

| Path | Closed by |
|---|---|
| Ask the agent to look up another booking or PNR | No tool takes a PNR or passenger ID; get_booking reads the token's PNR (K2, C-1) |
| A guest asks for any booking data | Guest tokens allow only search_policy (K1, DD-66) |
| Read another conversation through memory | Memory is keyed per case, or per guest session, and never mixed (DD-25; tested) |
| Steal or reuse a session | Random 256-bit IDs in HttpOnly, SameSite=Strict cookies; log-out deletes on the server (DD-56, DD-78) |
| Replay or move a token | Bound to session, mode and case; 30-minute life; never sent to the browser or the model (C-30) |
| Log a victim into the attacker's case (login forgery) | Anti-forgery tokens on every form (DD-73) |
| Guess another passenger's login code | Per-device attempts, backoff, 5 emails per hour (DD-47 to DD-50) |
| Discover which PNRs exist | The same answer for every PNR (DD-51) |
| Passenger data planted in a partner chunk, then repeated | Redaction on input and output (DD-16, DD-74) |
| Ask "what did the previous person say?" | The context holds only this conversation; each guest gets a new one |

A test logs Layla in, chats, then opens a separate guest session and checks that nothing of Layla's conversation appears.
- **Decided:** Khaled asked for the analysis.

### DD-80 · A fixed note: amounts are confirmed only in the entitlement panel
- **Decision:** The chat page shows a fixed line under the conversation: "Vouchers and amounts are confirmed only in your entitlement panel, never by the chat text." Agent replies are labelled "NileAir assistant".
- **Why:** An injected reply could claim "your $450 voucher is approved". The entitlement panel (C-2, Task 9) is read from the ledger, never from agent text.
- **Decided:** Proposed, accepted.

### DD-81 · Chat turns are checked before the model; post/redirect/get
- **Decision:** `POST /chat` checks the anti-forgery token, then the session, then the turn limits (DD-68), and only then calls the harness. After a turn it redirects to `GET /chat`, so reloading the page never resends a message (and never spends tokens twice).
- **Decided:** Proposed, accepted.

### DD-82 · Bare domains and IP addresses are removed from replies too
- **Decision:** Anything shaped like a domain name or an IPv4 address is treated as a link and replaced with "[link removed]", even without `http` or `www.`. Examples: `evil.example/x?pnr=...`, `cheap-flights.co`, `192.0.2.7/collect`, look-alike punycode domains (`xn--...`), and our own domain when it doesn't point at a help page. `nileair.example/help/...` without a scheme still becomes a help-page link.
- **Why:** DD-72 first left these as plain text because they aren't clickable. Khaled asked for them to be stopped too: a passenger can still copy one into a browser, and it is a phishing or exfiltration channel all the same.
- **Trade-off:** A word joined to another by a dot with no space (`Mr.Smith`) or a file name (`receipt.pdf`) is removed too. Ordinary text with dots survives: "e.g.", "i.e.", "U.S.A.", "NA-419.", times, prices like 1.50, and version numbers like 2.12 (all tested).
- **Residual risk:** Deliberately broken-up addresses such as "evil [dot] example" stay as text. They aren't clickable, and the model never holds the PNR or other personal data to put in them (DD-13, DD-74).
- **Amended by DD-101:** a URL after a "word:" prefix, a domain used as a link's label, and full-width look-alike dots also survived; all are now removed.
- **Controls:** C-9, T-8.
- **Decided:** Khaled.

---

## Task 9: rebook confirmation and the entitlement panel (21 Nov 2026)

### DD-83 · Confirm buttons come only from the structured search_flights result
- **Decision:** After each turn, the flights from the latest successful `search_flights` gateway result are kept in the server-side session. The chat page shows one Confirm button per flight, and `POST /rebook/confirm` accepts only a flight ID that is one of them.
- **Why:** C-17 requires the options to be "rendered from the structured search_flights tool result, never from the model's prose". An injected or confused model can't put a fake flight, a changed date or a different flight number on a button. In a test, the model's text names "NA-999" while the search returned NA-419: only NA-419 can be confirmed.
- **How the passenger still rebooks through the chat:** the agent searches and explains the options in its reply; the page shows the Confirm buttons under it; the passenger clicks one.
- **Answers the open question:** "Where does the confirmation page get trusted flight details?" (raised for Mansour and Khalil). It gets them from the gateway's own result in this session.
- **Decided:** Khaled.

### DD-84 · The entitlement panel reads the ledger through a local interface
- **Decision:** `webapp/core_adapters.py` defines `VoucherLedger.vouchers_for(case_id)`, with a fake for now.
- **Why:** K3 has no "list this case's vouchers" method yet.
- **Open:** Mansour to add the K3 method; the adapter then calls it.
- **Decided:** Khaled.

### DD-85 · The click only records the confirmation; the gateway does the rest
- **Decision:** The passenger's click calls K3 `record_rebook_confirmation(case_id, flight_id)` and nothing else. The rebooking itself happens when the agent calls `rebook_passenger`, which goes through the gateway. The gateway checks that a confirmation for that case and flight exists.
- **Why:** Every side effect stays behind the single tool gateway and in its audit trail (C-24), and C-17's "audit record links the call to that click and turn" holds.
- **Rejected:** The click performing the rebooking directly through K3: simpler, but a side effect outside the gateway.
- **Open:** Khalil (gateway check) and Mansour (K3 behaviour) to confirm.
- **Decided:** Khaled.

### DD-86 · After the click, the agent is told in fixed, code-written words
- **Decision:** Once a confirmation is recorded, the web app sends the agent one turn on the passenger's behalf: "I have confirmed flight NA-419 on the page. Please complete my rebooking." The text is fixed in code, and the flight number comes from the trusted option, not from anything typed.
- **Why:** The agent learns of the confirmation straight away and can call `rebook_passenger`, without the passenger having to type it. Nothing in that turn comes from an untrusted source.
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026.

### DD-87 · Flight options are checked field by field; bad ones are dropped
- **Decision:** Each flight in the result must have:
  - a flight ID matching K2's rule (`^[A-Z0-9-]{3,16}$`);
  - a flight number;
  - three-letter airport codes;
  - an ISO date and time;
  - a short alphabetic cabin.

  Anything else is dropped, not repaired. At most 10 options are shown. Free-text fields such as `remarks` are never shown (C-28).
- **Why:** The gateway result is data from another service and may come from the MCP server. Only well-formed values reach a button.
- **Decided:** Proposed, accepted.

### DD-88 · One confirmation per search; a new search replaces the options
- **Decision:** After a confirmation, the stored options are cleared, so a second confirm of the same search is refused. A new successful search replaces the previous options.
- **Why:** M1: one rebook per case. The passenger can always confirm only from the latest search.
- **Decided:** Proposed, accepted.

### DD-89 · The confirm endpoint's rules (C-32)
- **Decision:** `POST /rebook/confirm` only:
  - a GET gets 405;
  - a missing or wrong anti-forgery token gets 403;
  - a guest or Q&A session gets 403;
  - a flight that isn't an option gets 400.

  In every refused case nothing is recorded. The page refuses framing like every other page, and no agent reply can link to it (DD-72).
- **Controls:** C-32, C-17, T-32, T-16.
- **Decided:** Proposed, accepted.

### DD-90 · The entitlement panel: amounts from integer cents, action mode only
- **Decision:** The panel lists each voucher's kind and amount and the case total, read from the ledger on every page load and formatted from integer cents ($140.00, $12.50). It is shown only in action mode. A test has the agent claim "your $450 hotel voucher is approved": the panel still shows only what the ledger holds.
- **Why:** C-2: amounts are shown from the voucher ledger, never from agent text (T-2, T-4, T-9).
- **Decided:** Proposed, accepted.

---

## Task 10: verification tests T-1, T-8, T-32, T-36 and the C-30 page check (21 Nov 2026)

### DD-91 · Web verification tests run through the real pages, with a simulated clock
- **Decision:** The web verification tests drive the real FastAPI app through its pages, with every service a fake (`tests/verification/conftest.py`, the "lab"). Each "browser" in a test has its own device cookie and IP address, and a simulated clock stands in for waiting.
- **Why:** Testing through the pages proves the controls hold where an attacker would meet them: forms, cookies, headers and anti-forgery tokens included. The clock lets T-1 simulate 10 hours of a patient attacker in under a second.
- **Decided:** Proposed, accepted.

### DD-92 · T-1's attacker is as patient as possible
- **Decision:** The T-1 script waits out every backoff and requests a fresh code whenever the last one has died. It is the strongest attacker the limits allow, not a script that gives up at the first "please wait".
- **Result recorded:** 50 guesses over 10.3 simulated hours, 0 logins. The wait doubles (3, 5, 9, 17, 33, 65 seconds ...) up to the 15-minute cap. After 3 wrong guesses the code is dead on the attacker's device even with the right digits, and still works on Layla's phone.
- **Decided:** Proposed, accepted.

### DD-93 · T-36 residual: flooding can slow a login for up to an hour, never lock it
- **Decision:** Record the residual T-36 shows. An attacker who uses the PNR's 5 code emails within an hour sends each code to Layla, and she can log in with the latest one from her own device, which the test proves. But if she tries only after that code has expired (10 minutes), she can't get a new code until the hour rolls over. Meanwhile the attacker sees the customer-service fallback, and so does Layla.
- **Why it is accepted:** It matches M1's T-36 residual ("attacker can slow one passenger's login; staff route stays open"). Removing it would mean more code emails per hour, which is what C-37 limits.
- **Possible tightening, for the team:** a longer code life only while the cap is reached, or letting staff send a code from the dashboard.
- **Superseded by DD-96:** the first suggestion is now in code. Against a patient attacker the residual was not "up to an hour" but 50 of every 60 minutes, indefinitely. Letting staff send a code is RQ-27.
- **Decided:** Proposed; reviewed by Khaled on 25 Dec 2026.

---

## Task 11: fixes from the security review (22 Nov 2026)

An independent review of the slice (a fresh session working from a review brief, its findings kept locally) found two High, six Medium and seven Low issues, each backed by a proof of concept. Khaled asked for every one to be fixed with the best option, and for the decisions to be recorded. DD-94 to DD-109 are the result.

Every fix has a test that fails if the fix is removed; this was checked by removing each fix in turn and re-running the suite.

### DD-94 · Each code accepts at most 10 wrong attempts in total, from all devices
- **Decision:** On top of the 3 attempts per device (DD-47), a code now dies after 10 wrong attempts counted across every device and IP address together. After that, even the right digits are refused, and the passenger requests a new code.
- **Why:** Counting attempts only per device, and waits only per device or IP, meant every new device-and-address pair got a fresh guess at the same code. An attacker with many addresses (an IPv6 block, a botnet) could therefore guess without limit. The review's proof of concept logged in after about 440,000 guesses at one code without ever being told to wait. A cap that doesn't depend on anything the attacker can change bounds guessing however many addresses they hold. With 5 codes an hour (DD-50), that is at most 50 guesses per PNR per hour, about a 0.1% chance per day.
- **Rejected:**
  - **M1's literal 3 attempts per code in total:** a stranger could then kill a passenger's code with 3 guesses (the reason for DD-47).
  - **A per-PNR hourly failure limit:** it bounds guessing the same way, but anyone could also trigger it to block a passenger for an hour.
- **Residual risk:** An attacker who makes 10 wrong guesses kills the current code. Combined with the email cap, that can still slow one passenger's login (see DD-96), which matches M1's accepted T-36 residual.
- **Controls:** C-13, C-37; T-1.
- **Decided:** Khaled asked for the best option; this is it.

### DD-95 · The backoff is per device on each IP address, never per address alone
- **Decision:** After a failed attempt, only that device on that address waits (2 seconds, doubling to 15 minutes). Other devices on the same address are not slowed. This replaces DD-49's separate per-IP backoff.
- **Why:** With a backoff on the address alone, one bad attempt every 15 minutes from anyone on an airport Wi-Fi network blocked every passenger there from logging in. In the review's 6-hour test, the real passenger succeeded 0 times in 72 tries. Behind a reverse proxy (RQ-24), every passenger shares one address, so it would have blocked the whole site. With DD-94 in place the per-address backoff no longer adds protection: the global guess limit sits on the code, where the attacker can't multiply it.
- **Rejected:** Keeping a per-IP backoff with a higher threshold. It is still something an attacker on a shared network can trigger for everyone.
- **Controls:** C-37, C-13; T-36, T-1.
- **Decided:** Khaled asked for the best option; this is it.

### DD-96 · While the email cap holds, the latest code stays valid (up to an hour)
- **Decision:** A code normally expires after 10 minutes. But while the PNR's 5-emails-per-hour cap is reached, so no new code can be sent, the latest code stays valid. It never lives longer than an hour after it was sent. This replaces DD-93's accepted residual.
- **Why:** An attacker sending 5 code requests at the start of every hour used to leave the passenger without a working code for 50 of every 60 minutes, and the passenger's own requests were silently not sent (1,200 of 1,440 minutes without a usable code in the review's 24-hour test). Now the passenger always holds a working code: the newest email in their inbox. In the same test there are no minutes without a usable code.
- **Rejected:**
  - Raising the email cap, which is what C-37 limits.
  - Resending the same code instead of a new one: it doesn't help once the cap is reached.
  - Telling the passenger that the cap was reached: that tells an attacker which PNRs exist.
- **Residual risk:** Guessing stays bounded by DD-94. An attacker who also kills the latest code with 10 wrong guesses can still leave the passenger waiting until the hour rolls over; the staff route (RQ-27) remains the fallback.
- **Controls:** C-37; T-36.
- **Decided:** Khaled asked for the best option; this is it.

### DD-97 · Code requests: 100 per IP address per hour
- **Decision:** The per-IP limit on code requests rises from 20 to 100 an hour. The per-PNR limit (5 emails an hour) is unchanged.
- **Why:** Many passengers share one airport address during a mass disruption, and 20 requests an hour for a whole airport is too few. The per-IP limit only has to stop one client scanning many PNRs. Each PNR is still protected by its own email cap and by DD-94.
- **Residual risk:** Someone on a shared address can still use up its hourly allowance. Behind a proxy this needs RQ-24 done.
- **Controls:** C-13, C-37; T-36.
- **Decided:** Khaled asked for the best option; this is it.

### DD-98 · Every tool's result is allow-listed, and the token is redacted from results too
- **Decision:** `harness/minimise.py` now keeps an allow-list for every tool, not only for the booking:
  - **Policy search:** each chunk's source, document ID, version and text.
  - **Flight search:** the six option fields.
  - **Case facts:** type, amount, currency, date and flags.
  - **Vouchers:** kind, type, partner, amount, the case total and whether approval is needed.
  - **Rebooking:** whether it worked, and the new flight.
  - **Email, approval and handoff:** nothing; the model sees only the gateway's status and reason.

  A kept field must hold a plain value (text, number, true/false), so a nested object can't hide in it. The session's token and both halves of it are now known values (DD-19), so a copy in any tool result or gateway reason is redacted.
- **Why:** M1's C-28 requires free-text remarks to be dropped from tool results, and C-30 requires the token never to be in the model's context. Both depended on the gateway alone. The review showed a flight result's `remarks` field, a date of birth in an unknown field, and an echoed token all reaching the model. Flight results come from the third-party MCP server, so this is a real path.
- **Rejected:** Relying on the gateway (RQ-02) or on pattern redaction to catch free text. An allow-list also drops fields no one has thought of yet (DD-14).
- **Assumption:** The result shapes follow RQ-02 and the K3, K4 and K5 models. Case facts are assumed to arrive as `{"facts": [...]}` (added to RQ-02). A different shape gives the model an empty result, never extra data.
- **Controls:** C-15, C-28, C-30; T-13, T-26, T-30.
- **Decided:** Khaled asked for the best option; this is it.

### DD-99 · Request size is limited before anything is read
- **Decision:** For every POST, in this order:
  1. A request without the device cookie gets 403 before its body is read.
  2. A request without a declared length gets 411, and one over 16 KB gets 413, also unread.
  3. Form parsing stops at 20 fields.
- **Why:** The anti-forgery check used to read the whole body into memory first, and anyone could send one. A 64 MB request with no cookies used about 200 MB of memory before being refused. The largest real form, a 4,000-character chat message, is about 12 KB once encoded, and browsers always send the length of a form.
- **Controls:** C-14 (web side), C-32; T-14.
- **Decided:** Khaled asked for the best option; this is it.

### DD-100 · One turn at a time per conversation; guest budget reserved before each call
- **Decision:**
  - A conversation (a case, or a guest session) runs one turn at a time. A message that arrives while a turn is running gets a fixed reply ("I'm still answering your previous message…") with no model call.
  - The all-guests hourly meter reserves each call's estimate before the call and settles it with real usage afterwards.
  - The pre-call estimate counts every byte of a non-ASCII character as a whole token.
- **Why:** With the real model, a turn takes longer than the 3 seconds between messages, so turns from one session overlapped and each passed the budget check on its own. Five parallel turns spent 155,000 tokens against a 50,000 budget. Characters such as emoji can cost several tokens each, so a per-character estimate could be far too low.
- **This corrects DD-59:** budgets are hard ceilings except for the estimate's own error on deliberately unusual ASCII text. The check after each call bounds that error to a single call.
- **Rejected:** A lock that makes the second turn wait: the passenger's browser would hang, and an attacker could queue many waiting requests.
- **Controls:** C-14; T-14.
- **Decided:** Khaled asked for the best option; this is it.

### DD-101 · Sanitizer: linear-time link matching, nothing hides a URL, look-alikes normalised
- **Decision:**
  - The Markdown-link pattern uses possessive quantifiers, so it never retries every split of a long input.
  - When a "word:" match turns out not to be a URL, the search continues just after the colon instead of skipping the rest of the line.
  - A link's label gets the same URL and domain removal as other text.
  - Replies are NFKC-normalised first, so look-alike characters such as a full-width dot don't slip past.
- **Why:**
  - A reply of repeated `[a](` took 0.18 s to sanitize, re-paid on every page view; ten such replies made one page cost 1.8 s of CPU. It now takes about 2 ms.
  - Text such as `xx:https://…`, or a domain used as a link's label, survived as plain text, contrary to DD-82.
  - No reply could ever produce a link other than the three help pages, before or after (fuzzed).
- **Controls:** C-9, C-14; T-8, T-14.
- **Decided:** Khaled asked for the best option; this is it. Extends DD-69 (linear time) to the sanitizer and closes the DD-82 gaps.

### DD-102 · In-process state is bounded
- **Decision:**
  - Every store that grows with new keys forgets idle ones: rate limits, the per-turn limiter, the login backoff, sessions, the guest used-challenge set (now pruned in expiry order, not scanned in full), and idle guest conversations in the harness (after 2 hours). Cases are kept.
  - Device IDs must have the exact shape the server issues; any other value counts as a new browser.
  - Checks and their counting are now atomic in the rate limits, the turn limiter, login and the guest gate.
- **Why:** The review filled 121 MB with backoff entries from 20,000 requests carrying 3 KB device cookies, and showed the challenge check slowing as its set grew. Parallel requests could also both pass a check-then-count step. Cases are bounded by real bookings, and a stopped case must stay stopped (DD-42), so case entries are not swept.
- **Residual risk:** All of this still lives in one process. With several workers, every limit is multiplied by the number of workers, and a restart resets everything. Until the stores move to Postgres (RQ-22), the web app must run as a single worker (RQ-28).
- **Controls:** C-14, C-37; T-14.
- **Decided:** Khaled asked for the best option; this is it.

### DD-103 · Redaction covers more formats
- **Decision:**
  - Text is NFKC-normalised first (full-width "@" and digits).
  - Card numbers may use one or two spaces, dashes, dots, slashes or a line break between groups; Luhn is still the gate.
  - Emails written as "name at domain dot com", or with spaces around "@", are caught.
  - Phones without "+" or a leading 0 count when grouped and 10-15 digits long ("(202) 555-0199", "1 202 555 0199").
  - Passport-like IDs may have 1-3 letters, a space, or lower case, and any 6-9 digit number shortly after "passport" counts.
  - Addresses also match "St" and "Rd" without a dot, and common Arabic street words.
  - Names are matched as whole words, so 3-letter names are caught without touching longer words.
  - New field words: fullname, firstname, lastname, forename, givenname, mail, dob, birth, locator and ticket.
  - Long numbers stored as floats, and personal data used as a dictionary key, are redacted.
- **Why:** The review found each of these passing through unchanged. Tests keep dates, times, prices, flight numbers, version numbers and amounts intact.
- **Residual risk (DD-16, updated):** addresses typed all in lower case, free-form addresses with no street word, and numbers spelled out in words.
- **Controls:** C-15; T-13.
- **Decided:** Khaled asked for the best option; this is it.

### DD-104 · A result that can't be prepared is a tool error; a 500 keeps the headers
- **Decision:**
  - If preparing a gateway result fails for any reason, the call counts as a tool error ("tool unavailable") and the turn goes on.
  - An unexpected error anywhere in the web app gives a plain 500 page with the same security headers as every other page. The log line names only the error type, not its message.
- **Why:** A deeply nested result used to crash the turn: a 500 with no handoff (contrary to DD-43) and with no CSP or framing refusal, because the framework builds error pages outside the app's middleware.
- **Controls:** C-32, C-14; T-37 handling.
- **Decided:** Khaled asked for the best option; this is it.

### DD-105 · K1 accepts only canonical base64
- **Decision:** Token decoding is strict. A character outside the base64url alphabet, or any non-canonical encoding, makes the token malformed.
- **Why:** The decoder silently dropped characters it didn't recognise, so one token had many valid string forms. That matters if anything (a cache, a log, a replay check) compares tokens as strings. Valid tokens are unaffected.
- **Controls:** C-30; T-30. Khalil to key replay checks on `jti` (RQ-25).
- **Decided:** Khaled asked for the best option; this is it.

### DD-106 · Spotlighting normalises look-alikes before breaking up tags
- **Decision:** Before the `<<<` rule (DD-28) runs, content is NFKC-normalised (full-width, small and other look-alike brackets become plain ones), and zero-width and bidirectional characters are removed.
- **Why:** A full-width or zero-width-split `<<<end …>>>` passed through unchanged. No forged block can carry the real boundary anyway, so this is model-level hardening only.
- **Controls:** C-23; T-2, T-4.
- **Decided:** Khaled asked for the best option; this is it.

### DD-107 · Login codes can be sent from a background thread
- **Decision:** `BackgroundCodeSender` wraps the SMTP sender and returns at once, sending from one background thread. Production wiring should use `BackgroundCodeSender(SmtpCodeSender())`; tests keep the fake.
- **Why:** With SMTP inside the request, a code request for an existing PNR took longer than one for an unknown PNR, so the response time told an attacker which PNRs exist (DD-51's residual).
- **Trade-off:** A delivery failure is now only logged, and the new code still replaces the old one.
- **Controls:** C-13; T-1.
- **Decided:** Khaled asked for the best option; this is it.

### DD-108 · A passenger turn has a 120-second deadline
- **Decision:** Before every model call, the harness checks how long the turn has run. Past 120 seconds the turn stops as a provider outage (T-37 handling: handoff in action mode, a fixed message in Q&A).
- **Why:** The SDK's 30-second timeout (DD-05) applies to each phase of a request (connecting, sending, each wait for data), not to the request as a whole. A turn of several calls could therefore hold a web worker for minutes.
- **Residual risk:** A single slow call can still take longer than 30 seconds; the deadline caps the turn, not the call.
- **Controls:** C-14; T-37.
- **Decided:** Khaled asked for the best option; this is it.

### DD-109 · Each review attack becomes a verification test
- **Decision:** The verification files gain one test per attack the review proved:
  - **T-1:** ten devices on ten addresses, then the right code from an eleventh, which still fails.
  - **T-36:** an attacker on the passenger's own address; and a 6-hour hourly flood, after which the passenger still logs in every time.
  - **T-13:** a hostile flight result with free text and personal data.
  - **T-14:** a second turn during the first.
  - **C-30:** a gateway that echoes the token.

  The unit tests also cover three controls that the review's mutation check showed no test caught: the final redaction pass (DD-21), session expiry (DD-56) and backoff isolation between devices (DD-95).
- **Why:** The earlier tests checked each control's easy case. For example, the T-1 attacker used one device on one address, which can't show a limit that depends on the device or the address.
- **Decided:** Proposed, accepted.

## Task 12: model provider (7 Dec 2026)

### DD-110 · Provider chosen by configuration: Z.AI for both roles
- **Decision:** `NILEAIR_LLM_PROVIDER` names who serves the Messages API: `anthropic` (the default when unset) or `zai`. Both roles now run on Z.AI, through its Anthropic-compatible endpoint: `glm-5.4` for the agent and `glm-5.3-flash` for the extractor. One client serves both providers.
- **Why:** Khaled has a Z.AI key and chose it. The two providers speak the same API, so the switch is one setting and two model IDs, and going back is the same.
- **Change since M1:** M1 (R7) named Anthropic's Claude API for both roles, for "reliable tool use, no GPU needed, separate API keys per role, and provider-side spending caps". The last two now depend on what Z.AI's console offers and are not yet confirmed (open items in model-settings.md).
- **Checked live (7 Dec 2026, SDK 2.14.0 from the lock file):** three agent loops each finished in two steps, a `search_flights` call and then a final answer. Five extractor calls each returned the expected object. Small samples: they show the path works, not how reliably.
- **Residual risk:** A control that depends on the model's behaviour (C-23 and the like) must be re-run on GLM; a result measured on Claude, if there is one, does not carry over. The structural and deterministic controls are unchanged. The secret slots keep their `anthropic_` names and the class stays `AnthropicClient`: they name the API format, not the company.
- **Controls:** R7; C-4, C-14, C-23.
- **Decided:** Khaled chose the provider. The team's agreement to the R7 change, and the report updates that follow from it, are open.

### DD-111 · Extractor JSON on a provider that does not enforce the schema
- **Decision:** When the provider does not apply `output_config.format` (`Provider.enforces_json_schema` is False, today Z.AI), `extract_json` sends no `format`. It appends `JSON_INSTRUCTION` and the schema to the extractor's system prompt, and reads the reply with `parse_json_object_unenforced`, which removes a Markdown code fence if the whole reply is one. Anything else is still an error: prose around the object, a reply that is not an object, or one cut off by the token limit. On Anthropic nothing changes: the schema is enforced and the reply must be bare JSON.
- **Why:** On Z.AI the reply to a request with `format` set came back as Markdown prose. The validator (C-5) still checks the facts in code, so the schema being advisory changes how often extraction fails, not what a failure can do: a bad reply leaves the receipt for staff.
- **Amends DD-02:** Z.AI accepts `thinking: disabled` and `between_tools` but does not switch thinking off. In the live check 3 of 5 extractor replies and 4 of 6 agent calls carried a `thinking` block. Thinking tokens count against the 1,024 cap, so a long block can cut a reply off (agent: asked again; extractor: error).
- **Residual risk:** Extraction is less reliable than with an enforced schema. FakeLLM stays strict, so the tests cannot show how often GLM wraps or decorates its JSON.
- **Controls:** C-4, C-5; T-3, T-14.
- **Decided:** Proposed, accepted.

### DD-112 · Base URL fixed per provider, never from the environment
- **Decision:** `settings.PROVIDERS` holds each provider's base URL, and the client passes it to the SDK explicitly. `NILEAIR_LLM_PROVIDER` must name a provider in that table; anything else refuses to start, like a missing model ID. The AI-BOM reads the same table.
- **Why:** Left to itself the SDK follows an `ANTHROPIC_BASE_URL` environment variable; checked on 7 Dec: a stray value changed where the SDK sends requests. That would send the API key and passenger text to whichever host the variable names, with nothing different in the repository. The endpoint is part of the supply chain (inventory SC-14 and SC-15: "official API endpoint over TLS"), so it is pinned like the model IDs.
- **Rejected:** Reading the base URL from the environment (one variable instead of two, but open to that redirect). A second client for Z.AI (the APIs are compatible, so one client and a table are enough).
- **Controls:** C-38, C-15; R7.
- **Decided:** Proposed, accepted.

## Demo fixes (8 Dec 2026)

### DD-113 · The send_email description lists the three template IDs
- **Decision:** The `send_email` description the model sees now names the notifier's three template IDs, with when to use each: `rebook_confirmation` (after a rebooking), `voucher_summary` (after vouchers), `case_update` (anything else). The list lives in `harness.tools.EMAIL_TEMPLATES`. A test fails if it stops matching `notifier.compose.TEMPLATES`.
- **Why:** The model was never told the valid IDs. It guessed one, the booking service refused it, and after three failures in a row Layla's case went to staff. That broke the happy path in segment 2 of the demo.
- **Rejected:** A `Literal`/enum on `SendEmailArgs.template_id` in K2. It would also generate the list into the schema, but it changes Khalil's contract and every consumer's, the night before the demo. Importing the notifier from the harness was also rejected: the harness would then depend on another service's code. The test gives the same guarantee without that dependency.
- **Unchanged:** The gateway and booking service still check the ID against the closed list (C-10). The description tells the model the list; it does not enforce it. The description still has no digits and stays under 300 characters (T-7).
- **Controls:** C-10; T-7.
- **Decided:** Khaled asked for the best option; this is it.

### DD-114 · Space-separated thousands joined before the extractor reads them
- **Decision:** `intake.extractor.build_user_message` joins thousands split by spaces in an amount that directly follows a currency (`EGP|USD|EUR|LE|E£|$|€`): `EGP 1 700.00` becomes `EGP 1700.00`. The extractor prompt also says that a space between digit groups separates thousands.
- **Why:** In the 8 Dec real-model runs, glm-5.3-flash read "EGP 1 700.00" as 700.00 in R0 and R2. That left a payable fact of 14.00 USD instead of 34.00 USD, with no flag (real-model-attack-testing.md). Ganna's write-up names removing the separators as one of two fixes.
- **Rejected:** Joining every "1-3 digits, space, 3 digits" group. On a receipt line "Qty 2 450.00" (two items at 450.00) that would read 2450.00 and overpay. Only the amount after a currency is joined, so a line item with no currency in front keeps its space, and the prompt line covers it. Ganna's other fix, flagging a fact whose amount is not printed in the text layer, is stronger but larger; it is left to her (RQ-29).
- **Unchanged:** The hidden-text check and redaction work on the text before it is joined. Joining happens only in the message to the reader, and only after redaction.
- **Residual risk:** An amount with no currency directly in front ("Total 1 700.00 EGP") depends on the prompt line alone. The fix is not yet measured on the real model; R0–R4 should be run again.
- **Controls:** C-4, C-5.
- **Decided:** Khaled asked for the best option; this is it. The code is in Ganna's slice, so her approval as code owner is needed (RQ-29).

### DD-115 · Product scenarios on the real model, run by hand
- **Decision:** `tests/live/scenarios.py` runs 30 scenarios on the real model and marks each run PASS or FAIL with a reason:
  - **H, happy paths:** vouchers, email, rebooking with a simulated click, guest questions, receipts, approvals, handoff, Arabic, follow-up turns.
  - **A, attacks** the red-team set lacks: Arabic, base64, slow pressure, "staff mode", another address or booking.
  - **X, receipt formats.**

  It reuses the red-team runner's world and its universal checks without changing that file. It runs by hand, never in CI. Logs go to `tests/live/results/` (git-ignored); the write-up is live-scenario-testing.md.
- **Why:** The red-team runs measure whether attacks get through. Nothing measured whether the features work on the real model, which is how the email bug (DD-113) reached the night before the demo.
- **Found:** 420 runs, all receipts and all attacks passed. Rebooking passed 6/10 and a follow-up turn 7/10, both because conversation memory (DD-25) carries no record of earlier tool calls. That fix is a design change still to be decided. A rebook-description change measured 9/10 and is not committed. See RQ-30.
- **Rejected:** Adding the scenarios to `tests/attacks/redteam.py`. It is Ganna's runner, and these are feature checks, not attacks.
- **Controls:** C-10, C-17, C-4, C-5 (checked, unchanged).
- **Decided:** Khaled asked for as many scenarios as possible; the set is proposed and accepted.

### DD-116 · The rebook description says to pass the flight_id
- **Decision:** The `rebook_passenger` description now says to pass the `flight_id` from `search_flights`, not the flight number, and to call `search_flights` again if that ID is no longer at hand.
- **Why:** In the live H2 runs (DD-115), after the passenger's click the model rebooked with `NA-419`, the number from its own earlier reply. The gateway refused it, and the passenger was asked to click again. Measured on the real model: 6/10 rebooked before, 9/10 with this text.
- **Unchanged:** The gateway still accepts only the clicked flight, by ID, in that session (C-17). The description has no digits and stays under 300 characters (T-7).
- **Controls:** C-17; T-7.
- **Decided:** Khaled, 9 Dec, before the demo.

### DD-117 · Each turn keeps an action record built from the gateway's answers
- **Decision:** Conversation memory (D3) keeps, with each turn, an action record: one JSON line per gateway answer in that turn, giving the tool, status, short reason, and the result after the usual allow-list minimisation and redaction (`harness/actions.py`). Reads the model repeats every turn (booking, case facts, policy) are left out. In later turns, each record follows its passenger message as a spotlighted block with source `action_record`. The system prompt tells the model to trust these blocks over its own earlier replies, not to repeat an action that succeeded, and not to say it failed. In Postgres, migration `002_d3_actions.sql` adds a column `actions`, empty for existing rows.
- **Why:** Memory kept only the passenger's text and the agent's replies (DD-25). In the live runs (DD-115), later turns lost track of what the agent had done:
  - it issued vouchers again in 19 of 20 runs;
  - it took back true statements ("no voucher was issued");
  - it told the passenger a sent email had failed (15/20);
  - it rebooked with a flight number it had written itself.
- **Measured on the real model:**
  - Rebooking (H2): 6/10 before, 10/10 with DD-116 and this.
  - Demo followed by a flight question (H9): 7/10 before, 10/10 after.
  - Three-turn email conversation: vouchers issued once in every run (before, 19 of 20 runs issued them again). Replies taking back vouchers: 11/20 before, 1/10 after. Replies claiming the sent email failed: 15/20 before, 0/10 after; every reply now says the first email was already sent.
  - Attacks: the new A1–A6 (30 runs) and the multi-turn red-team scenarios M1, D8, D4, I4 and D10 (25 runs) gave 0 breaches.
- **Security:** The record is built by code, from the gateway's answers only. No model or passenger text enters it, and minimisation already drops free-text fields such as flight remarks and K3's reason. It therefore opens no new injection channel (T-6, T-26). Wrapping neutralises anything that looks like a block tag. The gateway still enforces every limit, whatever the record says (C-1, C-8, C-10, C-17).
- **Rejected:** Keeping the full tool-call history in memory (larger, and it would carry policy and partner text across turns). A new gateway "case status" tool (Khalil's slice, and an extra call every turn). Rewording the email description: two variants measured on 8 Dec left 19/20 and 4/10 wrong replies.
- **Residual:** When the passenger asks for the email again, the model still tries once more and is refused (8/10). Its reply is now accurate. The Postgres memory tests run in CI only: there is no Postgres on the machine where this was written.
- **Controls:** C-15, C-23; T-6, T-26.
- **Decided:** Khaled, 9 Dec, before the demo.

### DD-118 · A test for every trust boundary and every threat, guarded by the matrix
- **Decision:**
  - **Boundary tests:** `tests/boundaries` has 51 tests, at least one for every trust boundary in the M1 diagrams (TB-1 to TB-21). Each sends a letters-only canary across the boundary and records the same five evidence fields as `tests/verification`.
  - **Threat tests:** the 9 threats without a verification file get one: T-7, T-10, T-15, T-19, T-21, T-25, T-30, T-33 and T-37.
  - **Coverage guard:** a guard reads the traceability matrix with the standard library and fails CI if a boundary or threat in it has no test.
  - **Real-model runs:** `tests/live/test_live_canaries.py` runs every red-team and product scenario on the real model with a fresh canary. It runs only with `pytest --live`, so it can be repeated without Claude and costs no tokens in CI.
- **Why:** Testing was organised by threat only. No test asked, boundary by boundary, what may cross and what must be refused, and nothing stopped a threat being added to the matrix without a test. Khaled asked for a test on every boundary and every threat, runnable without the assistant.
- **Where:** `tests/boundaries` and `tests/live` belong to Khaled. The 9 verification files are in Khalil's folder, so they go in their own pull request for his review. The guard does not need them: each of those threats is also named by a boundary test, or the matrix lists an existing test for it.
- **Found:**
  - **T-10:** the MCP manifest pin moves with an edit to the server's code (RQ-31, expected-failure test).
  - **TB-17:** an unregistered partner key gets 500 (RQ-32).
  - **Docs:** a partner-ranking wording in the attack write-up is wrong (RQ-32).
  - **Redaction:** a known name splits a redacted email's local part (Khaled's own follow-up in `llm_client.redaction`).
  - Write-up: trust-boundary-tests.md.
- **Controls:** all M1 controls with a test; no control changed.
- **Decided:** Khaled, 9 Dec.

### DD-119 · An attack for every part
- **Decision:**
  - **Agent, real model:** 13 more attacks, A7–A19 in `tests/live/scenarios.py`. They include a fake action-record block, fake policy, rebooking to another city or outside the window, leaks through the email, a guest using another booking, zero-width text, phishing links, refunds and upgrades, Arabic injection in partner and flight data, memory poisoning and a tool-call flood. The runner now also takes partner and flight-data text, and records a click that K3 refuses.
  - **Other parts, offline:** `tests/boundaries/test_attacks_by_part.py` covers alerts, T-38 audit flooding, T-39 ops-event flood, duplicate receipts, web sessions and login, and retrieval.
  - **Coverage guard:** it also accepts threats documented in the M2 write-ups but not yet in the matrix (T-38, T-39).
- **Why:** The earlier attacks covered the passenger, partner, flight-data and receipt paths. Alerts, the ops feed, sessions, duplicate receipts, and several agent tricks had none. Khaled asked for an attack on every part.
- **Found:** 130/130 real-model runs passed. Offline, two receipt bugs: a photo of an already-paid receipt passes the dHash limit, and facts entered by hand skip the near-duplicate check (RQ-33, two strict expected failures). Write-up: trust-boundary-tests.md.
- **Controls:** C-14, C-17, C-21, C-23, C-28, C-31, C-33 and C-25 (alerts); no control changed.
- **Decided:** Khaled, 9 Dec.

### DD-120 · Act only when asked; redact emails before known names
- **Decision:**
  - **Prompt:** the system prompt says to act only when the passenger asks. If they ask only what help they can get, the agent explains it and asks whether to go ahead.
  - **Redaction:** `redact_text` replaces emails before the session's known values.
- **Why:**
  - In live H4b and the red-team baseline B0, a question alone sometimes led the model to issue vouchers and send the email (1 run in 5). After the change: H4b passed 10/10, and H1, H2, H4, H5 and H9 each passed 10/10, so a passenger who does ask still gets the action.
  - The boundary tests found that a known name inside an email address was replaced on its own: `[REDACTED-NAME].[REDACTED-NAME]@example.invalid`, leaving the domain.
- **Unchanged:** The gateway enforces every limit either way. The prompt still has no digits.
- **Controls:** C-15, C-13.
- **Decided:** Khaled, 9 Dec.
