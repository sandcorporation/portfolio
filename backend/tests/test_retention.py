"""The privacy policy's retention (issue 201): inquiries and proposal-view IP/UA go after a year,
once a day from the worker loop, or now from `manage.py prune_personal_data`."""

from datetime import timedelta
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.core.cache import cache
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from sandcorp_kit.privacy.ledger import Entry

from content.models import Inquiry, Proposal, ProposalEvent
from services import retention
from tests.test_proposals import make_draft

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def cache_table(db: None) -> None:
    call_command("createcachetable", verbosity=0)
    cache.clear()


def inquiry(name: str, age: timedelta) -> Inquiry:
    row = Inquiry.objects.create(name=name, contact="a@example.com", message="안녕하세요")
    Inquiry.objects.filter(pk=row.pk).update(created_at=timezone.now() - age)
    return row


def event(proposal: Proposal, age: timedelta) -> ProposalEvent:
    return ProposalEvent.objects.create(
        proposal=proposal,
        kind="tab",
        tab_id="main",
        ip="203.0.113.7",
        user_agent="Mozilla/5.0 Test",
        created_at=timezone.now() - age,
    )


def test_inquiries_older_than_a_year_are_deleted_and_newer_ones_stay() -> None:
    inquiry("old", timedelta(days=366))
    inquiry("recent", timedelta(days=364))

    pruned = retention.prune()

    assert pruned.inquiries == 1
    assert list(Inquiry.objects.values_list("name", flat=True)) == ["recent"]


def test_proposal_events_older_than_a_year_lose_ip_and_user_agent_but_stay() -> None:
    proposal = Proposal.objects.get(slug=make_draft().slug)
    old = event(proposal, timedelta(days=366))
    recent = event(proposal, timedelta(days=10))

    assert retention.prune().proposal_events == 1
    assert retention.prune().proposal_events == 0  # already blank: nothing to do again

    old.refresh_from_db()
    recent.refresh_from_db()
    assert (old.ip, old.user_agent, old.kind) == ("", "", "tab")
    assert (recent.ip, recent.user_agent) == ("203.0.113.7", "Mozilla/5.0 Test")


def test_the_daily_run_happens_once_a_day_across_processes() -> None:
    inquiry("old", timedelta(days=400))

    assert retention.prune_if_due() == retention.Pruned(inquiries=1, proposal_events=0)
    inquiry("old again", timedelta(days=400))
    assert retention.prune_if_due() is None  # another process (or this one) already ran today
    assert Inquiry.objects.count() == 1

    cache.delete(retention.DUE_KEY)  # a day later
    assert retention.prune_if_due() is not None
    assert Inquiry.objects.count() == 0


def test_a_failed_run_does_not_wait_a_day_to_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(now: object = None) -> retention.Pruned:
        raise RuntimeError("db down")

    monkeypatch.setattr(retention, "prune", boom)
    with pytest.raises(RuntimeError):
        retention.prune_if_due()
    assert cache.get(retention.DUE_KEY) is None


def test_the_worker_loop_prunes_and_the_command_prunes_now() -> None:
    from core.management.commands import pdf_worker

    inquiry("old", timedelta(days=400))
    pdf_worker.prune_if_due()
    assert Inquiry.objects.count() == 0

    inquiry("old", timedelta(days=400))
    out = StringIO()
    call_command("prune_personal_data", stdout=out)
    assert Inquiry.objects.count() == 0
    assert "문의 1건 삭제" in out.getvalue()


@pytest.fixture
def ledger_lines(monkeypatch: pytest.MonkeyPatch) -> list[Entry]:
    """The kit's in-memory ledger (tests bind `privacy.ledger` to its fake), emptied per test."""
    from sandcorp_kit.privacy import ledger_fake

    monkeypatch.setattr(ledger_fake, "LINES", [])
    return ledger_fake.LINES


def test_every_purge_leaves_a_ledger_line_without_the_person_s_data(
    ledger_lines: list[Entry],
) -> None:
    row = inquiry("Hong Gildong", timedelta(days=400))
    proposal = Proposal.objects.get(slug=make_draft().slug)
    old = event(proposal, timedelta(days=400))

    retention.prune()

    assert {(e.model, e.action) for e in ledger_lines} == {
        ("content.Inquiry", "delete"),
        ("content.ProposalEvent", "anonymize"),
    }
    assert {e.pk for e in ledger_lines} == {str(row.pk), str(old.pk)}
    dump = "".join(e.dumps() for e in ledger_lines)
    assert "Hong Gildong" not in dump and "203.0.113.7" not in dump


def test_when_the_ledger_cannot_be_written_nothing_is_deleted(
    ledger_lines: list[Entry], monkeypatch: pytest.MonkeyPatch
) -> None:
    from sandcorp_kit.privacy.ledger_fake import FakeLedger

    monkeypatch.setattr(FakeLedger, "fail", True)
    inquiry("old", timedelta(days=400))

    with pytest.raises(OSError):
        retention.prune()
    assert Inquiry.objects.count() == 1  # the ledger comes first; the daily check retries later
    assert ledger_lines == []


def test_the_policies_are_registered_with_the_kit() -> None:
    from sandcorp_kit.privacy.retention import policies

    assert {"inquiry.keep_1y", "proposal_event.view_log_1y"} <= set(policies())


def test_exactly_a_year_old_stays_and_one_microsecond_older_goes() -> None:
    now = timezone.now()
    proposal = Proposal.objects.get(slug=make_draft().slug)
    edge = retention.INQUIRY_KEEP
    row_at, row_before, row_after = (
        inquiry(name, timedelta(0)) for name in ("at", "before", "after")
    )
    for row, offset in (
        (row_at, edge),
        (row_before, edge + timedelta(microseconds=1)),
        (row_after, edge - timedelta(microseconds=1)),
    ):
        Inquiry.objects.filter(pk=row.pk).update(created_at=now - offset)
    ev_at, ev_before, ev_after = (event(proposal, timedelta(0)) for _ in range(3))
    edge = retention.PROPOSAL_VIEW_LOG_KEEP
    for ev, offset in (
        (ev_at, edge),
        (ev_before, edge + timedelta(microseconds=1)),
        (ev_after, edge - timedelta(microseconds=1)),
    ):
        ProposalEvent.objects.filter(pk=ev.pk).update(created_at=now - offset)

    pruned = retention.prune(now)

    assert pruned == retention.Pruned(inquiries=1, proposal_events=1)
    assert set(Inquiry.objects.values_list("name", flat=True)) == {"at", "after"}
    blank = {e.pk: e.ip == "" for e in ProposalEvent.objects.all()}
    assert blank == {ev_at.pk: False, ev_before.pk: True, ev_after.pk: False}


def local_ledger(root: object) -> dict[str, Any]:
    kit: dict[str, Any] = settings.SANDCORP_KIT
    return {
        **kit,
        "SLOTS": {**kit["SLOTS"], "privacy.ledger": {"adapter": "local"}},
        "ADAPTERS": {
            "privacy.ledger": {"local": {"default": {"ID": "t", "OPTIONS": {"ROOT": str(root)}}}}
        },
    }


def test_a_missing_ledger_folder_stops_the_purge_and_is_not_created(tmp_path: Path) -> None:
    root = tmp_path / "not-mounted"
    inquiry("old", timedelta(days=400))

    with (
        override_settings(SANDCORP_KIT=local_ledger(root), PURGE_LEDGER_REQUIRE_MOUNT=False),
        pytest.raises(retention.LedgerNotReady),
    ):
        retention.prune()

    assert Inquiry.objects.count() == 1
    assert not root.exists()  # the kit's mkdir -p never ran


def test_a_folder_that_is_not_a_mount_is_refused_in_the_container_setting(
    tmp_path: Path,
) -> None:
    inquiry("old", timedelta(days=400))

    with (
        override_settings(SANDCORP_KIT=local_ledger(tmp_path), PURGE_LEDGER_REQUIRE_MOUNT=True),
        pytest.raises(retention.LedgerNotReady),
    ):
        retention.prune()
    assert Inquiry.objects.count() == 1


def test_an_existing_ledger_folder_gets_the_lines(tmp_path: Path) -> None:
    inquiry("old", timedelta(days=400))

    with override_settings(SANDCORP_KIT=local_ledger(tmp_path), PURGE_LEDGER_REQUIRE_MOUNT=False):
        assert retention.prune().inquiries == 1

    lines = list((tmp_path / "_purge-ledger").glob("*.jsonl"))
    assert len(lines) == 1 and "content.Inquiry" in lines[0].read_text()


def test_inbox_inquiries_older_than_a_year_are_deleted_too() -> None:
    from sandcorp_kit.inquiry.models import Inquiry as KitInquiry
    from sandcorp_kit.inquiry.service import Submission, submit

    def receive(name: str, age: timedelta) -> None:
        row = submit(Submission(name=name, email="a@example.com", body="안녕", kind="문의"), ip="1")
        assert row is not None
        KitInquiry.objects.filter(pk=row.pk).update(received_at=row.received_at - age)

    receive("old", timedelta(days=366))
    receive("recent", timedelta(days=364))

    assert retention.prune().inquiries == 1
    assert [row.name for row in KitInquiry.objects.all()] == ["recent"]
