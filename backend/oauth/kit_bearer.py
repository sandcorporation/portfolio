"""The ninja side of sandcorp-kit's bearer check (issue 84).

The kit's `BearerMiddleware` has already validated the token before a view runs: signature,
issuer, audience, expiry, the owner rules (`oauth/kit_checks.py`) and the subject-to-user link
(`oauth/kit_owner.py`). The kit has no ninja adapter, so this class reads what the middleware
left on the request and gives ninja the verified kit `AccessToken` (`request.auth`). Refusals are
the responses this API always sent (`sandcorp_authkit.django.deny`, installed on the API by
`install_bearer_errors`): 401 without a token, 403 when the owner's scope is missing. A token the
kit refused never gets this far; the middleware answered it.
"""

from django.http import HttpRequest
from ninja.security import HttpBearer
from sandcorp_authkit.django import BearerDenied, MissingToken, deny
from sandcorp_authkit.tokens import InsufficientScope
from sandcorp_kit.auth.resource import ACCESS_TOKEN_ATTR
from sandcorp_kit.auth.tokens import AccessToken
from sandcorp_kit.core.scopes import has_scope
from sandcorp_kit.core.tenancy import request_principal

ADMIN_SCOPE = "portfolio.admin"
# The scope name sandcorp-auth knows; it is what the 403 challenge names.
TOKEN_SCOPE = "admin"


class KitAdminAuth(HttpBearer):
    """ninja `auth=KitAdminAuth(...)`: `request.auth` is the kit's verified `AccessToken`."""

    def __init__(self, metadata_url: str) -> None:
        self.metadata_url = metadata_url
        super().__init__()

    def __call__(self, request: HttpRequest) -> AccessToken:
        access = getattr(request, ACCESS_TOKEN_ATTR, None)
        principal = request_principal(request)
        if not isinstance(access, AccessToken) or principal is None:
            missing = MissingToken()
            raise BearerDenied(
                missing, deny(request, missing, resource_metadata_url=self.metadata_url)
            ) from None
        if not has_scope(principal.scopes, ADMIN_SCOPE):
            forbidden = InsufficientScope(TOKEN_SCOPE)
            raise BearerDenied(
                forbidden, deny(request, forbidden, resource_metadata_url=self.metadata_url)
            ) from None
        return access

    def authenticate(self, request: HttpRequest, token: str) -> AccessToken | None:
        raise NotImplementedError  # `__call__` is the whole check
