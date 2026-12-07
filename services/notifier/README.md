# Templated notifier (4.4)

Owner: Mohamed Mansour. Control: C-10 (T-12).

- `compose.py`: three fixed templates (`rebook_confirmation`, `voucher_summary`, `case_update`), plain text plus HTML with Jinja2 autoescape, no links, a fixed anti-phishing footer. Everything except `note` comes from NileAir's records.
- `note_filter.py`: the note (max 300 characters) loses URLs of every form, domains (including full-width and "dot com"), email addresses, phone numbers in any script, HTML and Markdown. Dates and times survive.
- `sender.py`: Mailpit only (the host must be `mailpit` or localhost), synthetic recipients only (`.invalid`, `.example`, `.test`, `example.com/org/net`), one email per case.
- `main.py`: `uvicorn notifier.main:app`; `POST /v1/send` needs the caller key secret `notify_caller_key` (requested from Rinal, R-M2).

Residual (M1): a note can still mislead in words, but carries no link or number (4 × 2 = 8, Medium).
