"""The extra token check this site hangs on the kit's validator (issue 83).

sandcorp-auth issues tokens for many people; this site takes the owner's alone. The rules are
`owner_only` of sandcorp-authkit plus T12 of sandcorp-auth's resource-server doc: a token with
`acct` is not the owner's, a token from the owner's social-login session (`amr` has `fed`) is not
the owner's for owner-only features, and no owner configured means nobody is let in.
"""

from django.conf import settings
from sandcorp_kit.auth.tokens import AccessToken, TokenRejected


def owner_only_check(access: AccessToken) -> None:
    claims = access.claims
    if "acct" in claims:
        raise TokenRejected("not_owner_token")
    amr = claims.get("amr")
    if amr is not None and (
        not isinstance(amr, list) or not all(isinstance(item, str) for item in amr)
    ):
        raise TokenRejected("amr")
    if isinstance(amr, list) and "fed" in amr:
        raise TokenRejected("social_login_session")
    owner = settings.AUTH_OWNER_SUB
    if not owner or access.sub != owner:
        raise TokenRejected("not_owner")
