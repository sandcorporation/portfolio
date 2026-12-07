from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from sandcorp_kit.core import views as kit_core_views
from sandcorp_kit.mcp.http import mcp_urls

from core import github_readme, shell
from core.api import api
from oauth import admin_login as oauth_login
from oauth.auth import protected_resource_metadata

# No password form: the admin login page is the sandcorp-auth start (issue #29).
admin.site.login = oauth_login.admin_login  # type: ignore[method-assign]

urlpatterns = [
    # sandcorp-kit liveness only. No `/readyz`: it reads the kit's worker heartbeat, which this
    # site's worker never writes, so it would answer 503 in production. Gatus, compose and
    # Jenkins keep `/api/health`.
    path("healthz", kit_core_views.healthz, name="kit-healthz"),
    # sandcorp-auth login for the admin (before admin.site.urls, whose catch-all would 404 them).
    path(f"{settings.ADMIN_PATH}oauth/login/", oauth_login.start, name="admin_oauth_start"),
    path(
        f"{settings.ADMIN_PATH}oauth/callback/", oauth_login.callback, name="admin_oauth_callback"
    ),
    path(settings.ADMIN_PATH, admin.site.urls),
    path("api/", api.urls),
    # Remote MCP (resource server for sandcorp-auth). RFC 9728 clients may also ask the
    # path-suffixed metadata URL for the /mcp resource, so both answer the same document.
    path("", include(mcp_urls())),  # `/mcp`: the kit's Streamable HTTP endpoint
    path(".well-known/oauth-protected-resource", protected_resource_metadata),
    path(".well-known/oauth-protected-resource/mcp", protected_resource_metadata),
    # HTML shell routes: Django fills per-route meta, React takes over in the browser.
    path("", shell.home, name="home"),
    path("services", shell.services_hub, name="services_hub"),
    path("services/<slug:slug>", shell.service, name="service"),
    path("privacy", shell.privacy, name="privacy"),
    path("work", shell.work_hub, name="work_hub"),
    path("work/<slug:slug>", shell.work, name="work"),
    path("og/<str:kind>/<slug:slug>.png", shell.og_card_image, name="og_card"),
    path("github/readme/personal.md", github_readme.personal, name="github_readme_personal"),
    path("github/readme/org.md", github_readme.org, name="github_readme_org"),
    path("robots.txt", shell.robots_txt),
    path("sitemap.xml", shell.sitemap_xml),
    path("blog/feed.xml", shell.blog_feed, name="blog_feed"),
    path("blog", shell.blog_index, name="blog_index"),
    path("blog/<slug:slug>", shell.blog_post, name="blog_post"),
    path("tips", shell.tips_index, name="tips_index"),
    path("tips/<slug:slug>", shell.tip, name="tip"),
    path("p/<slug:slug>", shell.proposal, name="proposal"),
    path("p/<slug:slug>/lock", shell.proposal_lock, name="proposal_lock"),
    path("p/<slug:slug>/media/<int:media_id>", shell.proposal_media, name="proposal_media"),
    path("p/<slug:slug>/tab", shell.proposal_tab, name="proposal_tab"),
    path("p/<slug:slug>/pdf", shell.proposal_pdf, name="proposal_pdf"),
    path("preview/blog/<str:token>", shell.blog_preview, name="blog_preview"),
    path("preview/tips/<str:token>", shell.tip_preview, name="tip_preview"),
    path("preview/services/<str:token>", shell.service_preview, name="service_preview"),
    path("preview/work/<str:token>", shell.work_preview, name="work_preview"),
    path("preview/<str:token>", shell.proposal_preview, name="proposal_preview"),
    path(
        "preview/<str:token>/media/<int:media_id>",
        shell.proposal_preview_media,
        name="proposal_preview_media",
    ),
    path("print/draft/<str:token>", shell.proposal_draft_print, name="proposal_draft_print"),
    path(
        "print/draft/<str:token>/media/<int:media_id>",
        shell.proposal_draft_print_media,
        name="proposal_draft_print_media",
    ),
    path("print/<str:token>", shell.proposal_print, name="proposal_print"),
    path(
        "print/<str:token>/media/<int:media_id>",
        shell.proposal_print_media,
        name="proposal_print_media",
    ),
]

handler404 = "core.errors.not_found"
handler500 = "core.errors.server_error"
