"""MCP tools: thin shells over `services/`. A tool validates its input and shapes its output.

Add a tool with the kit's `@tool(name=, scope=, args=InputModel, read_only=, destructive=, title=,
description=)` on a function `(ctx: ToolContext, args: InputModel) -> dict[str, JSON]`
(`read_only=False` for tools that write; their body must go through `services/`, the kit refuses a
handler that saves a model itself). The input model (Pydantic, `extra="forbid"`) becomes the tool's
`inputSchema`; raise `ToolError` (or a kit error) for a failure the caller should read: it becomes
an `isError` result, not a protocol error. Every tool runs behind the kit's bearer check and its
scope check (`portfolio.read` / `portfolio.write`, the `admin` token scope maps to both), so
`ctx.access` is the verified token. The module `mcp_tools.py` imports every tool module; the kit
loads tools only from there.
"""

from collections.abc import Callable, Sequence

from pydantic import BaseModel, ConfigDict, Field
from sandcorp_kit.core.errors import KitError
from sandcorp_kit.mcp.registry import ToolContext, tool

from content.models import Media
from documents.validation import BLOCK_TYPES, JSON
from mcpserver.errors import ToolError, to_kit_error
from services import blocks, portfolio, profile
from services.errors import ServiceError
from services.media import cover_size_warning

type ToolResult = dict[str, JSON]

READ = "portfolio.read"
WRITE = "portfolio.write"

__all__ = ["ToolError", "ToolResult", "tool"]


class NoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BlockSchemaInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str | None = Field(
        default=None,
        description="Block type to describe; omit to list every type. One of: "
        + ", ".join(sorted(BLOCK_TYPES)),
    )


@tool(
    name="whoami",
    title="Who am I",
    scope=READ,
    args=NoInput,
    read_only=True,
    description=(
        "The identity this connection acts as: the token's subject, client and scopes. Writing a "
        "proposal: proposal_guide (read it first) -> block_schema -> list_clients/create_client -> "
        "create_proposal -> replace_block/insert_block/add_tab -> issue_preview_url (look at it) "
        "-> "
        "publish (the access code is shown once; give it to the customer separately); for 외주 "
        "플랫폼(위시켓·크몽) submissions set platform_mode and get the PDF with "
        "export_proposal_pdf "
        "until its leaks are empty. Writing a blog "
        "post: blog_guide (read it first) -> block_schema -> create_post -> replace_post_block/"
        "insert_post_block (gallery/video take list_media ids) -> get_post (read it back) -> "
        "issue_post_preview_url (show the draft) -> publish_post. Writing a development tip: "
        "tip_guide (read it first) -> create_tip -> update_tip -> issue_tip_preview_url (show the "
        "draft) -> publish_tip. YouTube Shorts come in from the channel by themselves (every 30 "
        "minutes); only hide (is_visible), reorder (position) or link them with update_short. "
        "add_short only puts one up before the sync or brings back a deleted one. Writing a "
        "service "
        "page: service_guide (read it first) -> list_services -> create_service/update_service -> "
        "issue_service_preview_url (show it) -> publish_service; cards: update_service is_visible/"
        "position."
    ),
)
def whoami(ctx: ToolContext, args: NoInput) -> ToolResult:
    access = ctx.access
    assert access is not None  # the kit only reaches a tool with a verified token
    # `scopes` is what sandcorp-auth put in the token (`raw_scopes`), not the effective
    # `portfolio.*`.
    return {
        "sub": access.sub,
        "client_id": access.client_id,
        "scopes": list(sorted(access.raw_scopes)),
        "expires_at": access.exp,
    }


@tool(
    name="block_schema",
    title="Block schema",
    scope=READ,
    args=BlockSchemaInput,
    read_only=True,
    description=(
        "JSON Schema and a valid example for a block type of the block document (portfolio items "
        "and proposals are tabs of these blocks). Without `type`: every block type with a one-line "
        "description, plus the whole document schema."
    ),
)
def block_schema(ctx: ToolContext, args: BlockSchemaInput) -> ToolResult:
    if args.type is None:
        return {
            "block_types": [
                {"type": summary["type"], "description": summary["description"]}
                for summary in blocks.block_types()
            ],
            "document_schema": blocks.document_schema(),
        }
    try:
        found = blocks.block_schema(args.type)
    except blocks.UnknownBlockType as exc:
        known = ", ".join(sorted(BLOCK_TYPES))
        raise ToolError(f"unknown block type {exc.block_type!r}; known types: {known}") from exc
    return {
        "type": found["type"],
        "description": found["description"],
        "schema": found["schema"],
        "example": found["example"],
    }


# --- site content: profile and portfolio (same service functions as the /api/admin routes) ---

SEE_SCHEMA = "Document fields are block documents: call block_schema first."


def _failure(exc: ServiceError) -> KitError:
    """A refused write: nothing was saved. Block-path errors become one line each."""
    return to_kit_error(exc)


def one(call: Callable[[], BaseModel], cover_id: int | None = None) -> ToolResult:
    """Run a service call returning a model; a refusal becomes the tool's error.

    `cover_id`: the cover just saved; a too small or too square one adds `warnings` (#133)."""
    try:
        out: ToolResult = call().model_dump(mode="json")
    except ServiceError as exc:
        raise _failure(exc) from exc
    return with_cover_warning(out, cover_id)


def with_cover_warning(out: ToolResult, cover_id: int | None) -> ToolResult:
    """Add `warnings` to a saved result when the cover image is below the recommended size."""
    if cover_id is None:
        return out
    warning = cover_size_warning(Media.objects.filter(pk=cover_id).first())
    return {**out, "warnings": [warning]} if warning else out


def many(call: Callable[[], Sequence[BaseModel]]) -> ToolResult:
    """Like `one` for a list: `{"items": [...]}`."""
    try:
        return {"items": [row.model_dump(mode="json") for row in call()]}
    except ServiceError as exc:
        raise _failure(exc) from exc


class SlugInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str = Field(description="The item's address (/work/<slug>); see list_portfolio.")


class CreateInput(portfolio.NewItem):
    pass


class UpdateInput(portfolio.ItemPatch):
    slug: str = Field(
        description="Which item to change; to rename it send new_slug (old address redirects)."
    )


class ReorderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slugs: list[str] = Field(description="Every item's slug exactly once, in the new order.")


class VisibilityInput(SlugInput):
    is_public: bool = Field(description="true shows it on the home page, /work/<slug> and sitemap.")


@tool(
    name="get_profile",
    title="Get site profile",
    scope=READ,
    args=NoInput,
    read_only=True,
    description=(
        "The home page profile: tagline (the hero claim), contact fields, availability (the "
        "masthead's "
        '"새 프로젝트 받는 중" and its date), career_started_on and response_promise (the home '
        "evidence row), business_name / representative / business_number (the public footer, "
        "which also shows address) and the two block documents (company_intro, ceo_intro)."
    ),
)
def get_profile(ctx: ToolContext, args: NoInput) -> ToolResult:
    return profile.get_profile().model_dump(mode="json")


@tool(
    name="update_profile",
    title="Update site profile",
    scope=WRITE,
    args=profile.ProfilePatch,
    description=(
        'Change the home page profile now (live at /). Only the fields you send change; send "" to '
        "clear a text field. company_intro and ceo_intro replace the whole document. "
        + SEE_SCHEMA
        + " An invalid document is not saved; the error lists block paths."
    ),
)
def update_profile(ctx: ToolContext, args: profile.ProfilePatch) -> ToolResult:
    try:
        return profile.update_profile(args).model_dump(mode="json")
    except ServiceError as exc:
        raise _failure(exc) from exc


@tool(
    name="list_portfolio",
    title="List portfolio items",
    scope=READ,
    args=NoInput,
    read_only=True,
    description=(
        "Every portfolio item in display order, hidden ones included (is_public tells which are "
        "live). No bodies; use get_portfolio for one."
    ),
)
def list_portfolio(ctx: ToolContext, args: NoInput) -> ToolResult:
    return {"items": [item.model_dump(mode="json") for item in portfolio.list_summaries()]}


@tool(
    name="get_portfolio",
    title="Get a portfolio item",
    scope=READ,
    args=SlugInput,
    read_only=True,
    description=("One portfolio item with its body (block document), hidden or not."),
)
def get_portfolio(ctx: ToolContext, args: SlugInput) -> ToolResult:
    try:
        return portfolio.read_item(args.slug).model_dump(mode="json")
    except ServiceError as exc:
        raise _failure(exc) from exc


@tool(
    name="create_portfolio",
    title="Create a portfolio item",
    scope=WRITE,
    args=CreateInput,
    description=(
        "Add a portfolio item at the end of the list. It starts hidden: pass is_public=true or "
        "call "
        "set_portfolio_visibility to publish. body is a block document (default: one empty tab). "
        + SEE_SCHEMA
        + " cover_media_id must be a finished, public upload. An invalid input is not saved."
    ),
)
def create_portfolio(ctx: ToolContext, args: CreateInput) -> ToolResult:
    try:
        out = portfolio.create_item(args).model_dump(mode="json")
    except ServiceError as exc:
        raise _failure(exc) from exc
    return with_cover_warning(out, args.cover_media_id)


@tool(
    name="update_portfolio",
    title="Update a portfolio item",
    scope=WRITE,
    args=UpdateInput,
    description=(
        "Change an item by slug. Only the fields you send change; body replaces the whole block "
        "document, cover_media_id null removes the cover, new_slug changes the address "
        "(the old /work/<slug> keeps working as a 301 redirect). " + SEE_SCHEMA
    ),
)
def update_portfolio(ctx: ToolContext, args: UpdateInput) -> ToolResult:
    patch = portfolio.ItemPatch.model_validate(
        args.model_dump(exclude={"slug"}, exclude_unset=True)
    )
    try:
        out = portfolio.update_item(args.slug, patch).model_dump(mode="json")
    except ServiceError as exc:
        raise _failure(exc) from exc
    return with_cover_warning(out, patch.cover_media_id)


@tool(
    name="issue_work_preview_url",
    title="Portfolio item preview link",
    scope=READ,
    args=SlugInput,
    read_only=True,
    description=(
        "A temporary link (path on the site, /preview/work/...) showing a portfolio item, hidden "
        "ones included, as /work/<slug> will. Not indexed, not counted as a visit; it expires "
        "(see expires_at). Show the item through it before set_portfolio_visibility."
    ),
)
def issue_work_preview_url(ctx: ToolContext, args: SlugInput) -> ToolResult:
    return one(lambda: portfolio.issue_preview_url(args.slug))


@tool(
    name="reorder_portfolio",
    title="Reorder portfolio items",
    scope=WRITE,
    args=ReorderInput,
    description=(
        "Set the display order. Pass every slug (hidden ones too, see list_portfolio) exactly once."
    ),
)
def reorder_portfolio(ctx: ToolContext, args: ReorderInput) -> ToolResult:
    try:
        items = portfolio.reorder(args.slugs)
    except ServiceError as exc:
        raise _failure(exc) from exc
    return {"items": [item.model_dump(mode="json") for item in items]}


@tool(
    name="set_portfolio_visibility",
    title="Show or hide a portfolio item",
    scope=WRITE,
    args=VisibilityInput,
    description=(
        "Publish (is_public=true) or hide an item. Hidden items keep their data and disappear from "
        "the home page, /work/<slug> and the sitemap at once."
    ),
)
def set_portfolio_visibility(ctx: ToolContext, args: VisibilityInput) -> ToolResult:
    try:
        return portfolio.set_visibility(args.slug, args.is_public).model_dump(mode="json")
    except ServiceError as exc:
        raise _failure(exc) from exc
