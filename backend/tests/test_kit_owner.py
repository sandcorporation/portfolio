"""The owner's identity for sandcorp-kit (issue 83): the extra token check and the first-connection
hook. The kit's `BearerMiddleware` is built here and called on a request; nothing in
`settings.MIDDLEWARE` changes in these tests."""

import pytest
from django.contrib.auth import get_user_model
from django.http import HttpRequest, HttpResponse
from django.test import RequestFactory
from pytest_django.fixtures import Settings
from sandcorp_kit.audit.models import AuditEvent
from sandcorp_kit.auth.models import FederatedSubject
from sandcorp_kit.auth.resource import BearerMiddleware
from sandcorp_kit.auth.tokens import AccessToken, TokenRejected, validate_access_token
from sandcorp_kit.core.models import Membership
from sandcorp_kit.perm.models import RoleAssignment

from oauth import kit_owner
from oauth.auth import AUTHORIZATION_SERVER, RESOURCE
from tests.site_auth import KitSiteAuth

User = get_user_model()


def reject_reason(kit_auth: KitSiteAuth, **claims: object) -> str:
    with pytest.raises(TokenRejected) as raised:
        validate_access_token(kit_auth.issue(**claims))
    return raised.value.reason


def test_owner_token_is_accepted(kit_auth: KitSiteAuth, settings: Settings) -> None:
    access = validate_access_token(kit_auth.issue())
    assert access.sub == "owner"
    assert access.raw_scopes == frozenset({"admin"})
    assert access.scopes == frozenset({"portfolio.*", *settings.INQUIRY_OWNER_SCOPES})


def test_other_sub_rejected(kit_auth: KitSiteAuth) -> None:
    assert reject_reason(kit_auth, sub="someone-else") == "not_owner"


def test_acct_claim_rejected(kit_auth: KitSiteAuth) -> None:
    assert reject_reason(kit_auth, acct="member") == "not_owner_token"


@pytest.mark.parametrize("amr", [["fed"], ["pwd", "fed"]])
def test_amr_fed_rejected(kit_auth: KitSiteAuth, amr: list[str]) -> None:
    assert reject_reason(kit_auth, amr=amr) == "social_login_session"


@pytest.mark.parametrize("amr", ["fed", [1], {"fed": True}])
def test_amr_that_is_not_a_string_list_rejected(kit_auth: KitSiteAuth, amr: object) -> None:
    assert reject_reason(kit_auth, amr=amr) == "amr"


def test_empty_owner_sub_rejects_all(kit_auth: KitSiteAuth, settings: Settings) -> None:
    settings.AUTH_OWNER_SUB = ""
    assert reject_reason(kit_auth) == "not_owner"
    assert reject_reason(kit_auth, sub="") == "claims"  # no empty sub reaches the check


class Passed:
    """A `get_response` that records the requests that reached it."""

    def __init__(self) -> None:
        self.requests: list[HttpRequest] = []

    def __call__(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        return HttpResponse("through")


def call(rf: RequestFactory, kit_auth: KitSiteAuth) -> tuple[HttpResponse, Passed]:
    passed = Passed()
    request = rf.post("/mcp", headers=kit_auth.bearer())
    return BearerMiddleware(passed)(request), passed


def kit_rows() -> tuple[int, int, int, int]:
    return (
        User.objects.count(),
        FederatedSubject.objects.count(),
        Membership.objects.count(),
        RoleAssignment.objects.count(),
    )


@pytest.mark.django_db
def test_owner_first_token_links_existing_user(rf: RequestFactory, kit_auth: KitSiteAuth) -> None:
    owner = User.objects.create_user("owner", is_staff=True, is_superuser=True)
    users = User.objects.count()

    response, passed = call(rf, kit_auth)

    assert response.status_code == 200
    assert len(passed.requests) == 1
    assert User.objects.count() == users
    link = FederatedSubject.objects.get()
    assert (link.iss, link.sub, link.user_id) == (AUTHORIZATION_SERVER, "owner", owner.pk)
    membership = Membership.objects.get()
    assert (membership.user_id, membership.status) == (owner.pk, Membership.Status.ACTIVE)
    assignment = RoleAssignment.objects.get()
    assert (assignment.membership_id, assignment.role.key) == (membership.pk, "owner")
    assert assignment.role.tenant_id is None


@pytest.mark.django_db
def test_owner_first_token_makes_the_user_when_there_is_none(
    rf: RequestFactory, kit_auth: KitSiteAuth
) -> None:
    response, _ = call(rf, kit_auth)

    assert response.status_code == 200
    user = User.objects.get(username="owner")
    assert (user.is_staff, user.is_superuser, user.has_usable_password()) == (True, True, False)
    assert FederatedSubject.objects.get().user_id == user.pk


@pytest.mark.django_db
def test_second_token_reuses_subject_row(
    rf: RequestFactory, kit_auth: KitSiteAuth, monkeypatch: pytest.MonkeyPatch
) -> None:
    call(rf, kit_auth)
    rows = kit_rows()
    calls: list[str] = []
    monkeypatch.setattr(kit_owner, "ensure_owner_membership", lambda user: calls.append("hook"))

    response, passed = call(rf, kit_auth)

    assert response.status_code == 200
    assert len(passed.requests) == 1
    assert calls == []  # the subject row is found; the first-connection hook is not asked again
    assert kit_rows() == rows


@pytest.mark.django_db
def test_inactive_owner_rejected(rf: RequestFactory, kit_auth: KitSiteAuth) -> None:
    User.objects.create_user("owner", is_staff=True, is_superuser=True, is_active=False)

    first, first_passed = call(rf, kit_auth)
    second, second_passed = call(rf, kit_auth)  # now through the stored subject row

    for response, passed in ((first, first_passed), (second, second_passed)):
        assert response.status_code == 401
        assert passed.requests == []
    assert Membership.objects.count() == 0  # an inactive owner gets no membership
    refused = AuditEvent.objects.filter(action="auth.token.rejected", result="denied")
    assert set(refused.values_list("meta__reason", flat=True)) == {"inactive_user"}


@pytest.mark.django_db
def test_hook_returns_none_for_other_issuer_or_sub(
    kit_auth: KitSiteAuth, settings: Settings
) -> None:
    access = validate_access_token(kit_auth.issue())
    other_sub = _with(access, sub="someone-else")
    other_issuer = _with(access, issuer=_replace_issuer(access, "https://elsewhere.example"))

    assert kit_owner.on_first_federated_login(other_sub) is None
    assert kit_owner.on_first_federated_login(other_issuer) is None
    settings.AUTH_OWNER_SUB = ""
    assert kit_owner.on_first_federated_login(access) is None
    assert FederatedSubject.objects.count() == 0
    assert Membership.objects.count() == 0
    assert User.objects.count() == 0


@pytest.mark.django_db
def test_hook_is_idempotent(kit_auth: KitSiteAuth) -> None:
    access = validate_access_token(kit_auth.issue())

    first = kit_owner.on_first_federated_login(access)
    rows = kit_rows()
    second = kit_owner.on_first_federated_login(access)

    assert first is not None
    assert first == second
    assert kit_rows() == rows
    assert (Membership.objects.count(), RoleAssignment.objects.count()) == (1, 1)
    # The hook only answers who the user is; the kit writes the FederatedSubject row.
    assert FederatedSubject.objects.count() == 0


@pytest.mark.django_db
def test_membership_status_already_there_is_kept(kit_auth: KitSiteAuth) -> None:
    owner = User.objects.create_user("owner")
    access = validate_access_token(kit_auth.issue())
    kit_owner.on_first_federated_login(access)
    Membership.objects.filter(user=owner).update(status=Membership.Status.DISABLED)

    kit_owner.on_first_federated_login(access)

    assert Membership.objects.get().status == Membership.Status.DISABLED


def _replace_issuer(access: AccessToken, iss: str) -> object:
    from dataclasses import replace

    return replace(access.issuer, iss=iss)


def _with(access: AccessToken, **changes: object) -> AccessToken:
    from dataclasses import replace

    return replace(access, **changes)  # type: ignore[arg-type]


def test_resource_constants_match_the_issuer(kit_auth: KitSiteAuth) -> None:
    assert (kit_auth.issuer.iss, kit_auth.issuer.audience) == (AUTHORIZATION_SERVER, RESOURCE)
