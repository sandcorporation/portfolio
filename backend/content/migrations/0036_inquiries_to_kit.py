"""Copy the plaintext `content.Inquiry` rows into the kit's sealed inbox (`kit_inquiry`, issue 123).

The kit's own import path does the work (`inquiry.imports.import_record`, kit CHANGELOG 0.9.0):
name, email, phone and body are sealed on the way in; `kind`, the received time and the handled
state come across as they were (`handled_at` becomes `answered_at`). The old row number is the
kit's `external_ref`, so a row already copied is skipped and running this again adds nothing.

- `contact` was one free-text box. The kit keeps it whole (`contact`, sealed) and takes an email
  and a phone number read out of it when there are any, so no row is refused for the way its
  contact was written. A row the kit still refuses stays in the old table and is named in the
  output line.
- `company` and a non-default `site` go after the message as `회사: …` / `사이트: …` lines
  (`services.inquiries.compose_body` reads them back). The helpers are copied here on purpose:
  a migration must not change when the app code does.

The old table is not touched and not dropped here: dropping it is a later release's contract
migration (expand/contract), and until then it is the way back. Prints one line:
`kit_inquiry import: imported=N skipped=M rejected=K`.
"""

import re

from django.db import migrations

DEFAULT_SITE = "portfolio"
_EMAIL = re.compile(r"[^@\s,;/|]+@[^@\s,;/|.]+(?:\.[^@\s,;/|.]+)+")
_DIGITS = re.compile(r"\+?\d[\d\s().-]{5,}\d")


def _split_contact(contact):
    """(email, phone) read out of the old free-text box; either may be empty. The raw text goes
    to the kit as `contact` beside them, so a row is never refused for how it was written."""
    from sandcorp_kit.core.errors import Rejected
    from sandcorp_kit.core.phone import InvalidPhone, parse
    from sandcorp_kit.inquiry.service import Submission, validate

    def kept(value, field):
        if not value:
            return ""
        try:
            validate(Submission(name="-", body="-", contact="-", **{field: value}))
        except Rejected:
            return ""
        return value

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
            phone = parse(candidate).canonical
        except InvalidPhone:
            phone = ""
    return kept(email, "email"), kept(phone, "phone")


def _body(message, company, site):
    lines = []
    if company:
        lines.append(f"회사: {company}")
    if site != DEFAULT_SITE:
        lines.append(f"사이트: {site}")
    return message if not lines else f"{message}\n\n---\n" + "\n".join(lines)


def import_inquiries(apps, schema_editor):
    legacy = list(apps.get_model("content", "Inquiry").objects.order_by("pk"))
    imported = skipped = 0
    rejected = {}
    if legacy:
        from sandcorp_kit.core.context import default_tenant, with_tenant
        from sandcorp_kit.core.errors import Rejected
        from sandcorp_kit.core.principal import Principal
        from sandcorp_kit.inquiry.imports import ImportedInquiry, import_record
        from sandcorp_kit.inquiry.models import SCOPE_IMPORT, Inquiry

        tenant = default_tenant()
        principal = Principal(
            iss="kit:system",
            sub="migration:content.0036",
            kind="system",
            via="migration",
            tenant_id=tenant.pk,
            scopes=frozenset({SCOPE_IMPORT}),
            display="migration:content.0036",
        )
        with with_tenant(tenant):
            for row in legacy:
                email, phone = _split_contact(row.contact)
                answered_at = None
                if row.handled_at is not None:
                    answered_at = max(row.handled_at, row.created_at)
                record = ImportedInquiry(
                    external_ref=str(row.pk),
                    name=row.name,
                    email=email,
                    phone=phone,
                    contact=row.contact,
                    kind=row.kind,
                    body=_body(row.message, row.company, row.site),
                    received_at=row.created_at,
                    status=Inquiry.Status.ANSWERED if answered_at else Inquiry.Status.OPEN,
                    answered_at=answered_at,
                )
                try:
                    done = import_record(principal, record)
                except Rejected as error:  # this row only: keep it, say which fields
                    rejected[row.pk] = ",".join(sorted(error.fields or {}))
                    continue
                if done.created:
                    imported += 1
                else:
                    skipped += 1
    line = f"kit_inquiry import: imported={imported} skipped={skipped} rejected={len(rejected)}"
    if rejected:
        line += " (old ids: " + "; ".join(f"{pk} {why}" for pk, why in rejected.items()) + ")"
    print(line)


class Migration(migrations.Migration):
    dependencies = [
        ("content", "0035_blogpost_featured"),
        ("kit_inquiry", "0004_contact_raw"),
        # The import writes audit and access-log rows and resolves the tenant: those tables first.
        ("kit_core", "0006_slot_binding"),
        ("kit_audit", "0001_initial"),
        ("kit_perm", "0002_granted_at_kit_clock"),
        ("kit_privacy", "0003_pending_file"),
    ]

    operations = [migrations.RunPython(import_inquiries, migrations.RunPython.noop)]
