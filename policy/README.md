# NileAir policy corpus

Owner: Mohamed Mansour (text). Changes need two reviewers (C-19, `.github/CODEOWNERS`).

This is the policy text the agent retrieves through `search_policy` (K4). CI chunks it by
heading and writes it to the policy index (D4); nothing else writes D4. **All of it is
fictional**: NileAir, its partners and its rules are invented for the capstone.

The text explains the rules; it never decides an amount. Amounts come from the entitlement
engine (`services/booking/rules.py`, C-2). The two must say the same thing:
`tests/booking/test_policy_matches_rules.py` fails if a dollar amount, hour limit or count
here differs from the rules. Change both in the same pull request.

Each file starts with front matter that the ingest reads (RG-11):

```
---
doc_id: compensation
version: 2026-12-07
---
```

| File | doc_id | What it covers |
|---|---|---|
| `compensation.md` | `compensation` | Hotel, meals, receipts, travel credit, the $200 case limit |
| `rebooking.md` | `rebooking` | Who can be rebooked, onto what, and the confirmation click |
| `eligibility.md` | `eligibility` | When the assistant can act on a booking and when it can only answer questions |
| `receipts.md` | `receipts` | What receipts are repaid, how they are checked, what goes to a person |
| `contact-and-safety.md` | `contact-and-safety` | How NileAir contacts passengers, and how to spot a fake message |
