"""The fake sandcorp-auth as tests use it: `SiteAuth` (authkit fakes: the operator login's
`/authorize` and `/token`) and `KitSiteAuth` (the kit's `FakeIssuer`). Both sign with one key and
one clock, so a token from either passes the kit's bearer check."""

from collections.abc import Mapping
from dataclasses import dataclass

from sandcorp_authkit.testing import (
    FakeJwks,
    FakeTokenEndpoint,
    FixedClock,
    SigningKey,
    bearer_header,
)
from sandcorp_kit.auth.testing import FakeIssuer

from oauth import auth


@dataclass
class SiteAuth:
    """A fake sandcorp-auth for this site: `jwks` (its JWKS endpoint), `endpoint` (`/authorize`
    approval and `/token`) and `clock`, plus tokens for this site's resource URL."""

    jwks: FakeJwks
    endpoint: FakeTokenEndpoint
    clock: FixedClock

    def issue(
        self,
        *,
        key: SigningKey | None = None,
        headers: Mapping[str, object] | None = None,
        **claims: object,
    ) -> str:
        """An `/mcp` access token (sub `owner`, scope `admin`); `claim=None` drops one."""
        return self.issue_with(claims, key=key, headers=headers)

    def issue_with(
        self,
        claims: Mapping[str, object],
        *,
        key: SigningKey | None = None,
        headers: Mapping[str, object] | None = None,
    ) -> str:
        """`issue` with the claims as a mapping (for names like `key` or `headers`)."""
        return self.jwks.issue_access_token(
            self.clock,
            audience=auth.RESOURCE,
            key=key,
            headers=headers,
            **{"sub": "owner", "scope": "admin", **claims},
        )

    def bearer(self, token: str | None = None, **claims: object) -> dict[str, str]:
        """Test-client `headers=` carrying `token` (or a fresh one with these claims)."""
        return bearer_header(token or self.issue_with(claims))

    def approve(
        self,
        authorize_url: str,
        *,
        sub: str = "owner",
        scope: str | None = None,
        access_overrides: Mapping[str, object] | None = None,
    ) -> dict[str, str]:
        """The owner approves an `/authorize` request; returns the callback query."""
        return self.endpoint.approve(
            authorize_url, sub=sub, scope=scope, access_overrides=access_overrides
        )


@dataclass
class KitSiteAuth:
    """The same fake sandcorp-auth as the kit's validator sees it (issue 83): `FakeIssuer` signs
    tokens and serves the JWKS on a fake network, `clock` is the kit's clock too.

    Built by `conftest.kit_auth`, which also points the kit at `issuer.network`. Tokens carry
    sandcorp-auth's header (`typ: JWT`) and this site's owner `sub`, `client_id` and scope, the
    same values `SiteAuth.issue` gives."""

    issuer: FakeIssuer
    clock: FixedClock

    @classmethod
    def create(cls, clock: FixedClock) -> KitSiteAuth:
        issuer = FakeIssuer(
            auth.AUTHORIZATION_SERVER,
            f"{auth.AUTHORIZATION_SERVER}/.well-known/jwks.json",
            audience=auth.RESOURCE,
        )
        return cls(issuer, clock)

    @property
    def signing_key(self) -> SigningKey:
        """The issuer's current key as an authkit key, so `SiteAuth` tokens verify here too."""
        return SigningKey(kid=self.issuer.kid, private=self.issuer.key)

    @property
    def jwks_fetches(self) -> int:
        """How many times the kit asked for the JWKS."""
        return len(self.issuer.net.calls)

    def issue(self, **claims: object) -> str:
        """An access token (sub `owner`, scope `admin`); `claim=None` drops one."""
        return self.issue_with(claims)

    def issue_with(self, claims: Mapping[str, object]) -> str:
        values: dict[str, object] = {"scope": "admin", "client_id": "test-client", **claims}
        sub = values.pop("sub", "owner")
        assert isinstance(sub, str)
        return self.issuer.token(sub, typ="JWT", **values)  # type: ignore[arg-type]

    def bearer(self, token: str | None = None, **claims: object) -> dict[str, str]:
        return {"Authorization": f"Bearer {token or self.issue_with(claims)}"}
