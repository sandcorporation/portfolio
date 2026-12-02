"""The owner's identity for sandcorp-kit (issue 83).

The site has one person. Their Django `User` (`username` = the sandcorp-auth `sub`) already
exists from the admin login; the kit links a token's `(iss, sub)` to a user through the hook
below on the first request and writes the `FederatedSubject` row itself. The hook only answers
who the user is and makes sure that user is an active member of the one tenant with the `owner`
role. It can run more than once for the same first request (two requests at once), so every step
is get-or-create and changes nothing that is already there.
"""

from django.conf import settings
from django.contrib.auth.models import User
from sandcorp_kit.auth.tokens import AccessToken
from sandcorp_kit.core.context import default_tenant
from sandcorp_kit.core.models import Membership
from sandcorp_kit.perm.models import Role, RoleAssignment
from sandcorp_kit.perm.sync import sync_roles

from oauth import auth


def get_owner(sub: str) -> User:
    """The owner's user, made on first use with an unusable password (the owner only ever
    signs in through sandcorp-auth). Staff, superuser and `is_active` are as they are."""
    user, created = User.objects.get_or_create(
        username=sub, defaults={"is_staff": True, "is_superuser": True}
    )
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    return user


def owner_user(sub: str) -> User | None:
    """The owner's Django user for the admin login: `get_owner`, made staff and superuser
    again if need be; a deactivated user stays out (`None`)."""
    user = get_owner(sub)
    if not user.is_active:
        return None
    if not (user.is_staff and user.is_superuser):
        user.is_staff = user.is_superuser = True
        user.save(update_fields=["is_staff", "is_superuser"])
    return user


def ensure_owner_membership(user: User) -> None:
    """Active membership in the one tenant plus the global `owner` role. Existing rows are
    left alone, a membership's status included."""
    membership, _ = Membership.objects.get_or_create(
        tenant=default_tenant(), user=user, defaults={"status": Membership.Status.ACTIVE}
    )
    role = Role.objects.filter(tenant__isnull=True, key="owner").first()
    if role is None:  # `migrate` puts the global roles in; a flushed database does not have them
        sync_roles()
        role = Role.objects.get(tenant__isnull=True, key="owner")
    RoleAssignment.objects.get_or_create(membership=membership, role=role)


def on_first_federated_login(access: AccessToken) -> User | None:
    """Kit hook `AUTH.ON_FIRST_FEDERATED_LOGIN`: the owner's user for the owner's first token,
    otherwise `None` (the kit refuses an unknown subject). A deactivated owner is returned
    as is, so the kit answers `inactive_user`."""
    owner = settings.AUTH_OWNER_SUB
    if not owner or access.issuer.iss != auth.AUTHORIZATION_SERVER or access.sub != owner:
        return None
    user = get_owner(owner)
    if user.is_active:
        ensure_owner_membership(user)
    return user
