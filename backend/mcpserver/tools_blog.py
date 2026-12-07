"""MCP tools for the blog 「기록」 (services.blog): thin shells, one service call each."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from sandcorp_kit.mcp.registry import ToolContext, tool

from mcpserver.tools import READ, SEE_SCHEMA, WRITE, NoInput, ToolResult, _failure, many, one
from mcpserver.tools_proposals import SkeletonBlock, SkeletonTab
from services import blog
from services.errors import ServiceError

NOT_SAVED = " An invalid input is not saved; the error lists block paths. " + SEE_SCHEMA
MEDIA = (
    " gallery/video blocks and cover_media_id take a media_id from list_media (a finished, "
    "public upload; posts are public pages)."
)


READ_GUIDE = " Before writing or rewriting a post, read blog_guide."

BLOG_GUIDE = Path(__file__).with_name("blog_guide.md").read_text(encoding="utf-8")


class BlogGuide(BaseModel):
    guide: str
    skeleton: list[SkeletonTab]


# The recommended block order of a post's one tab. Types must be block types (tested).
BLOG_SKELETON: list[SkeletonTab] = [
    SkeletonTab(
        tab_id="main",
        title="본문",
        blocks=[
            SkeletonBlock(type=block_type, purpose=purpose)
            for block_type, purpose in (
                ("cover", "표지: 첫 블록"),
                ("markdown", "「왜 만들었나」 (level 2): 무엇을, 왜(제약)"),
                ("gallery", "시연: 본문 앞쪽, 호출 → 결과를 짝으로"),
                ("steps", "구조 (layout horizontal)"),
                ("table", "기능 목록"),
                ("callout", "원칙과 경고"),
                ("markdown", "「부딪힌 문제와 해결」: ### 소제목마다 증상 → 원인 → 해결"),
                ("markdown", "남은 한계"),
            )
        ],
    ),
]


class ListPostsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    published_only: bool = Field(default=False, description="true leaves drafts out.")
    limit: int | None = Field(default=None, ge=1, description="At most this many.")
    tag: str = Field(default="", description="Only posts with this tag.")


class PostSlugInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str = Field(description="The post's address (/blog/<slug>); see list_posts.")


class CreatePostInput(blog.NewPost):
    pass


class UpdatePostInput(blog.PostPatch):
    slug: str = Field(description="Which post; the slug itself cannot change.")


class PostBlockIdInput(PostSlugInput):
    block_id: str = Field(description="The block's id inside the post's document.")


class ReplacePostBlockInput(PostBlockIdInput):
    block: dict[str, object] = Field(description="The new block; without an id it keeps block_id.")


class InsertPostBlockInput(PostSlugInput):
    block: dict[str, object]
    tab_id: str | None = Field(default=None, description="Omit for the first tab ('main').")
    after_block_id: str | None = Field(default=None, description="Omit to insert at the tab start.")


@tool(
    name="blog_guide",
    title="Blog writing guide",
    scope=READ,
    args=NoInput,
    read_only=True,
    description=(
        "Read this first, before writing or rewriting a blog post. Returns `guide` (Korean "
        "markdown: "
        "what to write, what must never be published, structure and blocks, images, publishing) "
        "and "
        "`skeleton` (the recommended block order of the post's tab as {type, purpose}). Then call "
        "block_schema for the fields of each block."
    ),
)
def blog_guide(ctx: ToolContext, args: NoInput) -> ToolResult:
    return BlogGuide(guide=BLOG_GUIDE, skeleton=BLOG_SKELETON).model_dump(mode="json")


@tool(
    name="list_posts",
    title="List blog posts",
    scope=READ,
    args=ListPostsInput,
    read_only=True,
    description=(
        "Blog posts (/blog), drafts first then newest publication first. No bodies; use get_post."
    ),
)
def list_posts(ctx: ToolContext, args: ListPostsInput) -> ToolResult:
    return many(lambda: blog.list_posts(args.published_only, args.limit, args.tag))


@tool(
    name="get_post",
    title="Get a blog post",
    scope=READ,
    args=PostSlugInput,
    read_only=True,
    description=("One blog post with its body (block document), draft or published."),
)
def get_post(ctx: ToolContext, args: PostSlugInput) -> ToolResult:
    return one(lambda: blog.get_post(args.slug, published_only=False))


@tool(
    name="create_post",
    title="Create a blog post",
    scope=WRITE,
    args=CreatePostInput,
    description=(
        "Start a blog post as a draft (not public until publish_post). Omit slug to make one from "
        "the title. body is a block document (default: one empty tab 'main')."
        + MEDIA
        + READ_GUIDE
        + NOT_SAVED
    ),
)
def create_post(ctx: ToolContext, args: CreatePostInput) -> ToolResult:
    return one(lambda: blog.create_post(args), args.cover_media_id)


@tool(
    name="update_post",
    title="Update a blog post",
    scope=WRITE,
    args=UpdatePostInput,
    description=(
        "Change a post by slug. Only the fields you send change; body replaces the whole block "
        "document, cover_media_id null removes the cover. A published post changes live."
        + MEDIA
        + READ_GUIDE
        + NOT_SAVED
    ),
)
def update_post(ctx: ToolContext, args: UpdatePostInput) -> ToolResult:
    patch = blog.PostPatch.model_validate(args.model_dump(exclude={"slug"}, exclude_unset=True))
    return one(lambda: blog.update_post(args.slug, patch), patch.cover_media_id)


@tool(
    name="replace_post_block",
    title="Replace a block of a blog post",
    scope=WRITE,
    args=ReplacePostBlockInput,
    description=(
        "Swap one block of a post by block_id (same position); the rest is untouched."
        + READ_GUIDE
        + NOT_SAVED
    ),
)
def replace_post_block(ctx: ToolContext, args: ReplacePostBlockInput) -> ToolResult:
    return one(lambda: blog.replace_block(args.slug, args.block_id, args.block))


@tool(
    name="insert_post_block",
    title="Insert a block into a blog post",
    scope=WRITE,
    args=InsertPostBlockInput,
    description=(
        "Add a block at the start of a tab (default the first) or right after after_block_id."
        + MEDIA
        + READ_GUIDE
        + NOT_SAVED
    ),
)
def insert_post_block(ctx: ToolContext, args: InsertPostBlockInput) -> ToolResult:
    return one(lambda: blog.insert_block(args.slug, args.block, args.tab_id, args.after_block_id))


@tool(
    name="delete_post_block",
    title="Delete a block of a blog post",
    scope=WRITE,
    args=PostBlockIdInput,
    description=("Remove one block of a post by block_id."),
)
def delete_post_block(ctx: ToolContext, args: PostBlockIdInput) -> ToolResult:
    return one(lambda: blog.delete_block(args.slug, args.block_id))


@tool(
    name="issue_post_preview_url",
    title="Blog post preview link",
    scope=READ,
    args=PostSlugInput,
    read_only=True,
    description=(
        "A temporary link (path on the site, /preview/blog/...) showing the post, drafts included, "
        "as /blog/<slug> will. Not indexed, not counted as a visit; it expires (see expires_at). "
        "Show a draft through it before publish_post."
    ),
)
def issue_post_preview_url(ctx: ToolContext, args: PostSlugInput) -> ToolResult:
    return one(lambda: blog.issue_preview_url(args.slug))


@tool(
    name="publish_post",
    title="Publish a blog post",
    scope=WRITE,
    args=PostSlugInput,
    description=(
        "Show the post at /blog/<slug>, in the blog list, sitemap and /blog/feed.xml. The first "
        "publication sets published_at; publishing again later keeps it."
    ),
)
def publish_post(ctx: ToolContext, args: PostSlugInput) -> ToolResult:
    return one(lambda: blog.publish_post(args.slug))


@tool(
    name="unpublish_post",
    title="Unpublish a blog post",
    scope=WRITE,
    args=PostSlugInput,
    description=(
        "Turn a published post back into a draft: it leaves /blog, the sitemap and the feed at "
        "once. "
        "published_at is kept."
    ),
)
def unpublish_post(ctx: ToolContext, args: PostSlugInput) -> ToolResult:
    return one(lambda: blog.unpublish_post(args.slug))


@tool(
    name="delete_post",
    title="Delete a blog post",
    scope=WRITE,
    args=PostSlugInput,
    destructive=True,
    description=(
        "Delete a post for good (draft or published). Cannot be undone; unpublish_post hides one "
        "instead."
    ),
)
def delete_post(ctx: ToolContext, args: PostSlugInput) -> ToolResult:
    try:
        blog.delete_post(args.slug)
    except ServiceError as exc:
        raise _failure(exc) from exc
    return {"deleted": args.slug}
