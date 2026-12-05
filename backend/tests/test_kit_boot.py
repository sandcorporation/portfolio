"""sandcorp-kit boots beside the site without changing a request path (issue 82).

The kit's five apps (core, audit, perm, auth, mcp) and its settings are in; its middleware is
not (that is issue 84), so `/mcp`, `/api/admin/*` and the admin session behave as before.
"""

import io
import re

import pytest
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.test import Client

from core import health
from tests.site_auth import SiteAuth

KIT_APPS = ("kit_core", "kit_audit", "kit_perm", "kit_auth", "kit_mcp")
TABLE_STATEMENT = re.compile(
    r"\b(?:CREATE TABLE|ALTER TABLE|DROP TABLE|RENAME TABLE|CREATE (?:UNIQUE )?INDEX \S+ ON)"
    r"\s+`?(\w+)`?",
    re.IGNORECASE,
)


@pytest.mark.django_db
def test_migrate_creates_kit_tables() -> None:
    tables = set(connection.introspection.table_names())
    for label in KIT_APPS:
        models = list(apps.get_app_config(label).get_models())
        assert models, label
        for model in models:
            assert model._meta.db_table in tables, model


def test_migrations_only_add_tables(db: None) -> None:
    """Every statement of every kit migration names a kit table: nothing of this site's own
    (or Django's) tables is created, altered or dropped."""
    touched: set[str] = set()
    disk = MigrationLoader(None, ignore_no_migrations=True).disk_migrations
    for label in KIT_APPS:
        names = sorted(name for app, name in disk if app == label)
        assert names, label
        for name in names:
            out = io.StringIO()
            call_command("sqlmigrate", label, name, stdout=out)
            touched.update(TABLE_STATEMENT.findall(out.getvalue()))
    assert touched
    assert {table for table in touched if not table.startswith("kit_")} == set()


@pytest.mark.django_db
def test_healthz_and_api_health_coexist(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(health.CHECKS, "worker", lambda: True)  # the worker beat is not the point

    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/health?scope=ready").status_code == 200


def test_readyz_is_not_routed(client: Client) -> None:
    """The kit's `/readyz` reads a worker heartbeat this site's worker never writes (it would be
    503 in production), so only `/healthz` is mounted."""
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 404


def test_existing_owner_bearer_unchanged(client: Client, auth_server: SiteAuth) -> None:
    listed = client.post(
        "/mcp",
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        content_type="application/json",
        headers=auth_server.bearer(),
    )
    assert listed.status_code == 200
    assert len(listed.json()["result"]["tools"]) > 0

    whoami = client.get("/api/admin/whoami", headers=auth_server.bearer())
    assert whoami.status_code == 200
    assert whoami.json()["scopes"] == ["admin"]


@pytest.mark.django_db
def test_existing_admin_session_request_unchanged(client: Client) -> None:
    owner = get_user_model().objects.create_user("owner", is_staff=True, is_superuser=True)
    client.force_login(owner)

    assert client.get(f"/{settings.ADMIN_PATH}").status_code in (200, 302)


def test_scope_map_parsed_from_locked_kit() -> None:
    """The locked kit carries the scope mapping (kit issue 123) and keeps the issuer's own
    scopes beside the mapped ones."""
    import dataclasses

    from sandcorp_kit.auth.tokens import AccessToken, trusted_issuers

    assert "raw_scopes" in {field.name for field in dataclasses.fields(AccessToken)}
    (issuer,) = trusted_issuers()
    assert issuer.iss == "https://auth.sandcorp.co.kr"
    assert issuer.audience == "https://sandcorp.co.kr/mcp"
    assert issuer.effective_scopes(frozenset({"admin"})) == {
        "portfolio.*",
        *settings.INQUIRY_OWNER_SCOPES,
    }
    assert issuer.effective_scopes(frozenset({"login"})) == {"login"}
