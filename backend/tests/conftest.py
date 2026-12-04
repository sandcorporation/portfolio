"""Shared fixtures for backend HTTP-boundary tests.

Static fixture files live in tests/fixtures/.
Fake adapters are fixtures here (fake_storage, auth_server, notifier).
"""

import importlib
import json
import os
import resource
import socket
import time
from collections.abc import Generator, Iterator
from pathlib import Path

import pytest
from _pytest.reports import TestReport
from _pytest.runner import CallInfo
from django.core.management.color import no_style
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from pytest_django.fixtures import Settings
from pytest_django.plugin import DjangoDbBlocker
from sandcorp_authkit.testing import FakeJwks, FakeTokenEndpoint, FixedClock
from sandcorp_kit.audit.security import separate_writes
from sandcorp_kit.audit.testing import forget_committed_security_log
from sandcorp_kit.auth.jwks import clear_jwks_caches
from sandcorp_kit.auth.outbound import use_network
from sandcorp_kit.core.clock import use_clock

from adapters import foresight as foresight_adapter
from adapters import metrics as metrics_adapter
from adapters import youtube as youtube_adapter
from adapters.fake_foresight import FakeForesight
from adapters.fake_metrics import FakeMetrics
from adapters.fake_notify import FakeNotifier
from adapters.fake_renderer import FakeRenderer
from adapters.fake_storage import FakeObjectStorage
from adapters.fake_youtube import FakeYoutube
from content.models import Media, PortfolioItem
from core.vite import _read_manifest
from documents.validation import JSON
from oauth import auth
from services import runtime_settings
from tests.db_template import DbTemplate
from tests.site_auth import KitSiteAuth, SiteAuth

_CPU_SPENT = pytest.StashKey[float]()
# CI가 잡 시작 때 정하는 시험 마감(epoch 초). 넘으면 잘리기 전에 멈춰 junit 요약을 남긴다.
_DEADLINE = float(os.environ.get("PORTFOLIO_TEST_DEADLINE") or 0)
FIXTURES = Path(__file__).parent / "fixtures"
# Fixtures shared with the frontend renderer tests live at the repo root.
SHARED_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


@pytest.fixture(scope="session")
def django_db_setup(
    request: pytest.FixtureRequest,
    django_test_environment: None,
    django_db_blocker: DjangoDbBlocker,
    django_db_modify_db_settings: None,
) -> Iterator[None]:
    """pytest-django's database setup plus the migrated-schema template (A3, tests/db_template.py).

    With a cached dump the test database is restored from it, so Django's migrate only confirms
    nothing is left to apply; without one migrate runs and the result is dumped for next time.
    No template variables (local runs) means plain pytest-django behaviour.
    """
    from django.test.utils import setup_databases, teardown_databases

    template = DbTemplate.from_env()
    restored = False
    started = time.monotonic()
    with django_db_blocker.unblock():
        name = "test_" + str(connection.settings_dict["NAME"])
        if template is not None and template.exists():
            template.restore(name)
            restored = True
        db_cfg = setup_databases(
            verbosity=request.config.option.verbose,
            interactive=False,
            serialized_aliases=set(),
            keepdb=restored,
        )
        if template is not None and not restored:
            template.save(name)
    if template is not None:
        reporter = request.config.pluginmanager.get_plugin("terminalreporter")
        if reporter is not None:
            state = "맞음(덤프 복원)" if restored else "안 맞음(migrate 뒤 덤프 저장)"
            reporter.write_line(f"시험 DB 템플릿 {state}: {time.monotonic() - started:.1f}초")
    yield
    with django_db_blocker.unblock():
        teardown_databases(db_cfg, verbosity=request.config.option.verbose)


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "testserver", "db"}


@pytest.fixture(scope="session", autouse=True)
def _no_outside_dns() -> Iterator[None]:
    """A12: the tests resolve no outside name. A call that slips past a fake fails here instead of
    reaching the network (the MySQL driver uses the C library, so the database is not affected)."""
    real = socket.getaddrinfo

    def guarded(host: str | bytes | None, *args: object, **kwargs: object) -> object:
        name = host.decode() if isinstance(host, bytes) else host
        if name is not None and name not in _LOCAL_HOSTS and not name.replace(".", "").isdigit():
            raise OSError(f"시험은 바깥 주소를 해석하지 않는다: {name}")
        return real(host, *args, **kwargs)  # type: ignore[arg-type]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket, "getaddrinfo", guarded)
        yield


@pytest.fixture
def example_document(db: None) -> dict[str, JSON]:
    """The GanadaTrade proposal as a block document. The frontend renderer tests read it too.

    Its gallery points at media 1-3 (images), its audio-compare blocks at 4-6, 8-12 and 13-15
    (audio), its videos at 7 and 16 with posters 1 and 2, and its case-ref at portfolio items
    1-2, so they exist (finished, public media; one hidden item) while the test runs.
    """
    for media_id in (1, 2, 3):
        Media.objects.create(
            pk=media_id,
            object_key=f"example-{media_id}.png",
            content_type="image/png",
            size=1,
            original_filename=f"example-{media_id}.png",
            uploaded_at=timezone.now(),
        )
    audio = (4, 5, 6, 8, 9, 10, 11, 12, 13, 14, 15)
    for media_id, content_type in [(i, "audio/mpeg") for i in audio] + [
        (7, "video/mp4"),
        (16, "video/mp4"),
    ]:
        Media.objects.create(
            pk=media_id,
            object_key=f"example-{media_id}",
            content_type=content_type,
            size=1,
            original_filename=f"example-{media_id}",
            uploaded_at=timezone.now(),
        )
    PortfolioItem.objects.create(pk=1, slug="ramaba", title="라마바 통화 분석")
    PortfolioItem.objects.create(pk=2, slug="hidden-case", title="비공개 사례", is_public=False)
    # Rows with explicit pks leave the id sequences at 1, so the next auto-pk insert in a test
    # would collide with them (order-dependent failures). Move the sequences past them.
    with connection.cursor() as cursor:
        for sql in connection.ops.sequence_reset_sql(no_style(), [Media, PortfolioItem]):
            cursor.execute(sql)
    path = SHARED_FIXTURES / "documents" / "example-proposal.json"
    data: dict[str, JSON] = json.loads(path.read_text(encoding="utf-8"))
    return data


@pytest.fixture(autouse=True)
def vite_manifest() -> Iterator[None]:
    """Serve the shell against a fixed Vite manifest so tests never need a frontend build."""
    _read_manifest.cache_clear()
    with override_settings(
        VITE_DEV_SERVER_URL="", VITE_MANIFEST_PATH=FIXTURES / "vite-manifest.json"
    ):
        yield
    _read_manifest.cache_clear()


@pytest.fixture
def fake_storage(monkeypatch: pytest.MonkeyPatch) -> FakeObjectStorage:
    """Replace the object storage every service uses; assert on its `calls` and `objects`."""
    storage = FakeObjectStorage()
    monkeypatch.setattr("services.media.get_storage", lambda: storage)
    monkeypatch.setattr("content.admin.get_storage", lambda: storage)
    monkeypatch.setattr("services.pdf.get_storage", lambda: storage)
    monkeypatch.setattr("services.og_card.get_storage", lambda: storage)
    return storage


@pytest.fixture
def auth_server(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, kit_auth: KitSiteAuth, db: None
) -> SiteAuth:
    """A fake sandcorp-auth for the operator login (authkit code flow): `auth_server.approve()`
    plays `/authorize`, `.endpoint` the `/token` call, `.jwks`/`.clock` its keys and time.

    The package's fake JWKS signs with the kit fake issuer's key and both share one fixed clock,
    so `auth_server.bearer()` tokens also pass the kit's validator on `/mcp` and `/api/admin`
    (the kit's own fake is `kit_auth`). The package fakes replace the real ones through the
    `oauth.auth` seams; `AUTH_OWNER_SUB` is `owner` and `AUTH_CLIENT_ID`/`AUTH_CLIENT_SECRET`
    the registered admin-login client.
    """
    clock = kit_auth.clock
    jwks = FakeJwks(kit_auth.signing_key)
    cache = jwks.cache(clock)
    settings.AUTH_CLIENT_ID = "portfolio-admin"
    settings.AUTH_CLIENT_SECRET = "test-client-secret"
    endpoint = FakeTokenEndpoint(jwks, clock, client_id="portfolio-admin")
    monkeypatch.setattr(auth, "clock", clock)
    monkeypatch.setattr(auth, "jwks_cache", lambda: cache)
    monkeypatch.setattr(auth, "token_transport", lambda: endpoint)
    return SiteAuth(jwks, endpoint, clock)


_security_writes_seen = 0


@pytest.fixture(autouse=True)
def _forget_kit_security_log(django_db_blocker: DjangoDbBlocker) -> None:
    """The kit writes its security records (refused tokens and so on) on a separate connection,
    so a test's rollback does not remove them. Clear what an earlier test left before this one;
    nothing happens when no such write was made."""
    global _security_writes_seen
    if separate_writes() == _security_writes_seen:
        return
    with django_db_blocker.unblock():
        forget_committed_security_log()
    _security_writes_seen = separate_writes()


@pytest.fixture
def kit_auth(settings: Settings) -> Iterator[KitSiteAuth]:
    """The fake sandcorp-auth for the kit's validator: sign tokens with `kit_auth.issue()` /
    `.bearer()`. The kit's JWKS fetches go to the fake network (never the real one), its clock is
    a fixed one, and `AUTH_OWNER_SUB` is `owner`."""
    settings.AUTH_OWNER_SUB = "owner"
    auth_fake = KitSiteAuth.create(FixedClock())
    clear_jwks_caches()
    with use_network(auth_fake.issuer.network), use_clock(auth_fake.clock):
        yield auth_fake
    clear_jwks_caches()


@pytest.fixture
def notifier(monkeypatch: pytest.MonkeyPatch) -> FakeNotifier:
    """Replace the owner-alert channel; assert on `notifier.sent`, set `notifier.failing`."""
    fake = FakeNotifier()
    monkeypatch.setattr("services.inquiries.get_notifier", lambda: fake)
    monkeypatch.setattr("services.proposal_events.get_notifier", lambda: fake)
    return fake


@pytest.fixture
def renderer(monkeypatch: pytest.MonkeyPatch) -> FakeRenderer:
    """Replace the PDF renderer; assert on `renderer.urls`, set `renderer.failing`."""
    fake = FakeRenderer()
    monkeypatch.setattr("services.pdf.get_renderer", lambda: fake)
    return fake


_DB_FIXTURES = {
    "db",
    "transactional_db",
    "django_db_reset_sequences",
    "django_db_serialized_rollback",
}


@pytest.fixture(autouse=True)
def runtime_settings_without_db(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A test without the database reads no admin overrides (#233): `.env`/settings only.
    Tests with the database read the real shared snapshot."""
    if request.node.get_closest_marker("django_db") or _DB_FIXTURES & set(request.fixturenames):
        return
    monkeypatch.setattr(runtime_settings, "_shared_snapshot", lambda: {"version": 0, "values": {}})


@pytest.fixture(autouse=True)
def foresight() -> Iterator[FakeForesight]:
    """No test reaches news.sandcorp.co.kr: the Foresight gateway is always this fake.
    Assert on `foresight.calls`, set `foresight.failing` or `foresight.articles`."""
    fake = FakeForesight()
    foresight_adapter.set_gateway(fake)
    yield fake
    foresight_adapter.set_gateway(None)


@pytest.fixture(autouse=True)
def youtube() -> Iterator[FakeYoutube]:
    """No test reaches youtube.com: the oEmbed gateway is always this fake.
    Set `youtube.titles` or `youtube.failing`, assert on `youtube.calls`."""
    fake = FakeYoutube()
    youtube_adapter.set_gateway(fake)
    yield fake
    youtube_adapter.set_gateway(None)


@pytest.fixture(autouse=True)
def metrics() -> Iterator[FakeMetrics]:
    """No test reaches metrics.sandcorp.co.kr: the metrics gateway is always this fake.
    Assert on `metrics.calls`, set `metrics.failing` or `metrics.data`."""
    fake = FakeMetrics()
    metrics_adapter.set_gateway(fake)
    yield fake
    metrics_adapter.set_gateway(None)


@pytest.fixture(scope="session", autouse=True)
def _preload_urlconf_and_heavy_modules() -> None:
    """첫 요청의 URLconf 적재와 Pillow·og 카드 import를 시험 본문이 아니라 준비 단계에서 치른다.
    CPU 한도(아래)가 첫 시험 하나에 몰리지 않게 한다."""
    from django.urls import get_resolver

    import services.og_card  # noqa: F401

    assert get_resolver().url_patterns


def pytest_runtest_setup(item: pytest.Item) -> None:
    if _DEADLINE and time.time() > _DEADLINE:
        pytest.exit(
            f"시험 마감(PORTFOLIO_TEST_DEADLINE)을 넘어 {item.nodeid} 앞에서 멈췄다 — "
            "작업 한도 전에 끝내 junit 요약을 남긴다. 느린 시험을 줄인다; 마감을 늘리지 않는다.",
            returncode=1,
        )


# --- 시험 하나의 CPU 한도 (#137) -----------------------------------------------------------
# 시험 본문(call 단계)의 CPU 초(이 프로세스 + 자식)를 재서 한도를 넘고 통과한 시험은 실패로 바꾼다.
# 준비·정리(픽스처)는 재지 않는다. 한도를 올리지 않고 원인을 줄인다. 시험별 예외는 두지 않는다.
# 환경변수 PORTFOLIO_TEST_CPU_LIMIT(초, 0이면 끔)로 환경별로만
# 조정한다. junit에는 `cpu_seconds`가 남는다.
_CPU_LIMIT_SECONDS = float(os.environ.get("PORTFOLIO_TEST_CPU_LIMIT", "1.0"))


def _cpu_seconds() -> float:
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.process_time() + children.ru_utime + children.ru_stime


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None]:
    started = _cpu_seconds()
    try:
        return (yield)
    finally:
        item.stash[_CPU_SPENT] = _cpu_seconds() - started


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: CallInfo[None]
) -> Generator[None, TestReport, TestReport]:
    report = yield
    spent = item.stash.get(_CPU_SPENT, None)
    if report.when == "call" and spent is not None:
        # junitxml은 teardown 보고서의 user_properties를 쓰고
        # pytest는 보고서마다 item의 목록을 복사한다 — item과 report 양쪽에 넣어야 junit에 남는다.
        item.user_properties.append(("cpu_seconds", round(spent, 3)))
        report.user_properties.append(("cpu_seconds", round(spent, 3)))
        if _CPU_LIMIT_SECONDS > 0 and spent > _CPU_LIMIT_SECONDS and report.passed:
            report.outcome = "failed"
            report.longrepr = (
                f"시험 본문이 CPU {spent:.2f}초를 썼다 — 한도 {_CPU_LIMIT_SECONDS:.2f}초"
                " (PORTFOLIO_TEST_CPU_LIMIT). 원인을 찾아 줄인다; 한도를 늘리지 않는다."
            )
    return report


def _seed_services() -> None:
    from django.apps import apps

    for name in ("0025_service", "0029_service_ai_work_automation"):
        importlib.import_module(f"content.migrations.{name}").seed(apps, None)


@pytest.fixture
def services(db: None) -> None:
    """The service rows the data migration put in (content 0025, 0029); puts them back the
    migration's own way for a test that wants them regardless of what ran before."""
    _seed_services()


@pytest.fixture(scope="session", autouse=True)
def _reseed_after_flush() -> Iterator[None]:
    """A transactional test (test_mysql.py) ends with Django flushing every table, which also
    drops the rows the data migrations put in. Put them back right after the flush so the order
    the tests run in (random-order, E2) never decides whether those rows exist."""
    full = TransactionTestCase._fixture_teardown  # type: ignore[attr-defined]

    def teardown(case: TransactionTestCase) -> None:
        full(case)
        _seed_services()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(TransactionTestCase, "_fixture_teardown", teardown)
        yield
