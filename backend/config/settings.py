"""Django settings. Every deploy-specific value comes from the environment (see /.env.example)."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


DEBUG = env("DJANGO_DEBUG", "0") == "1"
SECRET_KEY = env("DJANGO_SECRET_KEY") or ("dev-insecure-key" if DEBUG else "")
if not SECRET_KEY:
    raise RuntimeError("DJANGO_SECRET_KEY is required when DJANGO_DEBUG is not 1")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")
# NPMplus terminates TLS and forwards X-Forwarded-Proto.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# The site is served over HTTPS only; keep the admin session and CSRF cookies off plain HTTP.
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "content",
    "oauth",
    "mcpserver",
    # sandcorp-kit (issue 81): `notify`·`sheets`·`ai` stay uninstalled. `jobs`, `storage` and
    # `privacy` are here for the retention policies (#91): the kit refuses to register a policy
    # without `kit_jobs`; its scheduler never runs here (no kit worker): `pdf_worker` calls them.
    "sandcorp_kit.core",
    "sandcorp_kit.audit",
    "sandcorp_kit.perm",
    "sandcorp_kit.auth",
    "sandcorp_kit.mcp",
    "sandcorp_kit.jobs",
    "sandcorp_kit.storage",  # the purge imports its slot even with no file to drop (kit 0.4.0)
    "sandcorp_kit.privacy",
    "sandcorp_kit.inquiry",  # the inquiry inbox (issue 123)
]

# Order as sandcorp-kit asks (its checks warn otherwise): the credential boundary before session
# and CSRF, then audit, bearer, tenant and scope after the session and message middleware.
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "sandcorp_kit.auth.middleware.CredentialBoundary",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "sandcorp_kit.audit.middleware.AuditMiddleware",
    "sandcorp_kit.auth.resource.BearerMiddleware",
    "sandcorp_kit.core.middleware.TenantMiddleware",
    "sandcorp_kit.perm.effective.ScopeMiddleware",
    "core.middleware.RuntimeSettingsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]


def db_options(connect_timeout: str, read_timeout: str) -> dict[str, object]:
    """mysqlclient options; read/write waits only when read_timeout > 0 (web only)."""
    options: dict[str, object] = {"charset": "utf8mb4", "connect_timeout": int(connect_timeout)}
    if int(read_timeout) > 0:
        options["read_timeout"] = options["write_timeout"] = int(read_timeout)
    return options


# MySQL (OCI HeatWave in production, `make db` locally). The database is created with
# utf8mb4 / utf8mb4_0900_as_cs so slugs, client codes and usernames compare case-sensitively,
# as they did on Postgres. Django opens sessions in READ COMMITTED; keep it (the document-number
# serialisation in services/publishing.py relies on reading the latest commit after the lock).
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": env("DB_NAME", "portfolio"),
        "USER": env("DB_USER", "portfolio"),
        "PASSWORD": env("DB_PASSWORD", "portfolio"),
        "HOST": env("DB_HOST", "127.0.0.1"),
        "PORT": env("DB_PORT", "3306"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        # A database that does not answer must fail in seconds, not at the OS default: gunicorn
        # kills a worker at 30s and the plain English 500 goes out instead of core/errors.py's page
        # (issue 70). connect_timeout covers new connections; DB_READ_TIMEOUT (web only, set by the
        # Dockerfile CMD) covers a reused connection that stalls (issue 74).
        "OPTIONS": db_options(env("DB_CONNECT_TIMEOUT", "3"), env("DB_READ_TIMEOUT", "0")),
        "TEST": {"CHARSET": "utf8mb4", "COLLATION": "utf8mb4_0900_as_cs"},
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Shared across gunicorn workers (a per-process cache would multiply the limit by the worker count).
# Used by the proposal access-code limit, the inquiry limit and the tracking dedupe.
# Create the table with `manage.py createcachetable` (deploy.sh does, after migrate).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "django_cache",
    }
}

# Proxies in front of Django that append to X-Forwarded-For (NPMplus = 1). Every IP rate limit
# reads it through core/clientip.py.
PROXY_HOPS = int(env("PROXY_HOPS", "1"))

# Inquiry form (issue #17). Server-to-server posts (news site) prove themselves with the shared
# secret; empty means no one can. The Discord webhook URL is secret too; empty skips alerts only.
# The names in services/runtime_settings.py::REGISTRY are only the fallback: an admin 「운영 설정」
# override wins (#233), so read them through runtime_settings.get, never settings.<name>.
INQUIRY_SHARED_SECRET = env("INQUIRY_SHARED_SECRET")
INQUIRY_RATE_LIMIT = 5  # browser submissions per IP per window
INQUIRY_RATE_WINDOW_SECONDS = 60 * 60
DISCORD_WEBHOOK_URL = env("DISCORD_WEBHOOK_URL")
DISCORD_ALERTS_WEBHOOK_URL = env("DISCORD_ALERTS_WEBHOOK_URL")
# Second alert destination (issue 26): operational alerts only, same body as Discord. Empty skips.
ALERTS_NOTICE_WEBHOOK_URL = env("ALERTS_NOTICE_WEBHOOK_URL")
# Second activity destination (issue 28): inquiries and proposal events, same body. Empty skips.
ACTIVITY_NOTICE_WEBHOOK_URL = env("ACTIVITY_NOTICE_WEBHOOK_URL")

# Foresight (news.sandcorp.co.kr) public JSON for the home page's recent-articles section (#74).
# Empty turns the section off. The adapter caches 10 minutes in django_cache.
FORESIGHT_API_URL = env("FORESIGHT_API_URL", "https://news.sandcorp.co.kr/api/public/articles")
# Aggregate numbers (AI-Trend-News #77) for the home evidence row (#91). Empty switches it off.
FORESIGHT_STATS_URL = env("FORESIGHT_STATS_URL", "https://news.sandcorp.co.kr/api/public/stats")
FORESIGHT_TIMEOUT_SECONDS = 3

# YouTube oEmbed for a Short's title when it is registered (issue 207). Empty never looks titles up.
YOUTUBE_OEMBED_URL = env("YOUTUBE_OEMBED_URL", "https://www.youtube.com/oembed")
YOUTUBE_TIMEOUT_SECONDS = 3
# The channel whose new uploads become home Shorts (issue 211); empty switches the sync off.
YOUTUBE_CHANNEL_ID = env("YOUTUBE_CHANNEL_ID", "UCnaM_8rEMk751BPnEW4Jifw")
YOUTUBE_FEED_URL = "https://www.youtube.com/feeds/videos.xml"

# sandcorp-metrics (metrics.sandcorp.co.kr) visit counts (#81). METRICS_SNIPPET_URL is the counting
# script the public pages load (empty = not loaded); METRICS_API_URL the public totals the home
# page shows (empty = no numbers). The adapter caches 60 seconds in django_cache.
METRICS_SNIPPET_URL = env("METRICS_SNIPPET_URL", "")
METRICS_SITE_KEY = env("METRICS_SITE_KEY", "sandcorp")
METRICS_API_URL = env("METRICS_API_URL", "https://metrics.sandcorp.co.kr/api/stats")
METRICS_TIMEOUT_SECONDS = 3

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"
USE_I18N = True
USE_TZ = True

# Django admin lives on a hard-to-guess path in production.
# Absolute-URL base for sitemap.xml and robots.txt (they have no request host to trust).
# Search-engine ownership meta (#111): empty -> no tag.
GOOGLE_SITE_VERIFICATION = env("GOOGLE_SITE_VERIFICATION").strip()
# 네이버 서치어드바이저 소유확인 코드는 공개 코드라 기본값으로 둔다(#143). 빈 값을 주면 끈다.
NAVER_SITE_VERIFICATION = env(
    "NAVER_SITE_VERIFICATION", "4768f013dc8c37a24a2b074f7037a60af45c9455"
).strip()
SITE_URL = env("SITE_URL", "https://sandcorp.co.kr").rstrip("/")
# sandcorp-auth: the owner's username, the only `sub` this site accepts (empty -> /mcp is 503).
AUTH_OWNER_SUB = env("AUTH_OWNER_SUB").strip()
ADMIN_PATH = env("DJANGO_ADMIN_PATH", "admin/").strip("/") + "/"
# sandcorp-auth confidential client for the admin login (oauth/admin_login.py). Registered at
# sandcorp-auth with redirect URI `{SITE_URL}/{ADMIN_PATH}oauth/callback/`.
# Empty -> only the sandcorp-auth admin login is off (503); the site runs.
AUTH_CLIENT_ID = env("AUTH_CLIENT_ID").strip()
AUTH_CLIENT_SECRET = env("AUTH_CLIENT_SECRET").strip()

# sandcorp-kit (issue 81). The site is a resource server for sandcorp-auth: the kit validates
# its access tokens (single tenant, one owner). Values are code constants, not env: the issuer,
# JWKS address and `/mcp` audience are fixed by sandcorp-auth (oauth/auth.py has the same ones).
EMAIL_BACKEND = "sandcorp_kit.core.mail.GuardedBackend"
from mcpserver.instructions import INSTRUCTIONS  # noqa: E402  # a plain string module

_AUTHORIZATION_SERVER = "https://auth.sandcorp.co.kr"
# The append-only purge ledger (#91): one JSON line per purged row, outside the database so a
# restored backup cannot bring a purged person back unnoticed. A folder on a persistent volume of
# the `worker` container; the kit appends under `_purge-ledger/`. The path is fixed on purpose: it
# is the mount target in docker-compose.prod.yml (only the host side, `PURGE_LEDGER_DIR`, moves).
# The kit's local adapter would create a missing folder itself, so `services/retention.py` checks
# before every run that it exists and (unless `PURGE_LEDGER_REQUIRE_MOUNT=0`, for running outside
# a container) is a mount point, and refuses to purge otherwise.
PURGE_LEDGER_ROOT = "/var/lib/portfolio/purge"
PURGE_LEDGER_REQUIRE_MOUNT = env("PURGE_LEDGER_REQUIRE_MOUNT", "1") != "0"
_MCP_RESOURCE = "https://sandcorp.co.kr/mcp"
INQUIRY_OWNER_SCOPES = ["inquiry.read", "inquiry.read_contact", "inquiry.handle", "privacy.reveal"]
SANDCORP_KIT = {
    "TENANCY": "single",
    # The one slot the retention policies need: where the purge ledger is written. Bound here, not
    # in the database (the slot has no tenant binding), so no `kit_slots bind` is needed.
    "SLOTS": {
        "privacy.ledger": {"adapter": "local", "account": "main"},
        # The kit's purge reaches for the file store even with no file to drop; nothing is ever
        # stored through it here (the site keeps its own media adapter), so it points at a
        # folder beside the ledger that stays empty.
        "storage.backend": {"adapter": "local", "account": "main"},
    },
    "ADAPTERS": {
        "privacy.ledger": {
            "local": {
                "main": {"ID": "portfolio-purge-ledger", "OPTIONS": {"ROOT": PURGE_LEDGER_ROOT}}
            }
        },
        "storage.backend": {
            "local": {
                "main": {
                    "ID": "portfolio-unused-files",
                    "OPTIONS": {"ROOT": f"{PURGE_LEDGER_ROOT}/files"},
                }
            }
        },
    },
    # The site sends no mail; the kit check (kit_core.E141) wants the default connection to be
    # its guard, with the real backend named here.
    "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
    "AUDIT": {"HASH_CHAIN": True},
    # Home form and server relays (services/inquiries.py). KINDS is `content.Inquiry.Kind` (a test
    # keeps the two equal); the browser limit is the old one: INQUIRY_RATE_LIMIT per IP per
    # INQUIRY_RATE_WINDOW_SECONDS. BODY_MAX leaves room for the company/site trailer after a
    # 4000-character message. No NOTIFY/REPLY_TEMPLATE: alerts keep going to Discord and the site
    # sends no mail (no `kit_notify`).
    "INQUIRY": {
        "KINDS": [
            "문의",
            "제안",
            "신규 개발",
            "유지보수",
            "기타",
            "MCP 연동",
            "Claude Code 자동화",
            "RAG 상담 챗봇",
            "AI 업무 자동화",
        ],
        "BODY_MAX": 4400,
        "HONEYPOT_FIELD": "website",
        "LIMIT": {"WINDOW": INQUIRY_RATE_WINDOW_SECONDS, "MAX": INQUIRY_RATE_LIMIT},
    },
    "AUTH": {
        "MODES": ["session", "resource_server"],
        # Only these paths read a bearer token; the public pages ignore an Authorization header
        # as they always did.
        "PROTECTED_PATHS": ["/mcp", "/api/admin"],
        # The one resource this site serves (RFC 8707 audience). kit_mcp.W003 (kit 0.3.0+) wants
        # the `/mcp` entry to sit inside a registered resource; `/api/admin` has none, so the
        # kit falls back to the issuer's `audience`, which is this same value.
        "RESOURCES": [_MCP_RESOURCE],
        # The scopes the MCP tool table is checked against (`manage.py kit_mcp_tools --check`).
        # sandcorp-auth is the authorization server; `scope_map` below turns its `admin` into these.
        "SCOPES": ["portfolio.*"],
        # First connection of the owner's token: link the existing user (oauth/kit_owner.py).
        "ON_FIRST_FEDERATED_LOGIN": "oauth.kit_owner.on_first_federated_login",
        "TRUSTED_ISSUERS": [
            {
                "iss": _AUTHORIZATION_SERVER,
                "jwks_uri": f"{_AUTHORIZATION_SERVER}/.well-known/jwks.json",
                "audience": _MCP_RESOURCE,
                # sandcorp-auth signs its access tokens with `typ: JWT` (not RFC 9068's `at+jwt`,
                # the kit's default); the kit lowercases the header before comparing.
                "typ": "jwt",
                # sandcorp-auth signs with EdDSA only (the old authkit check took nothing else);
                # the kit's default also takes RS256.
                "algorithms": ["EdDSA"],
                # The token scope is `admin` alone; the kit's tool scopes are `<resource>.<verb>`.
                # The inbox's own scopes ride along (issue 123): the owner reads the contact
                # details (a logged reveal) and marks an inquiry answered.
                "scope_map": {"admin": ["portfolio.*", *INQUIRY_OWNER_SCOPES]},
            }
        ],
    },
    "MCP": {
        "RESOURCE": _MCP_RESOURCE,
        # Browsers only (a request with an Origin header); native MCP clients send none.
        "ALLOWED_ORIGINS": ["https://claude.ai"],
        "SERVER_NAME": "sandcorp-portfolio",
        "SERVER_VERSION": "0.1.0",
        "INSTRUCTIONS": INSTRUCTIONS,
    },
}

# Static files: whitenoise serves collectstatic output, which includes the Vite build.
STATIC_URL = "/static/"
STATIC_ROOT = Path(env("DJANGO_STATIC_ROOT", str(BASE_DIR / "staticfiles")))
FRONTEND_DIST = Path(env("FRONTEND_DIST", str(BASE_DIR.parent / "frontend" / "dist")))
STATICFILES_DIRS = [FRONTEND_DIST] if FRONTEND_DIST.is_dir() else []
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

# Object storage (OCI S3-compatible API). Without these the site runs and only media is off.
STORAGE_ENDPOINT_URL = env("STORAGE_ENDPOINT_URL")
STORAGE_REGION = env("STORAGE_REGION", "ap-chuncheon-1")
STORAGE_ACCESS_KEY = env("STORAGE_ACCESS_KEY")
STORAGE_SECRET_KEY = env("STORAGE_SECRET_KEY")
STORAGE_PUBLIC_BUCKET = env("STORAGE_PUBLIC_BUCKET")
STORAGE_PRIVATE_BUCKET = env("STORAGE_PRIVATE_BUCKET")
STORAGE_PUBLIC_BASE_URL = env("STORAGE_PUBLIC_BASE_URL")

# HTML shell <-> Vite. In dev, point VITE_DEV_SERVER_URL at `pnpm dev` (http://localhost:5173);
# otherwise the shell reads the build manifest.
VITE_DEV_SERVER_URL = env("VITE_DEV_SERVER_URL").rstrip("/")
VITE_MANIFEST_PATH = FRONTEND_DIST / ".vite" / "manifest.json"
VITE_ENTRY = "src/main.tsx"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", "INFO")},
}

# Proposals: the supplier named on every cover, and how long a signed preview link lives. Thirty
# minutes covers reading a draft through; an older link is simply issued again from the admin.
SUPPLIER_NAME = env("SUPPLIER_NAME", "샌드코프")
PROPOSAL_PREVIEW_MAX_AGE = 30 * 60
# A blog draft's preview link (/preview/blog/<token>, #147) lives as long.
BLOG_PREVIEW_MAX_AGE = PROPOSAL_PREVIEW_MAX_AGE
# A tip draft's preview link (/preview/tips/<token>, issue 203) too.
TIP_PREVIEW_MAX_AGE = BLOG_PREVIEW_MAX_AGE
# A service page's preview link (/preview/services/<token>, issue 215) too.
SERVICE_PREVIEW_MAX_AGE = BLOG_PREVIEW_MAX_AGE
# A portfolio item's preview link (/preview/work/<token>, issue 131) too.
WORK_PREVIEW_MAX_AGE = BLOG_PREVIEW_MAX_AGE
# The PDF renderer opens a print page within seconds of being handed the link.
PROPOSAL_PRINT_MAX_AGE = 10 * 60
# The customer page (/p/<slug>): a right code opens a seven-day session for that proposal; five
# wrong ones from one IP block that IP for fifteen minutes, right code or not.
PROPOSAL_SESSION_MAX_AGE = 7 * 24 * 60 * 60
PROPOSAL_CODE_MAX_FAILURES = 5
PROPOSAL_CODE_BLOCK_SECONDS = 15 * 60

# Revision PDFs (#40): the worker (`manage.py pdf_worker`) hands the renderer the print page of a
# revision at PDF_PRINT_BASE_URL (web as seen from the compose network). The renderer is the
# project's own browserless container; without a token every PDF fails and the site still works.
PDF_RENDERER_URL = env("PDF_RENDERER_URL", "http://renderer:3000")
PDF_RENDERER_TOKEN = env("PDF_RENDERER_TOKEN")
PDF_PRINT_BASE_URL = env("PDF_PRINT_BASE_URL", "http://web:8000")
# browserless gives up on each step (load, print-ready wait) after this long.
PDF_RENDER_TIMEOUT_SECONDS = 60
# A job is tried this many times (failures wait 1, 2, ... minutes) before it stays failed.
PDF_JOB_MAX_ATTEMPTS = 3
# One render takes at most about 2 x timeout + 10s; a job running longer than this lost its worker.
PDF_JOB_STALE_SECONDS = 5 * 60

# GlitchTip error reports (issue 235, core/observability.py): the backend SDK starts only when
# SENTRY_DSN is set (compose passes SENTRY_DSN_BACKEND from .env); dev, CI and tests stay quiet.
# SENTRY_DSN_FRONTEND goes to the browser through the page shell (window.__PUBLIC__), never on
# /print/ pages.
SENTRY_DSN_FRONTEND = env("SENTRY_DSN_FRONTEND")

from core.observability import configure as _configure_error_reports  # noqa: E402

_configure_error_reports()
