"""Inquiries: leave one, list them, mark them handled, on the kit inbox (`kit_inquiry`, issue 123).

`submit` is the one entry for both the browser form and the server-to-server post from another
Sandcorp site. Whether the caller is trusted (it proved the shared secret) is decided by the
endpoint; here it only decides what is believed: a trusted caller names its own `site`, skips the
honeypot and the IP limit. An untrusted one is always `portfolio`.

The kit keeps name, email, phone and body sealed and has no company or site column. The form's
single `contact` is read as an email and/or a phone number, and the company and a non-default
site travel as a short trailer after the message (`compose_body` / `split_body`), so the request
and the listing keep the shape they always had.
"""

import logging
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sandcorp_kit.core import errors as kit_errors
from sandcorp_kit.core.encfields import Unreadable
from sandcorp_kit.core.fields import pii_policy
from sandcorp_kit.core.phone import InvalidPhone
from sandcorp_kit.core.phone import parse as parse_phone
from sandcorp_kit.core.principal import Principal
from sandcorp_kit.inquiry import service as kit
from sandcorp_kit.inquiry.errors import RateLimited as KitRateLimited
from sandcorp_kit.inquiry.models import Inquiry
from sandcorp_kit.privacy.reveal import reveal

from adapters.notify import Field as NotifyField
from adapters.notify import Notification, get_notifier
from documents.validation import DocumentError
from services.errors import NotFound, RateLimited, Rejected

logger = logging.getLogger(__name__)

DEFAULT_SITE = "portfolio"
Kind = Literal[
    "문의",
    "제안",
    "신규 개발",
    "유지보수",
    "기타",
    "MCP 연동",
    "Claude Code 자동화",
    "RAG 상담 챗봇",
    "AI 업무 자동화",
]  # also SANDCORP_KIT["INQUIRY"]["KINDS"] in config/settings.py
Text = Annotated[str, StringConstraints(strip_whitespace=True)]

REVEAL_REASON = "MCP list_inquiries"
UNREADABLE = "[읽을 수 없음]"
MASKED = "***"
_EMAIL = re.compile(r"[^@\s,;/|]+@[^@\s,;/|.]+(?:\.[^@\s,;/|.]+)+")
_DIGITS = re.compile(r"\+?\d[\d\s().-]{5,}\d")
_TRAILER = "\n\n---\n"
_TRAILER_LINE = re.compile(r"^(회사|사이트): (.+)$")


class NewInquiry(BaseModel):
    """What a visitor (or the news site) sends. Unknown keys are ignored."""

    model_config = ConfigDict(extra="ignore")

    name: Text = Field(min_length=1, max_length=80)
    company: Text = Field(default="", max_length=120)
    contact: Text = Field(min_length=1, max_length=200)
    message: Text = Field(min_length=1, max_length=4000)
    kind: Kind = "문의"
    site: Text = Field(default=DEFAULT_SITE, max_length=40, pattern=r"^[a-z0-9][a-z0-9-]*$")
    website: str = Field(default="", max_length=500)  # the honeypot; real people leave it empty

    @field_validator("site", mode="before")
    @classmethod
    def blank_site_is_default(cls, value: object) -> object:
        return DEFAULT_SITE if value in (None, "") else value


class InquiryOut(BaseModel):
    id: str
    site: str
    kind: str
    name: str
    company: str
    contact: str
    message: str
    created_at: datetime
    handled_at: datetime | None


@dataclass(frozen=True)
class Received:
    """`inquiry` is None when the honeypot swallowed it; the caller still answers success."""

    inquiry: InquiryOut | None


def split_contact(contact: str) -> tuple[str, str]:
    """What the form's one `contact` box holds as (email, phone): an address anywhere in it, and
    the rest (or a digit run in it) as a phone number. Either may be empty — the kit keeps the
    whole text beside them, so nothing is refused for the way it was written. Only values the
    kit itself accepts are returned, so they can never fail the receipt."""
    text = contact.strip()
    email = ""
    found = _EMAIL.search(text)
    if found:
        email = found.group(0)
        text = f"{text[: found.start()]} {text[found.end() :]}".strip(" ,;/|·")
    phone = ""
    for candidate in (text, *(m.group(0) for m in _DIGITS.finditer(text))):
        if not candidate or phone:
            continue
        try:
            phone = parse_phone(candidate).canonical
        except InvalidPhone:  # words around the number ("카톡 010-…"): try the number alone
            phone = ""
    return _kept(email, "email"), _kept(phone, "phone")


def _kept(value: str, field: str) -> str:
    """`value` if the kit takes it in that box, else empty (the raw contact still travels)."""
    if not value:
        return ""
    try:
        kit.validate(kit.Submission(name="-", body="-", contact="-", **{field: value}))
    except kit_errors.Rejected:
        return ""
    return value


def compose_body(message: str, *, company: str, site: str) -> str:
    """The message, then the company and a non-default site as `회사: …` / `사이트: …` lines."""
    lines = []
    if company:
        lines.append(f"회사: {company}")
    if site != DEFAULT_SITE:
        lines.append(f"사이트: {site}")
    return message if not lines else f"{message}{_TRAILER}" + "\n".join(lines)


def split_body(body: str) -> tuple[str, str, str]:
    """`compose_body` backwards: (message, company, site). Text that only looks like a trailer
    stays in the message."""
    message, divider, tail = body.rpartition(_TRAILER)
    if not divider:
        return body, "", DEFAULT_SITE
    found: dict[str, str] = {}
    for line in tail.split("\n"):
        match = _TRAILER_LINE.match(line)
        if match is None or match.group(1) in found:
            return body, "", DEFAULT_SITE
        found[match.group(1)] = match.group(2)
    return message, found.get("회사", ""), found.get("사이트", DEFAULT_SITE)


def _invalid(error: kit_errors.Rejected) -> Rejected:
    return Rejected(
        [
            DocumentError(_FIELD_OF.get(name, name), ", ".join(reasons))
            for name, reasons in (error.fields or {}).items()
        ]
    )


_FIELD_OF = {"email": "contact", "phone": "contact", "body": "message"}


def notification_for(
    inquiry_id: str, data: NewInquiry, *, site: str, contact: str | None = None
) -> Notification:
    fields = [
        NotifyField("사이트", site, inline=True),
        NotifyField("구분", data.kind, inline=True),
        NotifyField("이름", data.name, inline=True),
    ]
    if data.company:
        fields.append(NotifyField("회사", data.company, inline=True))
    fields.append(NotifyField("연락처", contact or data.contact))
    return Notification(
        # The number keeps each inquiry's title distinct; never the sender's name or contact.
        title=f"새 {data.kind} #{inquiry_id} · {site}",
        text=data.message,
        fields=tuple(fields),
    )


def submit(data: NewInquiry, *, trusted: bool, ip: str) -> Received:
    site = data.site if trusted else DEFAULT_SITE
    email, phone = split_contact(data.contact)
    submission = kit.Submission(
        name=data.name,
        email=email,
        phone=phone,
        contact=data.contact,
        body=compose_body(data.message, company=data.company, site=site),
        kind=data.kind,
        honeypot="" if trusted else data.website,
    )
    # The kit counts every attempt against an IP. A trusted server applied its own limit, so it
    # gets a fresh key each time and never meets this one.
    try:
        row = kit.submit(submission, ip=f"trusted:{uuid.uuid4().hex}" if trusted else ip)
    except KitRateLimited:
        raise RateLimited("문의가 너무 많습니다. 잠시 후 다시 시도해 주세요.") from None
    except kit_errors.Rejected as error:
        raise _invalid(error) from None
    if row is None:  # a bot filled the hidden field: look successful, keep nothing
        return Received(None)
    try:  # saved already: an alert problem of any kind must not undo or fail the receipt
        get_notifier().send(notification_for(row.pk, data, site=site))
    except Exception:
        logger.exception("inquiry alert crashed")
    return Received(
        InquiryOut(
            id=row.pk,
            site=site,
            kind=data.kind,
            name=data.name,
            company=data.company,
            contact=data.contact,
            message=data.message,
            created_at=row.received_at,
            handled_at=None,
        )
    )


def _out(principal: Principal, row: Inquiry) -> InquiryOut:
    try:
        shown = reveal(
            principal, row, ["name", "email", "phone", "contact", "body"], reason=REVEAL_REASON
        )
    except kit_errors.NeedsHuman:  # a sealed value the key ring cannot open: say so, list the rest
        logger.warning("inquiry %s is unreadable", row.pk)
        shown = {"name": UNREADABLE, "email": "", "phone": "", "contact": "", "body": UNREADABLE}
    message, company, site = split_body(str(shown["body"]))
    return InquiryOut(
        id=row.pk,
        site=site,
        kind=row.kind,
        name=str(shown["name"]),
        company=company,
        contact=str(shown["contact"]) or _read_back(shown),
        message=message,
        created_at=row.received_at,
        handled_at=row.answered_at or row.closed_at,
    )


def _hidden(kind: str, value: object) -> str:
    """The kit's masking of one sealed value; a value that cannot be opened shows the marker."""
    policy = pii_policy()
    if isinstance(value, Unreadable) or policy is None:
        return MASKED
    return str(policy.mask(kind, value) or "")


def _out_masked(row: Inquiry) -> InquiryOut:
    """An inquiry as the handling result shows it: masked values, no `reveal` (so no access-log
    row and no reveal scope). Only the site, which is not personal data, is read out of the body."""
    body = row.body
    site = DEFAULT_SITE if isinstance(body, Unreadable) else split_body(str(body))[2]
    return InquiryOut(
        id=row.pk,
        site=site,
        kind=row.kind,
        name=_hidden("name", row.name),
        company="",
        contact=_hidden("text", row.contact),
        message=_hidden("text", body),
        created_at=row.received_at,
        handled_at=row.answered_at or row.closed_at,
    )


def _read_back(shown: Mapping[str, object]) -> str:
    """An inquiry with no raw contact (made outside the form) shows its email and phone."""
    return " · ".join(v for v in (str(shown["email"]), str(shown["phone"])) if v)


def list_inquiries(
    principal: Principal, *, unhandled_only: bool = False, limit: int = 50
) -> list[InquiryOut]:
    rows = Inquiry.objects.order_by("-received_at", "-pk")
    if unhandled_only:
        rows = rows.filter(status=Inquiry.Status.OPEN)
    return [_out(principal, row) for row in rows[:limit]]


def mark_handled(principal: Principal, inquiry_id: str) -> InquiryOut:
    """Idempotent: handling an already handled (or closed) inquiry keeps its first handled time.
    The result carries masked values only; the text itself is opened by `list_inquiries`."""
    try:
        row = kit.answer(principal, inquiry_id)
    except kit_errors.NotFound:
        raise NotFound(f"문의 {inquiry_id}번이 없습니다") from None
    except kit_errors.Conflict:  # answered or closed already
        row = Inquiry.objects.get(pk=inquiry_id)
    return _out_masked(row)
