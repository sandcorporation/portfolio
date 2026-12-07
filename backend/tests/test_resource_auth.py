"""sandcorp-auth access tokens at the HTTP boundary: /mcp, the ninja admin API, the metadata.

Rules are sandcorp-auth docs/resource-server-token-validation.md (B*, T*, S*, J*). Since issue 84
the kit's `BearerMiddleware` checks every bearer on `/mcp` and `/api/admin` (its answers are the
`assert_refused` ones) and, since issue 85, the kit's MCP endpoint answers `/mcp` itself (no token:
401 with the `/mcp` metadata address; a token without the tool's scope: 403 on `tools/call`).
"""

import importlib
import socket
import time
from typing import TYPE_CHECKING

import jwt
import pytest
from django.core.checks import run_checks
from django.test import Client
from pytest_django.fixtures import Settings
from sandcorp_authkit.testing import SigningKey
from sandcorp_kit.auth.testing import TEST_RSA_KID, fixed_rsa_key, rsa_public_jwk

from tests.site_auth import KitSiteAuth, SiteAuth

META = 'resource_metadata="https://sandcorp.co.kr/.well-known/oauth-protected-resource"'
NO_TOKEN = f"Bearer {META}"  # the admin API's challenge (authkit's form)
# The kit's `/mcp` challenge points at the metadata document of the `/mcp` resource itself.
MCP_NO_TOKEN = (
    'Bearer resource_metadata="https://sandcorp.co.kr/.well-known/oauth-protected-resource/mcp"'
)
pytestmark = pytest.mark.django_db  # the kit looks the owner up on every bearer request
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse


def assert_refused(response: _MonkeyPatchedWSGIResponse) -> None:
    """The kit's answer to a token it does not take: 401 `invalid_token`, pointing at the
    protected-resource metadata."""
    assert response.status_code == 401
    challenge = response["WWW-Authenticate"]
    assert challenge.startswith("Bearer ")
    assert 'error="invalid_token"' in challenge
    assert "resource_metadata=" in challenge
    assert response.json()["error"] == "invalid_token"


def post_mcp(client: Client, headers: dict[str, str]) -> _MonkeyPatchedWSGIResponse:
    return client.post("/mcp", PING, content_type="application/json", headers=headers)


def test_protected_resource_metadata_names_sandcorp_auth(client: Client) -> None:
    for path in (
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
    ):
        response = client.get(path)
        assert response.status_code == 200
        assert response["Content-Type"] == "application/json"
        assert response.json() == {
            "resource": "https://sandcorp.co.kr/mcp",
            "authorization_servers": ["https://auth.sandcorp.co.kr"],
            "scopes_supported": ["admin", "login"],
            "bearer_methods_supported": ["header"],
        }


def test_valid_token_passes(client: Client, auth_server: SiteAuth) -> None:
    response = post_mcp(client, auth_server.bearer())
    assert response.status_code == 200
    assert response.json() == {"jsonrpc": "2.0", "id": 1, "result": {}}


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Basic b3duZXI6cHc="}, {"Authorization": "Bearer"}],
    ids=["no-header", "basic", "empty-bearer"],
)
def test_no_token_is_401_with_resource_metadata(
    client: Client, auth_server: SiteAuth, headers: dict[str, str]
) -> None:
    response = post_mcp(client, headers)
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == MCP_NO_TOKEN


def test_token_in_query_string_is_ignored(client: Client, auth_server: SiteAuth) -> None:
    response = client.post(
        f"/mcp?access_token={auth_server.issue()}", PING, content_type="application/json"
    )
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == MCP_NO_TOKEN


def test_bearer_scheme_is_case_insensitive(client: Client, auth_server: SiteAuth) -> None:
    headers = {"Authorization": f"bEaReR {auth_server.issue()}"}
    assert post_mcp(client, headers).status_code == 200


def _other_key() -> SigningKey:
    return SigningKey(kid="test-key")  # same kid, another private key


BAD_TOKENS: dict[str, dict[str, object]] = {
    "wrong-aud": {"aud": "https://news.sandcorp.co.kr/mcp"},
    "aud-trailing-slash": {"aud": "https://sandcorp.co.kr/mcp/"},
    "aud-case": {"aud": "https://Sandcorp.co.kr/mcp"},
    "aud-list": {"aud": ["https://sandcorp.co.kr/mcp"]},
    "wrong-iss": {"iss": "https://evil.example"},
    "iss-trailing-slash": {"iss": "https://auth.sandcorp.co.kr/"},
    "not-owner": {"sub": "someone-else"},
    "owner-case": {"sub": "Owner"},
    "no-jti": {"jti": None},
    "no-client-id": {"client_id": None},
    "exp-not-int": {"exp": "9999999999"},
}


@pytest.mark.parametrize("claims", BAD_TOKENS.values(), ids=BAD_TOKENS.keys())
def test_bad_claims_are_401_invalid_token(
    client: Client, auth_server: SiteAuth, claims: dict[str, object]
) -> None:
    response = post_mcp(client, auth_server.bearer(auth_server.issue_with(claims)))
    assert_refused(response)  # the reason stays in the security log, not in the answer


def test_expiry_allows_30_seconds_of_leeway(client: Client, auth_server: SiteAuth) -> None:
    token = auth_server.issue()  # exp = now + 600
    auth_server.clock.advance(600 + 30)
    assert post_mcp(client, auth_server.bearer(token)).status_code == 200
    auth_server.clock.advance(1)
    assert_refused(post_mcp(client, auth_server.bearer(token)))


def test_signature_from_another_key_is_401(client: Client, auth_server: SiteAuth) -> None:
    headers = auth_server.bearer(auth_server.issue(key=_other_key()))
    assert_refused(post_mcp(client, headers))


def test_tampered_payload_is_401(client: Client, auth_server: SiteAuth) -> None:
    header, _, signature = auth_server.issue(scope="login").split(".")
    forged = auth_server.issue(scope="admin").split(".")[1]
    headers = auth_server.bearer(f"{header}.{forged}.{signature}")
    response = post_mcp(client, headers)
    assert response.status_code == 401


@pytest.mark.parametrize("token", ["not-a-jwt", "a.b.c", "x.y"])
def test_malformed_token_is_401(client: Client, auth_server: SiteAuth, token: str) -> None:
    assert_refused(post_mcp(client, auth_server.bearer(token)))


def test_alg_other_than_eddsa_is_401(client: Client, auth_server: SiteAuth) -> None:
    import base64
    import json

    def b64(data: dict[str, object]) -> str:
        raw = json.dumps(data).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    claims_part = auth_server.issue().split(".")[1]
    for alg in ("none", "HS256", "RS256"):
        forged = (
            f"{b64({'alg': alg, 'typ': 'JWT', 'kid': auth_server.jwks.key.kid})}.{claims_part}."
        )
        assert_refused(post_mcp(client, auth_server.bearer(forged)))


def test_missing_kid_is_401(client: Client, auth_server: SiteAuth) -> None:
    import jwt

    token = jwt.encode({"sub": "owner"}, auth_server.jwks.key.private, algorithm="EdDSA")
    assert_refused(post_mcp(client, auth_server.bearer(token)))


@pytest.mark.parametrize("scope", ["login", "administrator", "", "adminlogin"])
def test_missing_scope_is_403_insufficient_scope(
    client: Client, auth_server: SiteAuth, scope: str
) -> None:
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_posts"}}
    response = client.post(
        "/mcp", call, content_type="application/json", headers=auth_server.bearer(scope=scope)
    )
    assert response.status_code == 403  # connecting works; the tool's scope is what is missing
    assert response["WWW-Authenticate"].startswith('Bearer error="insufficient_scope", ')
    assert 'scope="admin"' in response["WWW-Authenticate"]  # the issuer's name (kit 0.7.3)


def test_scope_is_a_space_separated_set(client: Client, auth_server: SiteAuth) -> None:
    headers = auth_server.bearer(scope="login  admin")
    assert post_mcp(client, headers).status_code == 200


def get_whoami(client: Client, headers: dict[str, str]) -> _MonkeyPatchedWSGIResponse:
    return client.get("/api/admin/whoami", headers=headers)


# The JWKS rules (J1-J4) are the kit's cache now, seen through the admin API (only the kit checks
# there); `kit_auth.jwks_fetches` counts what the kit asked the fake sandcorp-auth for.


def test_unknown_kid_refetches_jwks_once_and_follows_rotation(
    client: Client, kit_auth: KitSiteAuth
) -> None:
    assert get_whoami(client, kit_auth.bearer()).status_code == 200
    assert kit_auth.jwks_fetches == 1
    kit_auth.issuer.rotate()
    assert get_whoami(client, kit_auth.bearer()).status_code == 200
    assert kit_auth.jwks_fetches == 2


def test_unknown_kid_still_unknown_after_refetch_is_401(
    client: Client, kit_auth: KitSiteAuth
) -> None:
    assert get_whoami(client, kit_auth.bearer()).status_code == 200
    issuer = kit_auth.issuer
    stray = issuer.token("owner", scope="admin", typ="JWT")
    header, payload, signature = stray.split(".")
    import base64
    import json

    forged_header = json.dumps({"alg": "EdDSA", "typ": "JWT", "kid": "nobody"}).encode()
    forged = (
        f"{base64.urlsafe_b64encode(forged_header).rstrip(b'=').decode()}.{payload}.{signature}"
    )
    assert get_whoami(client, kit_auth.bearer(forged)).status_code == 401
    assert kit_auth.jwks_fetches == 2
    # Within 60 s another unknown kid does not hit the JWKS again (rule J2).
    kit_auth.clock.advance(59)
    get_whoami(client, kit_auth.bearer(forged))
    assert kit_auth.jwks_fetches == 2
    kit_auth.clock.advance(1)
    get_whoami(client, kit_auth.bearer(forged))
    assert kit_auth.jwks_fetches == 3


def test_jwks_is_cached_for_ten_minutes(client: Client, kit_auth: KitSiteAuth) -> None:
    for _ in range(3):
        get_whoami(client, kit_auth.bearer())
    assert kit_auth.jwks_fetches == 1
    kit_auth.clock.advance(600)
    assert get_whoami(client, kit_auth.bearer()).status_code == 200
    assert kit_auth.jwks_fetches == 2


def test_jwks_failure_keeps_old_keys_and_waits_60_seconds(
    client: Client, kit_auth: KitSiteAuth
) -> None:
    assert get_whoami(client, kit_auth.bearer()).status_code == 200
    kit_auth.issuer.serving = False
    kit_auth.clock.advance(600)
    assert get_whoami(client, kit_auth.bearer()).status_code == 200  # the failed refresh keeps keys
    # sandcorp-auth is back, but the kit does not ask again for 60 seconds after a failure.
    kit_auth.issuer.serving = True
    kit_auth.clock.advance(59)
    assert get_whoami(client, kit_auth.bearer()).status_code == 200
    assert kit_auth.jwks_fetches == 1
    kit_auth.clock.advance(1)
    assert get_whoami(client, kit_auth.bearer()).status_code == 200
    assert kit_auth.jwks_fetches == 2


def test_unreachable_jwks_with_empty_cache_is_401(client: Client, kit_auth: KitSiteAuth) -> None:
    kit_auth.issuer.serving = False
    assert_refused(get_whoami(client, kit_auth.bearer()))


def test_without_owner_setting_mcp_is_401_and_site_is_up(
    client: Client, auth_server: SiteAuth, settings: Settings
) -> None:
    """Issue 84 (S12): the kit's owner check refuses every token while `AUTH_OWNER_SUB` is empty,
    so `/mcp` answers 401 where the old view answered 503; the site itself stays up."""
    settings.AUTH_OWNER_SUB = ""
    assert_refused(post_mcp(client, auth_server.bearer()))
    assert client.get("/.well-known/oauth-protected-resource").status_code == 200


def test_ninja_admin_api_uses_the_same_check(client: Client, auth_server: SiteAuth) -> None:
    response = client.get("/api/admin/whoami", headers=auth_server.bearer(scope="admin login"))
    assert response.status_code == 200
    assert response.json() == {
        "sub": "owner",
        "client_id": "test-client",
        "scopes": ["admin", "login"],
        "expires_at": int(auth_server.clock.now().timestamp()) + 600,
    }

    response = client.get("/api/admin/whoami")
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == NO_TOKEN

    response = client.get("/api/admin/whoami", headers=auth_server.bearer(aud="https://x/mcp"))
    assert_refused(response)

    response = client.get("/api/admin/whoami", headers=auth_server.bearer(scope="login"))
    assert response.status_code == 403
    assert response["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="admin"'


def test_admin_api_rejects_login_scope_token(client: Client, auth_server: SiteAuth) -> None:
    response = get_whoami(client, auth_server.bearer(scope="login"))
    assert response.status_code == 403
    assert response["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="admin"'
    assert response.json() == {"error": "forbidden"}


def test_admin_api_no_token_401(client: Client, auth_server: SiteAuth) -> None:
    for headers in ({}, {"Authorization": "Basic b3duZXI6cHc="}):
        response = get_whoami(client, headers)
        assert response.status_code == 401
        assert response["WWW-Authenticate"] == NO_TOKEN
    assert client.get("/api/admin/profile").status_code == 401


def test_admin_whoami_reports_raw_scopes_and_exp(client: Client, kit_auth: KitSiteAuth) -> None:
    """`scopes` is what sandcorp-auth put in the token (`raw_scopes`), not the kit's effective
    `portfolio.*`; `expires_at` is the token's `exp`."""
    token = kit_auth.issue(scope="login admin", lifetime=900)
    response = get_whoami(client, kit_auth.bearer(token))
    assert response.status_code == 200
    assert response.json() == {
        "sub": "owner",
        "client_id": "test-client",
        "scopes": ["admin", "login"],
        "expires_at": int(kit_auth.clock.now().timestamp()) + 900,
    }


def test_existing_owner_bearer_still_works_after_p3(client: Client, auth_server: SiteAuth) -> None:
    """A token made the old way passes the kit's middleware first and the old `/mcp` view's own
    check after it: the owner is not locked out by the switch."""
    listed = client.post(
        "/mcp",
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        content_type="application/json",
        headers=auth_server.bearer(),
    )
    assert listed.status_code == 200
    assert len(listed.json()["result"]["tools"]) == 77
    assert get_whoami(client, auth_server.bearer()).status_code == 200


def test_no_external_jwks_fetch(
    client: Client, auth_server: SiteAuth, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither validator leaves the process: any real socket connection fails the test."""

    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("a test reached the network")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    assert post_mcp(client, auth_server.bearer()).status_code == 200
    assert get_whoami(client, auth_server.bearer()).status_code == 200


def test_manage_check_has_no_kit_auth_warnings() -> None:
    messages = run_checks()
    assert [m.id for m in messages if (m.id or "").startswith("kit_auth.")] == []


def _rs256_token(kit_auth: KitSiteAuth, monkeypatch: pytest.MonkeyPatch) -> str:
    """A token the issuer's JWKS vouches for (an RSA key) but signed RS256 instead of EdDSA."""
    key = fixed_rsa_key()
    ed_jwks = kit_auth.issuer.jwks()
    keys = ed_jwks["keys"]
    assert isinstance(keys, list)
    both = {"keys": [*keys, rsa_public_jwk(key, TEST_RSA_KID)]}
    monkeypatch.setattr(kit_auth.issuer, "jwks", lambda: both)
    now = int(time.time())
    claims = {
        "iss": "https://auth.sandcorp.co.kr",
        "sub": "owner",
        "aud": "https://sandcorp.co.kr/mcp",
        "client_id": "test-client",
        "scope": "admin",
        "jti": "rs256-token",
        "iat": now,
        "exp": now + 600,
    }
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": TEST_RSA_KID, "typ": "JWT"})


@pytest.mark.parametrize("path", ["/api/admin/whoami", "/mcp"])
def test_rs256_signed_token_is_401(
    client: Client,
    auth_server: SiteAuth,
    kit_auth: KitSiteAuth,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
) -> None:
    """sandcorp-auth signs with EdDSA only; the trusted issuer must not take another algorithm."""
    headers = {"Authorization": f"Bearer {_rs256_token(kit_auth, monkeypatch)}"}
    response = post_mcp(client, headers) if path == "/mcp" else client.get(path, headers=headers)
    assert_refused(response)


# The old authkit bearer path and the hand-written MCP protocol are gone (issue 89); the kit
# answers `/mcp` and `/api/admin`, and `oauth.auth` keeps only the operator login and metadata.


def test_no_legacy_bearer_import() -> None:
    from oauth import auth

    for name in ("require_admin", "bearer_config", "BearerConfig", "require_bearer"):
        assert not hasattr(auth, name)
    assert callable(auth.login_config) and callable(auth.protected_resource_metadata)


def test_no_compat_module() -> None:
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("mcpserver.compat")


@pytest.mark.parametrize("module", ["mcpserver.protocol", "mcpserver.views"])
def test_no_old_mcp_protocol(module: str) -> None:
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(module)
