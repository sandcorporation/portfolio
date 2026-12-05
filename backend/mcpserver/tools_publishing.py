"""MCP tools for publishing, PDFs, inquiries and view events (thin shells over services)."""

from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter
from sandcorp_kit.mcp.registry import ToolContext, tool

from documents.validation import JSON
from mcpserver.tools import READ, WRITE, SlugInput, ToolResult, _failure, many, one
from services import inquiries, pdf, proposal_events, publishing
from services.errors import ServiceError

CODE_NOTE = (
    " The access code is in this response only (never stored in readable form, never in "
    "revisions): give it to the customer separately, not inside the proposal."
)


CHOOSE_NOTE = (
    " Optional access_code: a code you choose for the customer (4-32 characters; letters in any "
    "language such as Korean, digits, hyphen, underscore, spaces; no same-character repeats, "
    "runs like 1234 or abcd, common values like password/0000/admin/test, or the proposal slug "
    "or client code). Leave it out to get a generated 8-character code."
)


class PublishInput(SlugInput):
    # A SecretStr so the kit's tool-call audit (`meta.args`) shows `**********`, not the code the
    # owner picked for the customer (issue 85).
    access_code: SecretStr | None = Field(
        default=None,
        description="Your own access code (4-32 characters); empty to generate one.",
    )

    def code(self) -> str | None:
        return None if self.access_code is None else self.access_code.get_secret_value()


class RevisionInput(SlugInput):
    number: int = Field(description="Revision number; see list_revisions.")


class PdfInput(SlugInput):
    number: int | None = Field(default=None, description="Revision number; default the latest.")


class ListInquiriesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unhandled_only: bool = False
    limit: int = Field(default=50, ge=1, le=500)


class InquiryIdInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inquiry_id: str = Field(description="The id from list_inquiries (a 26-character code).")


class EventsInput(SlugInput):
    limit: int = Field(default=200, ge=1, le=1000, description="The latest N events.")


@tool(
    name="publish",
    title="Publish a proposal",
    scope=WRITE,
    args=PublishInput,
    description=(
        "Freeze the working draft as the next revision (v1, v2, ...) and show it to the customer "
        "at "
        "/p/<slug> now; a PDF is made in the background. The first publication returns access_code "
        "once; later ones return null (the customer keeps theirs)." + CODE_NOTE + CHOOSE_NOTE
    ),
)
def publish(ctx: ToolContext, args: PublishInput) -> ToolResult:
    return one(lambda: publishing.publish(args.slug, args.code()))


@tool(
    name="reissue_access_code",
    title="Reissue the access code",
    scope=WRITE,
    args=PublishInput,
    destructive=True,
    description=(
        "Replace the customer's access code (the old one stops working). Use when it was lost or "
        "leaked." + CODE_NOTE + CHOOSE_NOTE
    ),
)
def reissue_access_code(ctx: ToolContext, args: PublishInput) -> ToolResult:
    return one(lambda: publishing.reissue_access_code(args.slug, args.code()))


@tool(
    name="revoke",
    title="Revoke a proposal",
    scope=WRITE,
    args=SlugInput,
    destructive=True,
    description=(
        "Take a published proposal back for good: its page answers as if it never existed. To "
        "revise it, duplicate_proposal and publish the copy."
    ),
)
def revoke(ctx: ToolContext, args: SlugInput) -> ToolResult:
    return one(lambda: publishing.revoke(args.slug))


@tool(
    name="list_revisions",
    title="List revisions",
    scope=READ,
    args=SlugInput,
    read_only=True,
    description=(
        "A proposal's published revisions, newest first (number, document number, dates)."
    ),
)
def list_revisions(ctx: ToolContext, args: SlugInput) -> ToolResult:
    return many(lambda: publishing.list_revisions(args.slug))


@tool(
    name="get_revision",
    title="Get a revision",
    scope=READ,
    args=RevisionInput,
    read_only=True,
    description=(
        "One published revision with its frozen document. Never includes the access code."
    ),
)
def get_revision(ctx: ToolContext, args: RevisionInput) -> ToolResult:
    return one(lambda: publishing.get_revision(args.slug, args.number))


@tool(
    name="pdf_status",
    title="PDF status",
    scope=READ,
    args=PdfInput,
    read_only=True,
    description=("State of a revision's PDF: pending, running, done or failed (with the error)."),
)
def pdf_status(ctx: ToolContext, args: PdfInput) -> ToolResult:
    return one(lambda: pdf.pdf_status(args.slug, args.number))


@tool(
    name="retry_pdf",
    title="Retry the PDF",
    scope=WRITE,
    args=PdfInput,
    description=(
        "Make a revision's PDF again from scratch (after a failure, or for a revision published "
        "before PDFs existed). A running job is refused. Check pdf_status afterwards."
    ),
)
def retry_pdf(ctx: ToolContext, args: PdfInput) -> ToolResult:
    return one(lambda: pdf.retry_revision(args.slug, args.number))


@tool(
    name="list_inquiries",
    title="List inquiries",
    scope=READ,
    args=ListInquiriesInput,
    read_only=True,
    description=(
        "Inquiries from visitors, newest first, with site and kind (문의/…). unhandled_only hides "
        "the ones already marked handled. Each row's contact details are opened from the sealed "
        "store, which is logged."
    ),
)
def list_inquiries(ctx: ToolContext, args: ListInquiriesInput) -> ToolResult:
    return many(
        lambda: inquiries.list_inquiries(
            ctx.principal, unhandled_only=args.unhandled_only, limit=args.limit
        )
    )


@tool(
    name="mark_inquiry_handled",
    title="Mark an inquiry handled",
    scope=WRITE,
    args=InquiryIdInput,
    description=(
        "Record that an inquiry was dealt with (idempotent: keeps the first handled time). "
        "The result shows masked values; the text itself is in list_inquiries."
    ),
)
def mark_inquiry_handled(ctx: ToolContext, args: InquiryIdInput) -> ToolResult:
    return one(lambda: inquiries.mark_handled(ctx.principal, args.inquiry_id))


@tool(
    name="list_proposal_events",
    title="Customer view events",
    scope=READ,
    args=EventsInput,
    read_only=True,
    description=(
        "What the customer did on a proposal, oldest first among the latest `limit`: first view, "
        "tab switches, PDF downloads, blocked attempts (with revision, time, IP)."
    ),
)
def list_proposal_events(ctx: ToolContext, args: EventsInput) -> ToolResult:
    try:
        rows = proposal_events.list_events(args.slug, args.limit)
    except ServiceError as exc:
        raise _failure(exc) from exc
    items: JSON = TypeAdapter(list[proposal_events.EventOut]).dump_python(rows, mode="json")
    return {"items": items}
