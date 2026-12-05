"""Personal data the privacy policy (/privacy, issue 201) promises to drop after a year.

- Inquiries: the whole row, a year after it came in. The inbox is the kit's `kit_inquiry` (issue
  123; its own `inquiry.keep` policy, basis `received_at`). The old plaintext table
  (`content.Inquiry`) keeps its policy until the table is dropped, so what is left in it is purged
  too. Spent IP-limit rows (`SubmitAttempt`) go with each run: the kit's scheduler does not run.
- Proposal views: the IP address and User-Agent of each `ProposalEvent`, a year after the event.
  The event itself stays, so the proposal's history still says when it was opened.

Both are sandcorp-kit retention policies (#91, `sandcorp_kit.privacy.retention`): every purge is
written to the append-only ledger first (`SANDCORP_KIT["ADAPTERS"]["privacy.ledger"]`, a folder on
the worker's volume), then done in one transaction with an audit row and a `PurgedSubject` row,
so a restored backup can be replayed (`manage.py kit_privacy reapply-purges`). The rules and the
`Pruned` answer are what they were before the kit.

`prune()` does both now; `prune_if_due()` does it at most once a day across every process (the
compose `worker` loop calls it, see `manage.py pdf_worker`). `manage.py prune_personal_data` runs
it by hand. Change the periods here and the policy text in services/legal.py together.
"""

import os
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone
from sandcorp_kit.core.context import default_tenant, with_tenant
from sandcorp_kit.core.ext.adapter import Adapter
from sandcorp_kit.inquiry import attempts as inquiry_attempts
from sandcorp_kit.inquiry import retention as kit_inquiry_retention
from sandcorp_kit.privacy import slots as privacy_slots
from sandcorp_kit.privacy.retention import RetentionPolicy, register, run_policy

from content.models import Inquiry, ProposalEvent

INQUIRY_KEEP = timedelta(days=365)
PROPOSAL_VIEW_LOG_KEEP = timedelta(days=365)

# One run a day: the first process to add this key (django_cache, shared) does the work.
DUE_KEY = "retention:pruned-today"
DUE_EVERY = timedelta(days=1)

INQUIRY_POLICY = RetentionPolicy(
    name="inquiry.keep_1y",
    model=Inquiry,
    basis_field="created_at",
    period=f"{INQUIRY_KEEP.days}d",
    action="delete",
)
# Rows already blank are left alone: no ledger line for a row with nothing to blank.
PROPOSAL_EVENT_POLICY = RetentionPolicy(
    name="proposal_event.view_log_1y",
    model=ProposalEvent,
    basis_field="created_at",
    period=f"{PROPOSAL_VIEW_LOG_KEEP.days}d",
    action="anonymize",
    anonymize={"ip": "", "user_agent": ""},
    filter=~Q(ip="") | ~Q(user_agent=""),
)
POLICIES = (INQUIRY_POLICY, PROPOSAL_EVENT_POLICY)


def register_policies() -> None:
    """Register both with the kit (idempotent). Called from `ContentConfig.ready`."""
    for policy in POLICIES:
        register(policy)


@dataclass(frozen=True)
class Pruned:
    inquiries: int  # rows deleted
    proposal_events: int  # rows whose IP and User-Agent were blanked


class LedgerNotReady(RuntimeError):
    """The purge ledger folder is missing or not a mounted volume: nothing was purged."""


def check_ledger_ready() -> None:
    """The kit's local ledger adapter `mkdir -p`s its folder, so a missing or unmounted folder
    would still "work" and the ledger would vanish with the container. Refuse before deleting
    anything: the folder must already exist and (in the container) be a mount point."""
    adapter = privacy_slots.ledger.resolve()
    if not isinstance(adapter, Adapter) or adapter.fake:
        return  # tests and demos use the kit's in-memory ledger
    root = adapter.option("ROOT")
    if not root or not os.path.isdir(root):
        raise LedgerNotReady("purge ledger folder does not exist; create the volume first")
    if settings.PURGE_LEDGER_REQUIRE_MOUNT and not os.path.ismount(root):
        raise LedgerNotReady("purge ledger folder is not a mounted volume")


def prune(now: datetime | None = None) -> Pruned:
    check_ledger_ready()
    # The kit counts a row as due at `<= at - period`; the rule is "older than a year", a strict
    # `<`. Datetimes here have microsecond resolution, so one microsecond earlier is the same.
    at = (now or timezone.now()) - timedelta(microseconds=1)
    with with_tenant(default_tenant()):
        inquiries = run_policy(INQUIRY_POLICY, at) + run_policy(kit_inquiry_retention.policy(), at)
        inquiry_attempts.purge_expired()
        events = run_policy(PROPOSAL_EVENT_POLICY, at)
    return Pruned(inquiries=inquiries, proposal_events=events)


def prune_if_due(now: datetime | None = None) -> Pruned | None:
    """`prune()` unless some process already did in the last day; None when skipped."""
    if not cache.add(DUE_KEY, True, timeout=int(DUE_EVERY.total_seconds())):
        return None
    try:
        return prune(now)
    except Exception:
        cache.delete(DUE_KEY)  # let the next check retry instead of waiting a day
        raise
