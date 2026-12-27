# Passenger web app (process 1)

Owner: Mohamed Khaled. This is the site the passenger uses. It handles login, guest sessions, chat, rebooking clicks and receipt uploads. It is a FastAPI app with server-rendered pages, and it runs the agent harness in process.

| File | What it does |
|---|---|
| `app.py`, `main.py` | Routes and security headers; the production entry point (`uvicorn webapp.main:app`) |
| `login.py`, `code_sender.py`, `guest.py` | Login with a booking reference and emailed code; guest sessions behind a proof-of-work puzzle |
| `sessions.py`, `tokens.py`, `eligibility.py` | Server-side sessions; signing the capability token; choosing question-only or action mode |
| `sanitize.py`, `csrf.py`, `ratelimit.py` | Reply sanitizer, anti-forgery tokens, rate limits (`state_pg.py` keeps the limits in Postgres) |
| `rebooking.py`, `receipts.py` | Flight options the passenger can confirm; receipt uploads, passed on to intake |

**Security controls**

- Login codes are single use and expire after 10 minutes, or up to an hour once the hourly email limit is reached. Each allows 3 attempts per device and 10 wrong attempts in total (C-13, C-37).
- The token stays on the server (C-30). It allows `send_email` only after the passenger ticks a box.
- Replies become plain text: images and outside links are removed (C-9). Pages allow no inline script.
- Every POST needs an anti-forgery token (C-32). Only a click on a flight that the gateway returned can confirm a rebooking (C-17).

**Test:** `pytest tests/webapp`. It needs no API key; the Postgres tests are skipped without a database.
