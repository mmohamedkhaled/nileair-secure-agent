"""Runtime alerts to supervisors (C-25) and audit-chain head export (C-33). Owner: Rinal.

- ``signals``: turns K6 audit events, intake's hidden-text events and the day's spend into
  typed signals. Nothing model- or passenger-written is carried forward.
- ``engine``: sliding-window thresholds; each alert fires once per window.
- ``sinks``: a JSON log line and an email to the supervisors' inbox (Mailpit only).
- ``audit_head``: verifies the hash chain and checks it still contains the last exported
  head, so truncating or rewriting the log is detected.
- ``runner``: ``python -m alerts.runner`` (svc-alerts in Compose).
"""
