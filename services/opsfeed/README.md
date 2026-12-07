# Flight-ops feed simulator

Owner: Mohamed Mansour. Control: C-21 (T-21).

Stands in for NileAir's operations system. It sends signed (Ed25519), time-limited (15 minutes at most), single-use status events to svc-booking, which checks them in `booking.ops.OpsInbox`.

```bash
python -m opsfeed.main keygen               # opsfeed_signing.key / .pub into the secrets directory
python -m opsfeed.main --scenario layla     # NA-417 cancelled
python -m opsfeed.main --scenario storm     # 8 cancellations: 5 applied, 3 held for staff on /ops
```

Residual (M1): a compromised ops system holding the signing key can still cancel up to 5 flights an hour.
