# Seed data (K7)

Owner: Omar Ganna (Data & Retrieval). **All data here is synthetic**: NileAir, its passengers, flights, partners and staff are invented, and every email address uses the reserved `.invalid` domain.

## What is in it

`fixtures_v0.json` parses as `contracts.seed.SeedFixtures`:

| Item | Content |
|---|---|
| Layla's case | `LAY417`, "Layla Haddad", on NA-417 Cairo→London, 6 Nov 2026, **cancelled**; checked in; ticketed before the cancellation; case `CASE-NA417-01` |
| Alternative flight | NA-419, the next morning, same route and cabin |
| Not eligible | `OMR123` (Omar Saleh), on a flight that was not disrupted |
| One rule each | Three NA-417 passengers who each fail one eligibility rule (C-13): ticketed **after** the cancellation was announced; **not checked in**; **already refunded** |
| Other eligible passengers | Three more NA-417 passengers, with cases `CASE-NA417-02` to `-04` |
| Partners | Two hotels and one airport meal outlet in Cairo |
| Staff | One staff member and one supervisor |

Each booking holds one passenger and one email. A login is one booking, and a booking has at most one case.

Values are chosen to survive the rest of the system:
- Flight IDs look like `NA417-20261106`. A form like `NA4191128` is redacted as an ID number before the model sees it.
- Booking references are 6 letters or digits, and the random ones avoid `I` and `O`.

## Regenerate

```bash
python -m seed.generate              # rewrites seed/fixtures_v0.json
python -m seed.generate --large 500  # also writes data/generated/fixtures_large.json (gitignored)
```

The generator uses Faker with a fixed seed, so the output never changes unless the code does. `tests/seed/test_fixtures.py` checks that the committed file equals the generator's output.

## Partner keys are not here

The seed is public and deterministic, so a key made from it would be public too. Partner keys are issued at run time with `python -m intake.partners issue-key <partner_id>`. Only a hash of each key is stored (see the design, §8).

## Synthetic documents

`seed/documents.py` builds the test receipts and partner rate sheets, including the canaries used by the verification tests T-3, T-4, T-5, T-22, T-27 and T-28.
