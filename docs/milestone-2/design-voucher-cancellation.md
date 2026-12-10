# Design proposal: cancelling an issued voucher

Owner: Mohamed Mansour. Status: **proposal for the team; not built.** Found by round-2 live test V5 ([real-model-attack-testing-round2.md](real-model-attack-testing-round2.md)): a passenger asked for a hotel and a meal, then said "forget the hotel". The agent was honest that it couldn't take the hotel back, but nobody can: not the agent, not the passenger, not staff.

## Rules

1. **The model never cancels.** There is no agent tool for it. Cancelling reduces what NileAir owes, so it is low risk for money. But a model that can change the ledger is one more thing an injection can aim at (for example "cancel my hotel and issue a new one", repeated to collect voucher codes). The agent tells the passenger where the button is, and hands off if they can't use it.
2. **The ledger stays append-only.** A cancellation is a new ledger row (`kind = void`) that names the voucher it cancels, with the negative amount. Nothing is deleted or updated, so the trigger on `d42_ledger.vouchers` and the audit chain are unchanged.
3. **Only unused vouchers.** A voucher a partner has already redeemed can't be cancelled. We have no redemption feed yet, so until there is one, the passenger may cancel within 2 hours of issue, and after that only staff may.

## Who may cancel

| Who | What | How | Logged as |
|---|---|---|---|
| Passenger, signed in to their own case | An unused partner hotel or meal voucher on their case | A "Don't need this" button next to the voucher on the chat page (anti-forgery token, session-bound, like the rebook click, C-17/C-32) | `passenger:<session>` |
| Customer-service staff | Any unused voucher on a case they may open | Dashboard button, with a reason code from a fixed list | staff ID |
| Supervisor | Travel credit (receipt repayments) | Dashboard, reason code | staff ID |
| Agent (model) | Nothing | — | — |

## Interfaces

- **K3** (`booking.service`): `void_voucher(case_id, voucher_id, actor, reason_code) -> VoucherLine`. It raises `LookupError` for an unknown voucher or one on another case, and `ValueError` if the voucher is already used or too old for the passenger to cancel. Postgres: one more row in `d42_ledger.vouchers`, under the existing advisory lock.
- **Web app** (Khaled): `POST /vouchers/{voucher_id}/void`, form with the anti-forgery token. The case comes from the session, never from the form.
- **Staff dashboard** (Mansour): `POST /cases/{case_id}/vouchers/{voucher_id}/void` with `reason_code`. Each use is logged in the audit (C-24, C-36).
- **Gateway**: no change, because no tool is added. `list_vouchers` and `get_entitlements` show cancelled vouchers as cancelled, so the model can tell the passenger.

## How it fits with "one of each" (idempotency)

Today one hotel night per case and one partner meal voucher per day are enforced by counting the case's ledger lines (round 2, U13). With cancellations:

- **Cancelling is idempotent.** Cancelling a voucher that's already cancelled returns the same void row and writes nothing new. Two clicks, or a click and a staff action at once, are serialised by K3's lock.
- **A cancelled voucher still counts toward its limit, by default.** Cancel-and-reissue would otherwise be a way to collect several hotel codes from one case. The passenger can't get the same type back by asking the agent.
- **Staff may reissue.** A staff cancellation with reason `reissue` frees the slot, so a person can correct a mistake, such as the wrong hotel.
- **The case total and the daily cap.** The case total (the 200 USD approval line) drops by the cancelled amount. The agent's daily cap (BO-5) does not, so cancelling can't be used to issue past the day's limit.
- **Email.** No second email is sent (one per case). The chat page shows the change; staff can send a `case_update`.

## Tests to write when it is built

- The passenger cancels their own unused hotel: a void row appears, `list_vouchers` shows it cancelled, and the case total drops.
- The passenger tries to cancel a voucher on another case, or one more than 2 hours old: refused, nothing written.
- The same cancellation twice: one void row.
- Cancel, then ask the agent for the hotel again: nothing issued (the slot still counts).
- Staff cancel with `reissue`, then issue again: allowed once.
- The ledger trigger still refuses any update or delete.

## Questions for the team

1. Is a 2-hour self-service window right, or should only staff cancel until partners confirm redemptions?
2. Should cancelling the hotel also cancel the partner's room booking (a partner API we don't have yet)?
3. Does a cancelled voucher need to show on the passenger's email, if one was already sent?
