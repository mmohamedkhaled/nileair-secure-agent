"""Passenger web app (DFD process 1, service svc-webapp). Owner: Mohamed Khaled.

Modules so far:
- ``app``: the FastAPI app factory, routes and security headers.
- ``login``: PNR plus one-time code login (C-13) and its abuse limits (C-37).
- ``code_sender``: login-code delivery (fake for tests, SMTP to Mailpit).
- ``bookings``: the booking-email lookup, adapting K3.
- ``sessions``: server-side sessions and device IDs.

The decisions behind each module are in docs/milestone-2/design-decisions.md.
"""
