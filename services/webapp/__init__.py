"""Passenger web app (DFD process 1, service svc-webapp). Owner: Mohamed Khaled.

Modules so far:
- ``app``: the FastAPI app factory, routes and security headers.
- ``login``: PNR plus one-time code login (C-13) and its abuse limits (C-37).
- ``code_sender``: login-code delivery (fake for tests, SMTP to Mailpit).
- ``bookings``: the booking-email lookup, adapting K3.
- ``sessions``: server-side sessions (mode, case, token) and device IDs.
- ``eligibility``: which mode a logged-in passenger gets, from K3 (fails closed).
- ``tokens``: minting the K1 capability token.
- ``guest``: the guest proof-of-work challenge and per-IP limits.
- ``ratelimit``: rolling limits and the per-turn chat limit.
- ``sanitize``: the chat reply sanitizer (C-9).
- ``csrf``: anti-forgery tokens for every form (C-32).
- ``rebooking``: the flight options a passenger can confirm (C-17).
- ``core_adapters``: K3 adapters for rebook confirmation and the voucher ledger.

The decisions behind each module are in docs/milestone-2/design-decisions.md.
"""
