"""MCP tools for clients and proposal drafts (services.proposals): thin shells."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from sandcorp_kit.mcp.registry import ToolContext, tool

from mcpserver.tools import READ, SEE_SCHEMA, WRITE, NoInput, SlugInput, ToolResult, many, one
from services import pdf, proposals


class ClientCodeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_code: str | None = Field(
        default=None, description="Only this client's; see list_clients."
    )


class UpdateClientInput(proposals.ClientPatch):
    code: str = Field(description="Which client; the code itself cannot change.")


class UpdateProposalInput(proposals.ProposalPatch):
    slug: str = Field(description="Which proposal; see list_proposals.")


class DuplicateInput(SlugInput):
    client_code: str | None = Field(default=None, description="Copy to this client; default same.")


class ReplaceDocumentInput(SlugInput):
    document: dict[str, object] = Field(description="The whole block document ({tabs: [...]}).")


class BlockIdInput(SlugInput):
    block_id: str = Field(description="The block's id inside the proposal document.")


class ReplaceBlockInput(BlockIdInput):
    block: dict[str, object] = Field(description="The new block; without an id it keeps block_id.")


class InsertBlockInput(SlugInput):
    tab_id: str
    block: dict[str, object]
    after_block_id: str | None = Field(default=None, description="Omit to insert at the tab start.")


class AddTabInput(SlugInput):
    title: str
    tab_id: str | None = Field(default=None, description="Generated when omitted.")


class TabIdInput(SlugInput):
    tab_id: str


class RenameTabInput(TabIdInput):
    title: str


class ReorderTabsInput(SlugInput):
    tab_ids: list[str] = Field(description="Every tab id exactly once, in the new order.")


NOT_SAVED = " An invalid input is not saved; the error lists block paths. " + SEE_SCHEMA
READ_GUIDE = " Before writing a proposal, read proposal_guide."

PROPOSAL_GUIDE = Path(__file__).with_name("proposal_guide.md").read_text(encoding="utf-8")


class SkeletonBlock(BaseModel):
    type: str
    purpose: str


class SkeletonTab(BaseModel):
    tab_id: str
    title: str
    blocks: list[SkeletonBlock]


class ProposalGuide(BaseModel):
    guide: str
    skeleton: list[SkeletonTab]


def _blocks(*pairs: tuple[str, str]) -> list[SkeletonBlock]:
    return [SkeletonBlock(type=block_type, purpose=purpose) for block_type, purpose in pairs]


# The recommended order of blocks in the two default tabs. Types must be block types (tested).
PROPOSAL_SKELETON: list[SkeletonTab] = [
    SkeletonTab(
        tab_id="estimate",
        title="견적 제안",
        blocks=_blocks(
            ("cover", "표지: recipient는 담당자 실명·직함"),
            ("kpi", "견적 개요 3칸: 총액, 기간, 납품·처리 방식"),
            ("markdown", "머리말 한 문단; 요청문이 있으면 「이렇게 이해했습니다」와 핵심 요구"),
            ("callout", "kind warning: 제안을 가르는 제약 조건(보안·데이터·법규), 있을 때만"),
            ("table", "견적 금액: unit에 단위·부가세, 제안안 열은 highlight_column"),
            ("markdown", "총액 요약 한 문단: 구성식 A + B + C = 총액"),
            ("markdown", "운영비: 월 비용과 전제"),
            ("markdown", "비교용 비용: 참고안·기성 서비스, 확정 견적이 아님을 밝힘"),
            ("details", "비교용 비용의 요금 출처·계산식"),
            ("table", "납품 범위: 번호 붙은 제목"),
            ("gallery", "설명용 시안: 시스템 구성도(caption에 「설명용 시안 — 실제 화면 아님」)"),
            ("gallery", "설명용 시안: 핵심 화면 설계, 필요할 때만"),
            ("callout", "kind condition: 적용 조건, 산정 기준과 바뀌면 하는 일"),
            ("markdown", "근거 섹션 머리: 실제로 있는 시험·화면만"),
            ("audio-compare", "근거: 원본과 결과를 들어 비교, 자료가 있을 때만"),
            ("gallery", "근거: 화면, 자료가 있을 때만"),
            ("video", "근거: 시연 영상, 자료가 있을 때만"),
            ("details", "근거: 시험 조건·기록, 결론은 본문에 한두 문장"),
            ("table", "개발비 내역"),
            ("table", "개발 일정"),
            ("gallery", "설명용 시안: 일정 도식, 숫자는 위 표와 같게"),
            ("table", "사전시험 비용: 시험 후 종료 / 본개발 진행 때의 포함 관계"),
            ("table", "선택 항목: 신청하지 않아도 기본 시스템을 쓸 수 있음"),
            ("markdown", "비교 자료: 유사 사례·공개 예산과 출처"),
            ("table", "비교 자료 표"),
            ("markdown", "개발사 소개 한 문단"),
            ("cta", "사례 탭으로 가기 (target kind tab, tab_id company)"),
        ),
    ),
    SkeletonTab(
        tab_id="company",
        title="회사소개·수행사례",
        blocks=_blocks(
            ("markdown", "회사 소개 (create_proposal이 사이트 프로필에서 복사해 둠)"),
            ("markdown", "사례마다: 이탤릭 한 줄 맥락 → 한 일 → 「이번 개발과의 관련성」"),
            ("callout", "kind info: 팀 작업과 섞인 담당 범위, 필요할 때만"),
            ("gallery", "사례 화면: caption에 보이는 것, 실데이터 여부"),
            ("video", "사례 영상: caption에 길이·제작 방식"),
            ("details", "사례의 설계 자료·기록"),
            ("steps", "진행 방식"),
            ("case-ref", "수행사례 카드: highlight에 이번 제안과 이어지는 한 문장"),
            ("cta", "견적서로 돌아가기 (target kind tab, tab_id estimate)"),
        ),
    ),
]


@tool(
    name="proposal_guide",
    title="Proposal writing guide",
    scope=READ,
    args=NoInput,
    read_only=True,
    description=(
        "Read this first, before writing or rewriting a proposal. Returns `guide` (Korean "
        "markdown: "
        "what to check first, the estimate and case tab structure, number sourcing, caveats, tone, "
        "the pre-publish checklist) and `skeleton` (the recommended block order of each tab as "
        "{type, purpose}). Then call block_schema for the fields of each block."
    ),
)
def proposal_guide(ctx: ToolContext, args: NoInput) -> ToolResult:
    return ProposalGuide(guide=PROPOSAL_GUIDE, skeleton=PROPOSAL_SKELETON).model_dump(mode="json")


@tool(
    name="list_clients",
    title="List clients",
    scope=READ,
    args=NoInput,
    read_only=True,
    description="Every client: code, name, contact title, memo.",
)
def list_clients(ctx: ToolContext, args: NoInput) -> ToolResult:
    return many(proposals.list_clients)


@tool(
    name="create_client",
    title="Create a client",
    scope=WRITE,
    args=proposals.NewClient,
    description=(
        "Add a customer to write proposals for. code is 2-6 uppercase letters and unique (it shows "
        "in document numbers)."
    ),
)
def create_client(ctx: ToolContext, args: proposals.NewClient) -> ToolResult:
    return one(lambda: proposals.create_client(args))


@tool(
    name="update_client",
    title="Update a client",
    scope=WRITE,
    args=UpdateClientInput,
    description=(
        "Change a client by code. Only the fields you send change; the code never changes."
    ),
)
def update_client(ctx: ToolContext, args: UpdateClientInput) -> ToolResult:
    patch = proposals.ClientPatch.model_validate(
        args.model_dump(exclude={"code"}, exclude_unset=True)
    )
    return one(lambda: proposals.update_client(args.code, patch))


@tool(
    name="list_proposals",
    title="List proposals",
    scope=READ,
    args=ClientCodeInput,
    read_only=True,
    description=(
        "Proposals newest first (no documents): slug, client, title, dates, status "
        "(draft/published/revoked). Optionally one client's."
    ),
)
def list_proposals(ctx: ToolContext, args: ClientCodeInput) -> ToolResult:
    return many(lambda: proposals.list_proposals(args.client_code))


@tool(
    name="get_proposal",
    title="Get a proposal",
    scope=READ,
    args=SlugInput,
    read_only=True,
    description=(
        "One proposal with its working document (block document with tabs and block ids)."
    ),
)
def get_proposal(ctx: ToolContext, args: SlugInput) -> ToolResult:
    return one(lambda: proposals.get_proposal(args.slug))


@tool(
    name="create_proposal",
    title="Create a proposal draft",
    scope=WRITE,
    args=proposals.NewProposal,
    description=(
        "New draft for a client. Without `document` it starts with the tabs 견적 제안 and "
        "회사소개·수행사례. Not visible to the customer until publish." + READ_GUIDE + NOT_SAVED
    ),
)
def create_proposal(ctx: ToolContext, args: proposals.NewProposal) -> ToolResult:
    return one(lambda: proposals.create_proposal(args))


@tool(
    name="duplicate_proposal",
    title="Duplicate a proposal",
    scope=WRITE,
    args=DuplicateInput,
    description=(
        "Copy a proposal's working document into a new draft (a new slug), optionally for another "
        "client. Also the way to revise a revoked proposal."
    ),
)
def duplicate_proposal(ctx: ToolContext, args: DuplicateInput) -> ToolResult:
    return one(lambda: proposals.duplicate_proposal(args.slug, args.client_code))


@tool(
    name="update_proposal",
    title="Update proposal details",
    scope=WRITE,
    args=UpdateProposalInput,
    description=(
        "Change title, subtitle, quote_date, valid_until (null clears it) or platform_mode (외주 "
        "플랫폼 제출용: hides our company name, contacts and sandcorp addresses) by slug; the "
        "document has its own tools. Only the fields you send change."
    ),
)
def update_proposal(ctx: ToolContext, args: UpdateProposalInput) -> ToolResult:
    patch = proposals.ProposalPatch.model_validate(
        args.model_dump(exclude={"slug"}, exclude_unset=True)
    )
    return one(lambda: proposals.update_proposal(args.slug, patch))


@tool(
    name="replace_document",
    title="Replace the whole document",
    scope=WRITE,
    args=ReplaceDocumentInput,
    description=(
        "Replace a proposal's entire block document (all tabs). Prefer replace_block for small "
        "edits." + READ_GUIDE + NOT_SAVED
    ),
)
def replace_document(ctx: ToolContext, args: ReplaceDocumentInput) -> ToolResult:
    return one(lambda: proposals.replace_document(args.slug, args.document))


@tool(
    name="replace_block",
    title="Replace one block",
    scope=WRITE,
    args=ReplaceBlockInput,
    description=("Swap one block in place by its id (same position)." + READ_GUIDE + NOT_SAVED),
)
def replace_block(ctx: ToolContext, args: ReplaceBlockInput) -> ToolResult:
    return one(lambda: proposals.replace_block(args.slug, args.block_id, args.block))


@tool(
    name="insert_block",
    title="Insert a block",
    scope=WRITE,
    args=InsertBlockInput,
    description=(
        "Add a block to a tab: at its start, or right after after_block_id. The block needs a "
        "unique id." + READ_GUIDE + NOT_SAVED
    ),
)
def insert_block(ctx: ToolContext, args: InsertBlockInput) -> ToolResult:
    return one(
        lambda: proposals.insert_block(args.slug, args.tab_id, args.block, args.after_block_id)
    )


@tool(
    name="delete_block",
    title="Delete a block",
    scope=WRITE,
    args=BlockIdInput,
    destructive=True,
    description=("Remove a block by id."),
)
def delete_block(ctx: ToolContext, args: BlockIdInput) -> ToolResult:
    return one(lambda: proposals.delete_block(args.slug, args.block_id))


@tool(
    name="add_tab",
    title="Add a tab",
    scope=WRITE,
    args=AddTabInput,
    description=("Append an empty tab to the proposal; its id is generated unless given."),
)
def add_tab(ctx: ToolContext, args: AddTabInput) -> ToolResult:
    return one(lambda: proposals.add_tab(args.slug, args.title, args.tab_id))


@tool(
    name="delete_tab",
    title="Delete a tab",
    scope=WRITE,
    args=TabIdInput,
    destructive=True,
    description=("Remove a tab and its blocks (the last tab cannot go)."),
)
def delete_tab(ctx: ToolContext, args: TabIdInput) -> ToolResult:
    return one(lambda: proposals.delete_tab(args.slug, args.tab_id))


@tool(
    name="rename_tab",
    title="Rename a tab",
    scope=WRITE,
    args=RenameTabInput,
    description="Change a tab's title.",
)
def rename_tab(ctx: ToolContext, args: RenameTabInput) -> ToolResult:
    return one(lambda: proposals.rename_tab(args.slug, args.tab_id, args.title))


@tool(
    name="reorder_tabs",
    title="Reorder tabs",
    scope=WRITE,
    args=ReorderTabsInput,
    description=("Set the tab order: every tab id exactly once."),
)
def reorder_tabs(ctx: ToolContext, args: ReorderTabsInput) -> ToolResult:
    return one(lambda: proposals.reorder_tabs(args.slug, args.tab_ids))


@tool(
    name="issue_preview_url",
    title="Preview link",
    scope=READ,
    args=SlugInput,
    read_only=True,
    description=(
        "A temporary link (path on the site) showing the working draft as the customer will see "
        "it, drafts included. Open it before publish. Proposals only; for a portfolio item use "
        "issue_work_preview_url."
    ),
)
def issue_preview_url(ctx: ToolContext, args: SlugInput) -> ToolResult:
    return one(lambda: proposals.issue_preview_url(args.slug))


class ExportPdfInput(SlugInput):
    platform_mode: bool | None = Field(
        default=None,
        description="Override the proposal's platform_mode for this PDF only (the setting is not "
        "changed); omit to use the proposal's own.",
    )


@tool(
    name="export_proposal_pdf",
    title="Export a proposal as PDF",
    scope=WRITE,
    args=ExportPdfInput,
    description=(
        "Render the proposal's current working document (draft or published) as an A4 PDF now and "
        "return a 10-minute download url with expires_at. With platform_mode (외주 플랫폼 제출용, "
        "위시켓·크몽) the PDF has no company name, contacts or sandcorp addresses from the server; "
        "`leaks` lists text in the document that still names us or carries an email / phone number "
        "— fix those blocks until it is empty. Takes up to about a minute."
    ),
)
def export_proposal_pdf(ctx: ToolContext, args: ExportPdfInput) -> ToolResult:
    return one(lambda: pdf.export_draft(args.slug, args.platform_mode))
