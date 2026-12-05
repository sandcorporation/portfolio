"""Inquiries on the kit inbox (issue 123): the API contract and the two MCP tools.

Only the connection is tested here. Sealing, the IP limit, the honeypot's silence and the
open/answered/closed table are the kit's own tests (`sandcorp_kit.inquiry`); what is checked is
that the home form and the server relay still get the same requests and answers through them.
"""

from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from importlib import import_module

import pytest
from django.apps import apps
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client
from pytest_django.fixtures import Settings
from sandcorp_kit.inquiry.models import Inquiry as KitInquiry
from sandcorp_kit.inquiry.service import Submission, submit
from sandcorp_kit.privacy.models import AccessLog

from adapters.fake_notify import ExplodingNotifier, FakeNotifier
from adapters.notify import Notification, discord_payload
from content.models import Inquiry
from services import inquiries
from tests.site_auth import SiteAuth
from tests.test_mcp import McpClient
from tests.test_mcp_proposals import ok, refused

URL = "/api/inquiries"
FORM = {
    "name": "김대표",
    "company": "가나다상사",
    "contact": "010-1234-5678",
    "message": "견적 문의",
}
SECRET = "shared-secret-value"
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def cache_table(db: None) -> Iterator[None]:
    call_command("createcachetable", verbosity=0)
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def mcp(client: Client, auth_server: SiteAuth) -> McpClient:
    return McpClient(client, auth_server)


@pytest.fixture
def secret(settings: Settings) -> str:
    settings.INQUIRY_SHARED_SECRET = SECRET
    return SECRET


def post(
    client: Client, body: Mapping[str, object], ip: str = "203.0.113.5", **headers: str
) -> int:
    return client.post(
        URL, body, content_type="application/json", headers={"x-forwarded-for": ip, **headers}
    ).status_code


def test_a_browser_inquiry_is_stored_in_the_inbox_and_alerted_once(
    client: Client, notifier: FakeNotifier
) -> None:
    assert post(client, FORM) == 201

    saved = KitInquiry.objects.get()
    assert (saved.name, str(saved.phone), saved.email, saved.kind) == (
        "김대표",
        "+821012345678",
        "",
        "문의",
    )
    assert saved.status == "open"
    assert saved.body == "견적 문의\n\n---\n회사: 가나다상사"  # the company rides after the text
    (alert,) = notifier.sent
    text = " ".join([alert.title, alert.text, *(f"{f.name} {f.value}" for f in alert.fields)])
    for expected in ("portfolio", "문의", "김대표", "가나다상사", "010-1234-5678", "견적 문의"):
        assert expected in text
    assert saved.pk in alert.title and "김대표" not in alert.title

    # A bot's filled honeypot looks like success and keeps nothing; a page on another site and a
    # plain <form> post are refused; a site name without the secret is not believed.
    assert post(client, {**FORM, "website": "http://spam.example"}) == 201
    assert post(client, FORM, origin="https://evil.example") == 403
    assert client.post(URL, FORM).status_code in (400, 403, 415, 422)
    assert post(client, {**FORM, "site": "news"}, **{"x-inquiry-secret": "wrong"}) == 201
    assert [row.body.count("사이트:") for row in KitInquiry.objects.all()] == [0, 0]
    assert len(notifier.sent) == 2


def test_a_server_with_the_shared_secret_names_its_site_and_is_never_limited(
    client: Client, notifier: FakeNotifier, secret: str
) -> None:
    body = {**FORM, "site": "news", "kind": "제안", "website": "filled-by-nobody-but-ignored"}
    statuses = [post(client, body, **{"x-inquiry-secret": secret}) for _ in range(6)]

    assert statuses == [201] * 6  # past the browser limit of 5, and the honeypot is ignored
    assert {row.kind for row in KitInquiry.objects.all()} == {"제안"}
    assert all(row.body.endswith("사이트: news") for row in KitInquiry.objects.all())
    assert "news" in notifier.sent[0].title and "제안" in notifier.sent[0].title


def test_a_browser_is_limited_per_ip_but_the_shared_secret_is_not(
    client: Client, notifier: FakeNotifier
) -> None:
    assert [post(client, FORM) for _ in range(6)] == [201] * 5 + [429]
    assert post(client, FORM, ip="198.51.100.9") == 201


@pytest.mark.parametrize(
    ("contact", "email", "phone"),
    [
        ("Han@Example.com", "han@example.com", ""),
        ("한얼 02-123-4567", "", "+8221234567"),
        ("han@example.com / 010 1234 5678", "han@example.com", "+821012345678"),
    ],
)
def test_the_contact_box_is_read_as_an_email_and_or_a_phone(
    client: Client, notifier: FakeNotifier, contact: str, email: str, phone: str
) -> None:
    assert post(client, {**FORM, "contact": contact}) == 201
    saved = KitInquiry.objects.get()
    assert (saved.email, str(saved.phone), saved.contact) == (email, phone, contact)


@pytest.mark.parametrize(
    "contact",
    ["+1 (555) 010-2030 ext 9", "카톡 abc123 / 01012345678", "카카오톡 hanul"],
)
def test_a_contact_the_kit_cannot_read_is_kept_whole_and_received(
    client: Client, notifier: FakeNotifier, secret: str, contact: str
) -> None:
    """What the news site lets through (an address, or nine digits) is never a 4xx here: a 4xx is
    a permanent failure for that server and the inquiry would be lost."""
    body = {**FORM, "site": "news", "contact": contact}
    assert post(client, body, **{"x-inquiry-secret": secret}) == 201
    assert post(client, {**FORM, "contact": contact}) == 201  # and the browser form likewise

    assert [row.contact for row in KitInquiry.objects.all()] == [contact, contact]
    assert post(client, {**FORM, "contact": "  "}) == 422  # an empty box is still refused


def test_the_kinds_the_form_accepts_are_the_kinds_the_inbox_takes(settings: Settings) -> None:
    assert settings.SANDCORP_KIT["INQUIRY"]["KINDS"] == list(Inquiry.Kind.values)
    assert set(inquiries.Kind.__args__) == set(Inquiry.Kind.values)  # type: ignore[attr-defined]


def test_a_crashing_notifier_does_not_turn_into_a_server_error(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("services.inquiries.get_notifier", lambda: ExplodingNotifier())
    assert post(client, FORM) == 201
    assert KitInquiry.objects.count() == 1


def test_the_discord_payload_cannot_ping_anyone_and_respects_limits() -> None:
    payload = discord_payload(Notification(title="t" * 500, text="@everyone " * 1000))
    assert payload["allowed_mentions"] == {"parse": []}
    embed = payload["embeds"][0]  # type: ignore[index]
    assert len(embed["title"]) <= 256 and len(embed["description"]) <= 4096


def receive(**changes: str) -> str:
    row = submit(
        Submission(**{"name": "홍", "email": "a@b.co", "body": "안녕", "kind": "문의", **changes}),
        ip="203.0.113.1",
    )
    assert row is not None
    return row.pk


def test_the_mcp_tool_lists_inquiries_with_their_text_opened(mcp: McpClient) -> None:
    mine = receive(body="안녕\n\n---\n회사: 가나다\n사이트: news", phone="010-1234-5678")
    receive(name="김", body="견적", contact="카톡 hanul")

    items = ok(mcp, "list_inquiries", {"unhandled_only": True})["items"]

    assert isinstance(items, list) and len(items) == 2
    assert {i["contact"] for i in items if isinstance(i, dict)} == {
        "a@b.co · +821012345678",
        "카톡 hanul",
    }
    listed = next(item for item in items if isinstance(item, dict) and item["id"] == mine)
    assert {k: v for k, v in listed.items() if k != "created_at"} == {
        "id": mine,
        "site": "news",
        "kind": "문의",
        "name": "홍",
        "company": "가나다",
        "contact": "a@b.co · +821012345678",
        "message": "안녕",
        "handled_at": None,
    }


def test_the_mcp_tool_marks_an_inquiry_handled_once(mcp: McpClient) -> None:
    mine = receive()
    receive(name="김")

    first = ok(mcp, "mark_inquiry_handled", {"inquiry_id": mine})
    again = ok(mcp, "mark_inquiry_handled", {"inquiry_id": mine})
    assert first["handled_at"] and again["handled_at"] == first["handled_at"]  # the first stays
    left = ok(mcp, "list_inquiries", {"unhandled_only": True})["items"]
    assert isinstance(left, list) and [i["name"] for i in left if isinstance(i, dict)] == ["김"]
    assert refused(mcp, "mark_inquiry_handled", {"inquiry_id": "no-such-id"})


def _without_reveal(settings: Settings) -> None:
    """The owner's token maps to every inbox scope except `privacy.reveal`."""
    auth = settings.SANDCORP_KIT["AUTH"]
    issuer = {
        **auth["TRUSTED_ISSUERS"][0],
        "scope_map": {"admin": ["portfolio.*", "inquiry.read", "inquiry.handle"]},
    }
    settings.SANDCORP_KIT = {
        **settings.SANDCORP_KIT,
        "AUTH": {**auth, "TRUSTED_ISSUERS": [issuer]},
    }


def _reveals() -> int:
    """Text openings in the kit access log (its own `update` row for a handling is not one)."""
    return AccessLog.objects.filter(action=AccessLog.Action.REVEAL).count()


def _no_text_in(result: Mapping[str, object]) -> None:
    flat = str(result)
    for text in ("홍", "a@b.co", "010-1234-5678", "안녕", "가나다"):
        assert text not in flat


def test_marking_handled_shows_masked_values_even_without_the_reveal_scope(
    mcp: McpClient, settings: Settings
) -> None:
    _without_reveal(settings)
    mine = receive(body="안녕\n\n---\n회사: 가나다\n사이트: news", contact="010-1234-5678")
    opened = _reveals()

    result = ok(mcp, "mark_inquiry_handled", {"inquiry_id": mine})

    assert (result["id"], result["kind"], result["site"]) == (mine, "문의", "news")
    assert result["handled_at"]
    assert KitInquiry.objects.get(pk=mine).status == "answered"
    _no_text_in(result)
    assert _reveals() == opened  # nothing was revealed


def test_marking_handled_with_the_reveal_scope_still_shows_no_text(
    mcp: McpClient,
) -> None:
    mine = receive(body="안녕\n\n---\n회사: 가나다", contact="010-1234-5678")
    opened = _reveals()

    result = ok(mcp, "mark_inquiry_handled", {"inquiry_id": mine})

    _no_text_in(result)
    assert _reveals() == opened
    items = ok(mcp, "list_inquiries", {})["items"]
    assert isinstance(items, list) and isinstance(items[0], dict) and items[0]["message"] == "안녕"
    assert _reveals() > opened  # the listing is where text is opened


def test_the_migration_copies_old_rows_into_the_inbox_once(
    capsys: pytest.CaptureFixture[str],
) -> None:
    migration = import_module("content.migrations.0036_inquiries_to_kit")
    now = NOW
    handled = now - timedelta(days=1)
    old = Inquiry.objects.create(
        name="김대표",
        company="가나다",
        site="news",
        kind="제안",
        contact="Han@Example.com 010-1234-5678",
        message="견적 문의",
    )
    done = Inquiry.objects.create(name="이", contact="02-123-4567", message="끝난 건")
    Inquiry.objects.create(name="박", contact="+1 (555) 010-2030 ext 9", message="섞인 연락처")
    Inquiry.objects.filter(pk=old.pk).update(created_at=now - timedelta(days=30))
    Inquiry.objects.filter(pk=done.pk).update(
        created_at=now - timedelta(days=3), handled_at=handled
    )

    migration.import_inquiries(apps, None)
    assert capsys.readouterr().out == ("kit_inquiry import: imported=3 skipped=0 rejected=0\n")
    first, second, third = KitInquiry.objects.order_by("received_at")
    assert (first.name, first.email, str(first.phone), first.kind, first.status) == (
        "김대표",
        "han@example.com",
        "+821012345678",
        "제안",
        "open",
    )
    assert first.body == "견적 문의\n\n---\n회사: 가나다\n사이트: news"
    assert abs(first.received_at - (now - timedelta(days=30))) < timedelta(seconds=1)
    assert (second.status, second.kind, second.answered_at) == ("answered", "문의", handled)
    assert (third.contact, third.body) == ("+1 (555) 010-2030 ext 9", "섞인 연락처")  # kept whole
    assert first.contact == "Han@Example.com 010-1234-5678"
    assert Inquiry.objects.count() == 3  # the old table is the way back

    migration.import_inquiries(apps, None)  # run again: nothing is added
    assert capsys.readouterr().out.startswith("kit_inquiry import: imported=0 skipped=3 rejected=0")
    assert KitInquiry.objects.count() == 3
