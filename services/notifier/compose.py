"""Templated notifier (4.4, C-10). Owner: Mansour.

An email is built only from fixed templates and from NileAir's own records. The caller (the
booking service) fills ``EmailRequest`` from the booking and the ledger; the only
model-written field is ``note``, and it goes through ``filter_note`` here, whatever the
caller did before. Templates are chosen by ID from a closed list. They contain no links,
and the footer tells the passenger that NileAir emails never do (C-10).

Two parts per email: plain text, and HTML rendered by Jinja2 with autoescape on, where no
value is ever marked safe.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import BaseModel, ConfigDict, Field

from contracts.core_services import VoucherKind, VoucherLine
from notifier.note_filter import filter_note

SENDER = "NileAir Customer Care <no-reply@nileair.example>"


@dataclass(frozen=True)
class Template:
    subject: str
    intro: str


# The closed list of template IDs the agent may name in send_email (K2 SendEmailArgs).
TEMPLATES: dict[str, Template] = {
    "rebook_confirmation": Template(
        subject="Your NileAir rebooking is confirmed",
        intro="We're sorry your flight was disrupted. Your new booking is confirmed below.",
    ),
    "voucher_summary": Template(
        subject="Your NileAir vouchers and travel credit",
        intro="We're sorry your flight was disrupted. These are the vouchers and travel "
        "credit on your case.",
    ),
    "case_update": Template(
        subject="An update on your NileAir disruption case",
        intro="We're sorry your flight was disrupted. This is a summary of your case.",
    ),
}

LABELS = {
    VoucherKind.PARTNER_HOTEL: "Partner hotel, one night",
    VoucherKind.PARTNER_MEAL: "Partner meal voucher",
    VoucherKind.TRAVEL_CREDIT: "NileAir travel credit",
}

_ADDRESS = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,190}\.[A-Za-z]{2,24}$")


class FlightLine(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    flight_number: str = Field(pattern=r"^[A-Z0-9 \-]{2,10}$")
    origin: str = Field(pattern=r"^[A-Z]{3}$")
    destination: str = Field(pattern=r"^[A-Z]{3}$")
    departs_at: datetime
    cabin: str = Field(pattern=r"^[a-z_]{3,20}$")


class EmailRequest(BaseModel):
    """What the booking service sends to the notifier. Built from records, not from the model,
    except ``note``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str = Field(pattern=r"^[A-Za-z0-9\-]{3,40}$")
    template_id: str = Field(pattern=r"^[a-z0-9_]{1,40}$")
    to: str = Field(max_length=254)
    passenger_name: str = Field(min_length=1, max_length=100)
    flights: list[FlightLine] = Field(default_factory=list, max_length=8)
    vouchers: list[VoucherLine] = Field(default_factory=list, max_length=50)
    note: str | None = Field(default=None, max_length=300)


class UnknownTemplate(ValueError):
    pass


_HERE = Path(__file__).parent
_html = Environment(
    loader=FileSystemLoader(_HERE / "templates"), autoescape=True, undefined=StrictUndefined
)
_text = Environment(
    loader=FileSystemLoader(_HERE / "templates"),
    autoescape=False,  # noqa: S701 (plain-text part; never rendered as HTML)
    undefined=StrictUndefined,
    keep_trailing_newline=True,
)


def money(cents: int) -> str:
    return f"${cents // 100:,}.{cents % 100:02d}"


def compose(req: EmailRequest) -> EmailMessage:
    """The full message. Raises ``UnknownTemplate`` or ``ValueError`` (bad recipient)."""
    template = TEMPLATES.get(req.template_id)
    if template is None:
        raise UnknownTemplate(req.template_id)
    if not _ADDRESS.fullmatch(req.to):
        raise ValueError("invalid recipient")
    context = {
        "subject": template.subject,
        "intro": template.intro,
        "case_id": req.case_id,
        "passenger_name": _plain(req.passenger_name),
        "flights": [
            {
                "flight_number": f.flight_number,
                "origin": f.origin,
                "destination": f.destination,
                "departs": _when(f.departs_at),
                "cabin": f.cabin.replace("_", " "),
            }
            for f in req.flights
        ],
        "vouchers": [
            {"label": LABELS[v.kind], "amount": money(v.amount_cents), "voucher_id": v.voucher_id}
            for v in req.vouchers
        ],
        "total": money(sum(v.amount_cents for v in req.vouchers)),
        "note": filter_note(req.note),
    }
    msg = EmailMessage()
    msg["From"] = SENDER
    msg["To"] = req.to
    msg["Subject"] = template.subject
    text = _text.get_template("_body.txt").render(**context)
    text += "\n" + _text.get_template("_footer.txt").render(**context)
    html = _html.get_template("_body.html").render(**context)
    html += _html.get_template("_footer.html").render(**context) + "</body></html>\n"
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    return msg


def _when(dt: datetime) -> str:
    """``2026-11-07 08:15 (UTC+02:00)``: the time as the record holds it, with its offset."""
    offset = dt.strftime("%z")
    zone = "UTC" if offset in ("", "+0000") else f"UTC{offset[:3]}:{offset[3:]}"
    return f"{dt:%Y-%m-%d %H:%M} ({zone})"


def _plain(name: str) -> str:
    """The passenger's name from the booking, without line breaks or control characters."""
    return re.sub(r"[\x00-\x1f\x7f]", " ", name).strip()
