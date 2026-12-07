"""/mcp over Streamable HTTP (JSON responses): initialize -> tools/list -> tools/call."""

import io
import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from django.core.management import call_command
from django.test import Client
from sandcorp_kit.audit.models import AuditEvent
from sandcorp_kit.mcp.registry import TOOLS

from content.models import Media
from documents.validation import BLOCK_TYPES, JSON, validate_document
from services import blocks
from services.blocks import EXAMPLES
from services.blog import NewPost
from tests.site_auth import SiteAuth

type Message = dict[str, JSON]

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse


class McpClient:
    """Speaks JSON-RPC to /mcp with a valid owner token, the way Claude Code does."""

    def __init__(self, client: Client, auth_server: SiteAuth) -> None:
        self.client = client
        self.headers = {
            **auth_server.bearer(),
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-06-18",
        }
        self.next_id = 0

    def send(self, body: object) -> _MonkeyPatchedWSGIResponse:
        return self.client.post(
            "/mcp", json.dumps(body), content_type="application/json", headers=self.headers
        )

    def request(self, method: str, params: Message | None = None) -> Message:
        self.next_id += 1
        message: Message = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        if params is not None:
            message["params"] = params
        response = self.send(message)
        assert response.status_code == 200
        assert response["Content-Type"] == "application/json"
        answer: Message = response.json()
        assert answer["id"] == self.next_id
        return answer

    def invalid_args(self, name: str, arguments: Message) -> Message:
        """The JSON-RPC `invalid_args` error the kit gives arguments the input model refuses."""
        error = self.request("tools/call", {"name": name, "arguments": arguments})["error"]
        assert isinstance(error, dict)
        assert (error["code"], error["message"]) == (-32602, "invalid_args")
        return error

    def call_tool(self, name: str, arguments: Message) -> Message:
        answer = self.request("tools/call", {"name": name, "arguments": arguments})
        result = answer["result"]
        assert isinstance(result, dict)
        return result


@pytest.fixture
def mcp(client: Client, auth_server: SiteAuth) -> McpClient:
    return McpClient(client, auth_server)


def test_initialize_list_and_call_tools(mcp: McpClient) -> None:
    init = mcp.request(
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "claude-code", "version": "2"},
        },
    )["result"]
    assert isinstance(init, dict)
    assert init["protocolVersion"] == "2025-06-18"
    assert init["capabilities"] == {"tools": {"listChanged": False}}
    assert mcp.send({"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202

    tools = mcp.request("tools/list")["result"]
    assert isinstance(tools, dict) and isinstance(tools["tools"], list)
    by_name = {tool["name"]: tool for tool in tools["tools"] if isinstance(tool, dict)}
    assert {"whoami", "block_schema"} <= set(by_name)
    for tool in by_name.values():
        schema = tool["inputSchema"]
        assert isinstance(schema, dict) and schema["type"] == "object"

    whoami = mcp.call_tool("whoami", {})
    assert whoami["isError"] is False
    assert whoami["structuredContent"] == {
        "sub": "owner",
        "client_id": "test-client",
        "scopes": ["admin"],
        "expires_at": whoami["structuredContent"]["expires_at"],  # type: ignore[index, call-overload]
    }
    content = whoami["content"]
    assert isinstance(content, list) and isinstance(content[0], dict)
    assert json.loads(str(content[0]["text"])) == whoami["structuredContent"]

    table = mcp.call_tool("block_schema", {"type": "table"})
    assert table["isError"] is False
    found = table["structuredContent"]
    assert isinstance(found, dict) and isinstance(found["schema"], dict)
    assert found["type"] == "table"
    assert "highlight_column" in found["schema"]["properties"]  # type: ignore[operator]
    assert found["example"] == EXAMPLES["table"]
    example_rows = EXAMPLES["table"]["rows"]
    assert isinstance(example_rows, list)
    assert any(
        isinstance(cell, dict) for row in example_rows if isinstance(row, list) for cell in row
    )  # a merged cell


def test_initialize_falls_back_to_newest_known_version(mcp: McpClient) -> None:
    result = mcp.request("initialize", {"protocolVersion": "1999-01-01"})["result"]
    assert isinstance(result, dict)
    assert result["protocolVersion"] == "2025-11-25"


def test_block_schema_without_type_lists_every_type(mcp: McpClient) -> None:
    result = mcp.call_tool("block_schema", {})["structuredContent"]
    assert isinstance(result, dict) and isinstance(result["block_types"], list)
    listed = {entry["type"] for entry in result["block_types"] if isinstance(entry, dict)}
    assert listed == BLOCK_TYPES
    document_schema = result["document_schema"]
    assert isinstance(document_schema, dict)
    assert document_schema["title"] == "Document"


def test_block_schema_unknown_type_is_a_tool_error(mcp: McpClient) -> None:
    result = mcp.call_tool("block_schema", {"type": "hologram"})
    assert result["isError"] is True
    assert "unknown block type 'hologram'" in json.dumps(result["content"])


def test_bad_tool_arguments_are_invalid_args(mcp: McpClient) -> None:
    """Issue 85 (S16): the kit answers wrong arguments as a JSON-RPC error, not an `isError`
    result: an extra field and a wrong type alike, naming the fields."""
    extra = _obj(mcp.request("tools/call", {"name": "whoami", "arguments": {"extra": 1}})["error"])
    assert (extra["code"], extra["message"]) == (-32602, "invalid_args")
    assert extra["data"] == {"error": "invalid_args", "fields": {"extra": ["invalid_args"]}}

    wrong = _obj(
        mcp.request("tools/call", {"name": "get_portfolio", "arguments": {"slug": 5}})["error"]
    )
    assert wrong["code"] == -32602
    assert _obj(wrong["data"])["fields"] == {"slug": ["invalid_args"]}


def test_block_schema_returns_the_steps_schema_and_example(mcp: McpClient) -> None:
    result = mcp.call_tool("block_schema", {"type": "steps"})["structuredContent"]

    assert isinstance(result, dict) and result["type"] == "steps"
    assert "StepsBlock" in json.dumps(result["schema"])
    example = result["example"]
    assert isinstance(example, dict) and example["type"] == "steps"
    text = json.dumps(example, ensure_ascii=False)
    assert all(title in text for title in ("강의 대본", "본인 목소리 음성", "강의 영상"))


def test_every_block_type_has_a_valid_example() -> None:
    assert set(EXAMPLES) == BLOCK_TYPES
    blocks: list[JSON] = list(EXAMPLES.values())
    validate_document({"tabs": [{"id": "t", "title": "T", "blocks": blocks}]})


def test_protocol_errors(mcp: McpClient) -> None:
    assert mcp.request("nope")["error"] == {"code": -32601, "message": "Method not found: nope"}
    unknown = mcp.request("tools/call", {"name": "rm_rf", "arguments": {}})["error"]
    assert isinstance(unknown, dict) and unknown["code"] == -32602

    response = mcp.client.post(
        "/mcp", "{not json", content_type="application/json", headers=mcp.headers
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32700

    assert mcp.send([{"jsonrpc": "2.0", "id": 1, "method": "ping"}]).status_code == 400


def test_get_405(client: Client, mcp: McpClient) -> None:
    """Issue 85 (S18): the kit answers the method first, so a GET is 405 with or without a token."""
    for headers in ({}, mcp.headers):
        response = client.get("/mcp", headers=headers)
        assert response.status_code == 405
        assert response["Allow"] == "POST"
    assert client.delete("/mcp", headers=mcp.headers).status_code == 405


def test_unsupported_protocol_version_header_is_400(mcp: McpClient) -> None:
    mcp.headers["MCP-Protocol-Version"] = "2024-01-01"
    assert mcp.send({"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 400


# --- proposal_guide (#69) ---------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[2]


def _obj(value: object) -> dict[str, object]:
    assert isinstance(value, dict)
    return value


def _list(value: object) -> list[object]:
    assert isinstance(value, list)
    return value


def _guide(mcp: McpClient) -> tuple[str, list[object]]:
    result = mcp.call_tool("proposal_guide", {})
    assert result["isError"] is False
    found = _obj(result["structuredContent"])
    guide = found["guide"]
    assert isinstance(guide, str)
    return guide, _list(found["skeleton"])


def _schema_words(node: object) -> set[str]:
    """Every property name and enum/const string anywhere in a JSON Schema."""
    words: set[str] = set()
    if isinstance(node, dict):
        props = node.get("properties")
        if isinstance(props, dict):
            words |= set(props)
        for key in ("enum", "const"):
            value = node.get(key)
            words |= {
                one
                for one in (value if isinstance(value, list) else [value])
                if isinstance(one, str)
            }
        for child in node.values():
            words |= _schema_words(child)
    elif isinstance(node, list):
        for child in node:
            words |= _schema_words(child)
    return words


def test_proposal_guide_is_a_read_only_tool_that_writers_are_pointed_to(mcp: McpClient) -> None:
    init = _obj(mcp.request("initialize", {"protocolVersion": "2025-06-18"})["result"])
    assert "proposal_guide" in str(init["instructions"])

    listed = _list(_obj(mcp.request("tools/list")["result"])["tools"])
    by_name = {str(tool["name"]): tool for tool in map(_obj, listed)}
    assert _obj(by_name["proposal_guide"]["annotations"])["readOnlyHint"] is True
    for writer in (
        "whoami",
        "create_proposal",
        "replace_document",
        "replace_block",
        "insert_block",
    ):
        assert "proposal_guide" in str(by_name[writer]["description"]), writer
    whoami = str(by_name["whoami"]["description"])
    assert whoami.index("proposal_guide") < whoami.index("block_schema")


def test_proposal_guide_gives_general_rules_without_the_example_proposal(mcp: McpClient) -> None:
    guide, _ = _guide(mcp)
    assert guide.startswith("# 제안서 작성 지침")

    # The example proposal is a real customer's: none of its specific values may leak.
    example = json.loads((REPO_ROOT / "fixtures/documents/example-proposal.json").read_text())
    by_id = {b["id"]: b for tab in example["tabs"] for b in tab["blocks"]}
    cover = by_id["cover"]
    leaks = [cover["recipient"], cover["recipient"].split()[0], cover["title"], cover["subtitle"]]
    leaks += [item["value"] for item in by_id["summary-kpi"]["items"]]
    leaks += [c for row in by_id["price-table"]["rows"] for c in row if any(d.isdigit() for d in c)]
    leaks.append(by_id["company-intro"]["title"].removesuffix(" 소개"))  # the company's name
    for leak in leaks:
        assert leak not in guide, leak


def test_proposal_guide_names_only_real_tools_block_types_and_fields(mcp: McpClient) -> None:
    guide, skeleton = _guide(mcp)
    known = set(TOOLS) | set(BLOCK_TYPES) | _schema_words(blocks.document_schema())
    known |= {"contact_title"}  # a client field (list_clients)
    known |= {"estimate", "company"}  # the default tab ids (create_proposal)
    known |= {"skeleton"}  # this tool's own answer
    known |= {"platform_mode", "leaks"}  # create_proposal input, export_proposal_pdf answer (#225)
    named = set(re.findall(r"`([A-Za-z][\w-]*)`", guide))
    assert named - known == set()
    assert {"list_clients", "list_media", "issue_preview_url", "publish", "case-ref"} <= named

    tabs = list(map(_obj, skeleton))
    assert [tab["tab_id"] for tab in tabs] == ["estimate", "company"]
    for tab in tabs:
        rows = list(map(_obj, _list(tab["blocks"])))
        assert rows
        for row in rows:
            assert row["type"] in BLOCK_TYPES, row
            assert row["purpose"], row
    estimate = [row["type"] for row in map(_obj, _list(tabs[0]["blocks"]))]
    assert estimate[0] == "cover" and estimate[-1] == "cta"


# --- blog_guide (#147) ------------------------------------------------------------------------


def _blog_guide(mcp: McpClient) -> tuple[str, list[object]]:
    result = mcp.call_tool("blog_guide", {})
    assert result["isError"] is False
    found = _obj(result["structuredContent"])
    guide = found["guide"]
    assert isinstance(guide, str)
    return guide, _list(found["skeleton"])


def test_blog_guide_is_a_read_only_tool_that_post_writers_are_pointed_to(mcp: McpClient) -> None:
    init = _obj(mcp.request("initialize", {"protocolVersion": "2025-06-18"})["result"])
    assert "blog_guide" in str(init["instructions"])

    listed = _list(_obj(mcp.request("tools/list")["result"])["tools"])
    by_name = {str(tool["name"]): tool for tool in map(_obj, listed)}
    assert _obj(by_name["blog_guide"]["annotations"])["readOnlyHint"] is True
    for writer in (
        "whoami",
        "create_post",
        "update_post",
        "replace_post_block",
        "insert_post_block",
    ):
        assert "blog_guide" in str(by_name[writer]["description"]), writer
    for other in ("create_proposal", "replace_block", "publish_post"):
        assert "blog_guide" not in str(by_name[other]["description"]), other
    whoami = str(by_name["whoami"]["description"])
    blog_part = whoami[whoami.index("blog_guide") :]
    assert blog_part.index("block_schema") < blog_part.index("issue_post_preview_url")
    assert blog_part.index("issue_post_preview_url") < blog_part.index("publish_post")


def test_blog_guide_gives_the_rules_and_no_real_hosts_or_addresses(mcp: McpClient) -> None:
    guide, _ = _blog_guide(mcp)
    assert guide.startswith("# 블로그 글 작성 지침")
    for section in ("무엇을 쓰나", "공개 금지", "구조와 블록", "이미지", "발행"):
        assert re.search(rf"^## \d\. {section}", guide, re.M), section
    assert re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", guide) is None  # no IP address
    assert re.search(r"https?://|\w+\.(co\.kr|com|dev|net)\b", guide) is None  # no host


def test_blog_guide_names_only_real_tools_block_types_and_fields(mcp: McpClient) -> None:
    guide, skeleton = _blog_guide(mcp)
    known = set(TOOLS) | set(BLOCK_TYPES) | _schema_words(blocks.document_schema())
    known |= set(NewPost.model_fields)  # the post's own fields (create_post)
    known |= {"skeleton"}  # this tool's own answer
    named = set(re.findall(r"`([A-Za-z][\w-]*)`", guide))
    assert named - known == set()
    assert {"cover", "gallery", "steps", "cover_media_id", "issue_post_preview_url"} <= named
    assert {"start_upload", "complete_upload", "publish_post"} <= named

    tabs = list(map(_obj, skeleton))
    assert [tab["tab_id"] for tab in tabs] == ["main"]  # create_post's one tab
    rows = list(map(_obj, _list(tabs[0]["blocks"])))
    for row in rows:
        assert row["type"] in BLOCK_TYPES, row
        assert row["purpose"], row
    assert [row["type"] for row in rows][:2] == ["cover", "markdown"]


@pytest.mark.django_db
def test_portfolio_tools_give_the_id_a_case_ref_takes(mcp: McpClient) -> None:
    from documents.blocks import CaseRefItem
    from services import proposals
    from tests.test_portfolio import make
    from tests.test_proposals import make_draft

    item = make("alpha")
    listed = _list(_obj(mcp.call_tool("list_portfolio", {})["structuredContent"])["items"])
    got = _obj(mcp.call_tool("get_portfolio", {"slug": "alpha"})["structuredContent"])

    row = _obj(listed[0])
    assert row["id"] == got["id"] == item.pk
    assert type(row["id"]) is int  # the same type as case-ref's item_id
    assert CaseRefItem.model_fields["item_id"].annotation is int

    draft = make_draft()
    block: dict[str, object] = {
        "id": "cases",
        "type": "case-ref",
        "items": [{"item_id": row["id"]}],
    }
    proposals.replace_block(draft.slug, "cases", block)  # validates: the item exists


@pytest.mark.django_db
def test_portfolio_tools_take_and_give_status_and_outcome(mcp: McpClient) -> None:
    created = _obj(
        mcp.call_tool(
            "create_portfolio",
            {"slug": "st", "title": "ST", "status": "live", "outcome": "결과 한 줄"},
        )["structuredContent"]
    )
    assert (created["status"], created["outcome"]) == ("live", "결과 한 줄")

    updated = _obj(
        mcp.call_tool("update_portfolio", {"slug": "st", "status": "ended"})["structuredContent"]
    )
    assert (updated["status"], updated["outcome"]) == ("ended", "결과 한 줄")

    got = _obj(mcp.call_tool("get_portfolio", {"slug": "st"})["structuredContent"])
    listed = _obj(_list(_obj(mcp.call_tool("list_portfolio", {})["structuredContent"])["items"])[0])
    assert got["status"] == listed["status"] == "ended"
    assert got["outcome"] == listed["outcome"] == "결과 한 줄"


def test_proposal_guide_has_a_figures_section_and_skeleton_slots(mcp: McpClient) -> None:
    guide, skeleton = _guide(mcp)
    assert "## 6. 그림" in guide
    for name in ("start_upload", "complete_upload", "insert_block", "replace_block"):
        assert f"`{name}`" in guide
    assert "is_public 입력 false" in guide and "설명용 시안 — 실제 화면 아님" in guide
    assert "그림」 절을 따른다" in guide
    assert "설명용 시안" in str(skeleton)


# --- the kit's MCP protocol (issue 85) -------------------------------------------------------

# The 77 tools of the registry before the kit took over, taken from it.
TOOL_NAMES = frozenset(
    {
        "add_short",
        "add_tab",
        "block_schema",
        "blog_guide",
        "complete_upload",
        "create_client",
        "create_portfolio",
        "create_post",
        "create_proposal",
        "create_service",
        "create_tip",
        "delete_block",
        "delete_media",
        "delete_post",
        "delete_post_block",
        "delete_short",
        "delete_tab",
        "delete_tip",
        "duplicate_proposal",
        "export_proposal_pdf",
        "get_portfolio",
        "get_post",
        "get_profile",
        "get_proposal",
        "get_revision",
        "get_service",
        "get_tip",
        "insert_block",
        "insert_post_block",
        "issue_post_preview_url",
        "issue_preview_url",
        "issue_service_preview_url",
        "issue_tip_preview_url",
        "issue_work_preview_url",
        "list_clients",
        "list_inquiries",
        "list_media",
        "list_portfolio",
        "list_posts",
        "list_proposal_events",
        "list_proposals",
        "list_revisions",
        "list_services",
        "list_shorts",
        "list_tips",
        "mark_inquiry_handled",
        "pdf_status",
        "proposal_guide",
        "publish",
        "publish_post",
        "publish_service",
        "publish_tip",
        "reissue_access_code",
        "rename_tab",
        "reorder_portfolio",
        "reorder_tabs",
        "replace_block",
        "replace_document",
        "replace_post_block",
        "retry_pdf",
        "revoke",
        "service_guide",
        "set_portfolio_visibility",
        "start_upload",
        "tip_guide",
        "unpublish_post",
        "unpublish_service",
        "unpublish_tip",
        "update_client",
        "update_portfolio",
        "update_post",
        "update_profile",
        "update_proposal",
        "update_service",
        "update_short",
        "update_tip",
        "whoami",
    }
)


def _text(result: Message) -> str:
    content = _list(result["content"])
    return str(_obj(content[0])["text"])


def test_tools_list_names_are_the_ones_the_old_registry_had(mcp: McpClient) -> None:
    listed = _list(_obj(mcp.request("tools/list")["result"])["tools"])
    assert {str(_obj(tool)["name"]) for tool in listed} == TOOL_NAMES
    assert len(TOOL_NAMES) == 77


def test_registry_has_all_tools_after_django_setup() -> None:
    """The kit loads tools only from an installed app's `mcp_tools.py`, at app load: the registry
    already holds all 77 here (nothing in this test imports a tool module), every tool module of
    the app is named in `mcp_tools.py`, and the tool/scope table checks out. (A fresh process per
    test would cost ~2 s of CPU; the file check is what catches a module left out.)"""
    assert len(TOOLS) == 77
    assert "mcpserver.mcp_tools" in sys.modules
    source = (Path(__file__).resolve().parents[1] / "mcpserver" / "mcp_tools.py").read_text()
    modules = {
        path.stem for path in (Path(__file__).resolve().parents[1] / "mcpserver").glob("tools*.py")
    }
    assert modules and all(re.search(rf"\b{name}\b", source) for name in modules), modules
    call_command("kit_mcp_tools", "--check", stdout=io.StringIO())


def test_unknown_origin_rejected(mcp: McpClient) -> None:
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    mcp.headers["Origin"] = "https://evil.example"
    refused = mcp.send(ping)
    assert refused.status_code == 403
    assert refused.json()["error"] == "origin_forbidden"
    mcp.headers["Origin"] = "https://claude.ai"
    assert mcp.send(ping).status_code == 200
    del mcp.headers["Origin"]  # a native client sends none
    assert mcp.send(ping).status_code == 200


def test_batch_follows_protocol_version(mcp: McpClient) -> None:
    """Issue 85 (S19): a batch is handled when the version header is missing or 2025-03-26 and
    refused with 400 for 2025-06-18 and 2025-11-25 (the kit's rule, not the old blanket 400)."""
    batch = [{"jsonrpc": "2.0", "id": i, "method": "ping"} for i in (1, 2)]
    for version in (None, "2025-03-26"):
        mcp.headers.pop("MCP-Protocol-Version", None)
        if version:
            mcp.headers["MCP-Protocol-Version"] = version
        response = mcp.send(batch)
        assert response.status_code == 200, version
        assert [answer["id"] for answer in response.json()] == [1, 2]
    for version in ("2025-06-18", "2025-11-25"):
        mcp.headers["MCP-Protocol-Version"] = version
        assert mcp.send(batch).status_code == 400, version


def test_scope_challenge_for_login_only_token(client: Client, auth_server: SiteAuth) -> None:
    """Issue 85 (S15): a token without the owner scope may connect but a tool call is a 403
    `insufficient_scope` challenge naming the scope."""
    headers = {**auth_server.bearer(scope="login"), "MCP-Protocol-Version": "2025-06-18"}
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "whoami"}}
    response = client.post(
        "/mcp", json.dumps(call), content_type="application/json", headers=headers
    )
    assert response.status_code == 403
    assert 'error="insufficient_scope"' in response["WWW-Authenticate"]
    assert 'scope="admin"' in response["WWW-Authenticate"]  # the issuer's name (kit 0.7.3)
    assert response.json()["error"]["code"] == -32003


def test_no_token_and_wrong_audience_are_401_with_resource_metadata(
    client: Client, auth_server: SiteAuth
) -> None:
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    for headers in ({}, auth_server.bearer(aud="https://news.sandcorp.co.kr/mcp")):
        response = client.post("/mcp", ping, content_type="application/json", headers=headers)
        assert response.status_code == 401
        assert "resource_metadata=" in response["WWW-Authenticate"]


def test_notification_202(mcp: McpClient) -> None:
    response = mcp.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert response.status_code == 202
    assert response.content == b""


def audit_rows(tool: str) -> list[AuditEvent]:
    return list(
        AuditEvent.objects.filter(action="mcp.tool.called", target_id=tool).order_by("at", "id")
    )


def test_each_call_writes_audit_row(mcp: McpClient) -> None:
    assert audit_rows("list_posts") == []
    mcp.call_tool("list_posts", {})
    mcp.call_tool("create_post", {"title": "감사 시험"})
    for name in ("list_posts", "create_post"):
        (row,) = audit_rows(name)
        assert row.meta["outcome"] == "ok"
        assert row.actor_sub == "owner"
        assert row.via == "mcp"
    assert audit_rows("create_post")[0].meta["args"]["title"] == "감사 시험"


def _code_leaks(code: str) -> list[AuditEvent]:
    return [e for e in AuditEvent.objects.all() if code in json.dumps(e.meta, ensure_ascii=False)]


def test_publish_and_reissue_do_not_audit_access_code(mcp: McpClient) -> None:
    from tests.test_proposals import make_draft

    slug = make_draft().slug
    code = "내가정한-접근코드-7"
    published = mcp.call_tool("publish", {"slug": slug, "access_code": code})
    assert published["isError"] is False
    assert _obj(published["structuredContent"])["access_code"] == code  # shown to the owner once
    reissued = mcp.call_tool("reissue_access_code", {"slug": slug, "access_code": code + "2"})
    assert reissued["isError"] is False
    refused = mcp.call_tool("reissue_access_code", {"slug": slug, "access_code": "1234"})
    assert refused["isError"] is True  # a refused code (a run) fails after validation too
    wrong_type = mcp.request(
        "tools/call", {"name": "publish", "arguments": {"slug": slug, "access_code": 12345678}}
    )
    assert "error" in wrong_type  # invalid_args before the tool

    assert sorted(row.meta["outcome"] for row in audit_rows("publish")) == ["invalid_args", "ok"]
    assert len(audit_rows("reissue_access_code")) == 2
    for secret in (code, code + "2", "1234", "12345678"):
        assert _code_leaks(secret) == [], secret
    for row in audit_rows("publish"):
        assert row.meta["args"]["access_code"] not in (code, 12345678)


def test_publish_input_schema_still_string(mcp: McpClient) -> None:
    listed = _list(_obj(mcp.request("tools/list")["result"])["tools"])
    by_name = {str(_obj(tool)["name"]): _obj(tool) for tool in listed}
    for name in ("publish", "reissue_access_code"):
        properties = _obj(_obj(by_name[name]["inputSchema"])["properties"])
        field = _obj(properties["access_code"])
        types = [_obj(option).get("type") for option in _list(field["anyOf"])]
        assert types == ["string", "null"], name
        assert field["description"].startswith("Your own access code")  # type: ignore[attr-defined]


def test_whoami_matches_before(mcp: McpClient, auth_server: SiteAuth) -> None:
    answer = _obj(mcp.call_tool("whoami", {})["structuredContent"])
    assert answer == {
        "sub": "owner",
        "client_id": "test-client",
        "scopes": ["admin"],  # the token's own scope list (raw_scopes), not `portfolio.*`
        "expires_at": int(auth_server.clock.now().timestamp()) + 600,
    }


def test_missing_slug_message_preserved(mcp: McpClient) -> None:
    from services import portfolio
    from services.errors import NotFound

    with pytest.raises(NotFound) as expected:
        portfolio.read_item("nope")
    result = mcp.call_tool("get_portfolio", {"slug": "nope"})
    assert result["isError"] is True
    assert _text(result) == str(expected.value)
    assert _obj(result["structuredContent"])["error"] == "not_found"


def test_invalid_document_lines_preserved(mcp: McpClient) -> None:
    bad: Message = {
        "tabs": [{"id": "t", "title": "T", "blocks": [{"id": "b", "type": "hologram"}]}]
    }
    result = mcp.call_tool("update_profile", {"company_intro": bad})
    assert result["isError"] is True
    text = _text(result)
    assert text.startswith("저장하지 않았습니다. 고칠 곳:\n- ")
    assert all(line.startswith("- ") for line in text.split("\n")[1:])
    assert "company_intro" in text


def test_missing_media_message_preserved(mcp: McpClient, fake_storage: object) -> None:
    result = mcp.call_tool("delete_media", {"media_id": 99999})
    assert (result["isError"], _text(result)) == (True, "미디어 99999번이 없습니다")
    assert (
        _text(mcp.call_tool("complete_upload", {"media_id": 99999})) == "미디어 99999번이 없습니다"
    )


def test_upload_rejection_message_preserved(mcp: McpClient, fake_storage: object) -> None:
    result = mcp.call_tool(
        "start_upload",
        {"filename": "a.exe", "content_type": "application/x-msdownload", "size": 3},
    )
    assert result["isError"] is True
    assert _text(result).startswith("업로드를 시작하지 않았습니다: ")
    assert "올릴 수 없습니다" in _text(result)


def test_block_schema_unknown_type_message_preserved(mcp: McpClient) -> None:
    result = mcp.call_tool("block_schema", {"type": "hologram"})
    known = ", ".join(sorted(BLOCK_TYPES))
    assert result["isError"] is True
    assert _text(result) == f"unknown block type 'hologram'; known types: {known}"


def test_rate_limited_is_transient(mcp: McpClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from services import portfolio
    from services.errors import RateLimited

    def slow(slug: str) -> None:
        raise RateLimited("잠시 후 다시 시도해 주세요")

    monkeypatch.setattr(portfolio, "read_item", slow)
    result = mcp.call_tool("get_portfolio", {"slug": "any"})
    assert result["isError"] is True
    assert _text(result) == "잠시 후 다시 시도해 주세요"
    assert _obj(result["structuredContent"])["error"] == "unavailable"


def _cover_media(pk: int, width: int, height: int) -> Media:
    return Media.objects.create(
        pk=pk,
        object_key=f"cover-{pk}",
        content_type="image/png",
        size=1,
        original_filename=f"cover-{pk}",
        is_public=True,
        uploaded_at="2026-01-01T00:00:00Z",
        width=width,
        height=height,
    )


@pytest.mark.django_db
def test_update_portfolio_saves_a_narrow_cover_and_warns(mcp: McpClient) -> None:
    narrow, wide = _cover_media(701, 1440, 900), _cover_media(702, 2400, 950)
    mcp.call_tool("create_portfolio", {"slug": "cv", "title": "CV"})

    saved = _obj(
        mcp.call_tool("update_portfolio", {"slug": "cv", "cover_media_id": narrow.pk})[
            "structuredContent"
        ]
    )
    assert saved["cover_media_id"] == narrow.pk
    warnings = saved["warnings"]
    assert isinstance(warnings, list) and "1440x900" in str(warnings[0])

    fine = _obj(
        mcp.call_tool("update_portfolio", {"slug": "cv", "cover_media_id": wide.pk})[
            "structuredContent"
        ]
    )
    assert fine["cover_media_id"] == wide.pk and "warnings" not in fine
