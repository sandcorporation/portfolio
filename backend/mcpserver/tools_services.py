"""MCP tools for the outsourced-work services (/services/<slug> and the home cards,
services.offerings, issue 215): one service call each. No delete: hide the card instead."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from sandcorp_kit.mcp.registry import ToolContext, tool

from content.models import Inquiry
from mcpserver.tools import READ, WRITE, NoInput, ToolResult, many, one
from services import offerings

READ_GUIDE = " Before writing or rewriting a service, read service_guide."

SERVICE_GUIDE = Path(__file__).with_name("service_guide.md").read_text(encoding="utf-8")


class ServiceGuide(BaseModel):
    guide: str
    inquiry_kinds: list[str]


class ServiceSlugInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str = Field(description="The service's address (/services/<slug>); see list_services.")


class CreateServiceInput(offerings.NewService):
    pass


class UpdateServiceInput(offerings.ServicePatch):
    slug: str = Field(description="Which service; the slug itself cannot change.")


@tool(
    name="service_guide",
    title="Service page writing guide",
    scope=READ,
    args=NoInput,
    read_only=True,
    description=(
        "Read this first, before writing or rewriting a service page or card. Returns `guide` "
        "(Korean markdown: the page's sections and how many lines each, what a case may say, price "
        "wording, publishing) and `inquiry_kinds` (the values inquiry_kind accepts)."
    ),
)
def service_guide(ctx: ToolContext, args: NoInput) -> ToolResult:
    return ServiceGuide(guide=SERVICE_GUIDE, inquiry_kinds=list(Inquiry.Kind.values)).model_dump(
        mode="json"
    )


@tool(
    name="list_services",
    title="List services",
    scope=READ,
    args=NoInput,
    read_only=True,
    description=(
        "Every service in home card order (position, smaller first), hidden and unpublished ones "
        "included, with has_page (the page answers) and url (where the card links)."
    ),
)
def list_services(ctx: ToolContext, args: NoInput) -> ToolResult:
    return many(offerings.list_services)


@tool(
    name="get_service",
    title="Get a service",
    scope=READ,
    args=ServiceSlugInput,
    read_only=True,
    description=(
        "One service with all its page fields, including the cover, card and figure (media id, "
        "alt, "
        "caption and the url they are drawn from)."
    ),
)
def get_service(ctx: ToolContext, args: ServiceSlugInput) -> ToolResult:
    return one(lambda: offerings.get_service(args.slug))


@tool(
    name="create_service",
    title="Create a service",
    scope=WRITE,
    args=CreateServiceInput,
    description=(
        "Add a service, hidden (no home card) and unpublished (no page). Show its card with "
        "update_service is_visible, open its page with publish_service. cover_media_id, "
        "card_media_id and figure_media_id (finished public images) may be given at once."
        + READ_GUIDE
    ),
)
def create_service(ctx: ToolContext, args: CreateServiceInput) -> ToolResult:
    return one(lambda: offerings.create_service(args), args.cover_media_id)


@tool(
    name="update_service",
    title="Update a service",
    scope=WRITE,
    args=UpdateServiceInput,
    description=(
        "Change a service by slug. Only the fields you send change; a list replaces the whole "
        "list. "
        "is_visible shows or hides the home card, position orders the cards (smaller first). A "
        "published page changes live. Images: cover_media_id (under the title, link preview), "
        "card_media_id (the home card's 2:1 thumbnail, 1200x600, shown whole) and figure_media_id "
        "(between 02 What and 03 Process, needs figure_alt) take a finished public image from "
        "start_upload/complete_upload; null removes." + READ_GUIDE
    ),
)
def update_service(ctx: ToolContext, args: UpdateServiceInput) -> ToolResult:
    patch = offerings.ServicePatch.model_validate(
        args.model_dump(exclude={"slug"}, exclude_unset=True)
    )
    return one(lambda: offerings.update_service(args.slug, patch), patch.cover_media_id)


@tool(
    name="issue_service_preview_url",
    title="Service page preview link",
    scope=READ,
    args=ServiceSlugInput,
    read_only=True,
    description=(
        "A temporary link (path on the site, /preview/services/...) showing the page, published or "
        "not, as /services/<slug> will. Not indexed, not counted as a visit; it expires (see "
        "expires_at). Needs a lead. Show the page through it before publish_service."
    ),
)
def issue_service_preview_url(ctx: ToolContext, args: ServiceSlugInput) -> ToolResult:
    return one(lambda: offerings.issue_preview_url(args.slug))


@tool(
    name="publish_service",
    title="Publish a service page",
    scope=WRITE,
    args=ServiceSlugInput,
    description=(
        "Open /services/<slug>, add it to the sitemap and point the home card at it. Refused while "
        "lead, audience, deliverables, steps or contact is empty."
    ),
)
def publish_service(ctx: ToolContext, args: ServiceSlugInput) -> ToolResult:
    return one(lambda: offerings.publish_service(args.slug))


@tool(
    name="unpublish_service",
    title="Unpublish a service page",
    scope=WRITE,
    args=ServiceSlugInput,
    description=(
        "Close /services/<slug> at once (404, out of the sitemap); the home card, if shown, goes "
        "back to opening the inquiry form."
    ),
)
def unpublish_service(ctx: ToolContext, args: ServiceSlugInput) -> ToolResult:
    return one(lambda: offerings.unpublish_service(args.slug))
