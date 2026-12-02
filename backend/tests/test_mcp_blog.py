"""Blog tools through /mcp (#74): registered, read-only marks, refusals as isError results."""

from typing import Any, cast

import pytest
from django.test import Client

from tests.site_auth import SiteAuth
from tests.test_mcp import McpClient
from tests.test_mcp_proposals import ok, refused

pytestmark = pytest.mark.django_db

type Data = dict[str, Any]  # Any: tool results are arbitrary JSON

BLOG_TOOLS = {
    "list_posts", "get_post", "create_post", "update_post", "replace_post_block",
    "insert_post_block", "delete_post_block", "publish_post", "unpublish_post", "delete_post",
    "blog_guide", "issue_post_preview_url",
}  # fmt: skip
READ_ONLY = {"list_posts", "get_post", "blog_guide", "issue_post_preview_url"}


@pytest.fixture
def mcp(client: Client, auth_server: SiteAuth) -> McpClient:
    return McpClient(client, auth_server)


def test_blog_tools_are_listed_and_only_readers_are_read_only(mcp: McpClient) -> None:
    listed = cast(Data, mcp.request("tools/list")["result"])
    by_name = {t["name"]: t for t in listed["tools"]}
    assert set(by_name) >= BLOG_TOOLS
    for name in BLOG_TOOLS:
        assert by_name[name]["annotations"]["readOnlyHint"] is (name in READ_ONLY), name
    assert "create_post" in by_name["whoami"]["description"]
    assert "block_schema" in by_name["create_post"]["description"]


def test_destructive_tools_flagged_blog_tip_short_media(mcp: McpClient) -> None:
    """Issue 87: deleting a post, tip, short or media file is marked `destructiveHint`; their
    other write tools (and the upload pair) are plain writes."""
    listed = cast(Data, mcp.request("tools/list")["result"])
    by_name = {t["name"]: t for t in listed["tools"]}
    flagged = {"delete_post", "delete_tip", "delete_short", "delete_media"}
    for name in flagged:
        assert by_name[name]["annotations"]["destructiveHint"] is True, name
        assert by_name[name]["annotations"]["readOnlyHint"] is False, name
    for name in (
        "create_post",
        "update_post",
        "unpublish_post",
        "delete_post_block",
        "publish_tip",
        "update_short",
        "start_upload",
        "complete_upload",
    ):
        assert by_name[name]["annotations"]["destructiveHint"] is False, name
        assert by_name[name]["annotations"]["readOnlyHint"] is False, name
    assert "confirm_token" not in str(by_name["delete_post"]["inputSchema"])


def test_write_publish_and_read_a_post(mcp: McpClient) -> None:
    post = ok(mcp, "create_post", {"title": "MCP로 쓴 글", "tags": ["mcp"]})
    slug = post["slug"]
    assert post["status"] == "draft"
    block = {"id": "a", "type": "markdown", "body": "x"}
    ok(mcp, "insert_post_block", {"slug": slug, "block": block})
    block = {"type": "markdown", "body": "y"}
    ok(mcp, "replace_post_block", {"slug": slug, "block_id": "a", "block": block})
    ok(mcp, "update_post", {"slug": slug, "summary": "요약"})
    live = ok(mcp, "publish_post", {"slug": slug})
    assert live["status"] == "published" and live["published_at"]

    listed = ok(mcp, "list_posts", {"published_only": True})["items"]
    assert [p["slug"] for p in listed] == [slug]
    got = ok(mcp, "get_post", {"slug": slug})
    assert got["summary"] == "요약"
    assert got["body"]["tabs"][0]["blocks"][0]["body"] == "y"

    ok(mcp, "unpublish_post", {"slug": slug})
    ok(mcp, "delete_post_block", {"slug": slug, "block_id": "a"})
    assert ok(mcp, "delete_post", {"slug": slug}) == {"deleted": slug}
    assert ok(mcp, "list_posts", {})["items"] == []


def test_a_draft_gets_a_preview_link_that_opens_it(mcp: McpClient, client: Client) -> None:
    slug = ok(mcp, "create_post", {"title": "미리 볼 초안"})["slug"]

    link = ok(mcp, "issue_post_preview_url", {"slug": slug})

    assert link["url"].startswith("/preview/blog/") and link["expires_at"]
    response = client.get(link["url"])
    assert response.status_code == 200
    assert "미리 볼 초안" in response.content.decode()
    assert refused(mcp, "issue_post_preview_url", {"slug": "nope"})


def test_refusals_become_tool_errors(mcp: McpClient) -> None:
    slug = ok(mcp, "create_post", {"title": "Refusals"})["slug"]
    bad = refused(mcp, "insert_post_block", {"slug": slug, "block": {"type": "nope"}})
    assert "저장하지 않았습니다" in bad and "body.tabs[0].blocks[0]" in bad
    assert "없습니다" in refused(mcp, "get_post", {"slug": "missing"})
    assert "이미 쓰고 있습니다" in refused(mcp, "create_post", {"title": "x", "slug": slug})


def test_a_post_is_recommended_and_unrecommended_through_update_post(
    mcp: McpClient, client: Client
) -> None:
    post = ok(mcp, "create_post", {"title": "추천할 글", "featured": True})
    assert post["featured"] is True
    slug = post["slug"]
    ok(mcp, "publish_post", {"slug": slug})
    assert "추천할 글" in client.get("/blog").content.decode()

    assert ok(mcp, "update_post", {"slug": slug, "featured": False})["featured"] is False
    listed = cast(list[Data], ok(mcp, "list_posts", {})["items"])
    assert [p["featured"] for p in listed if p["slug"] == slug] == [False]
    assert ok(mcp, "update_post", {"slug": slug, "summary": "요약"})["featured"] is False
