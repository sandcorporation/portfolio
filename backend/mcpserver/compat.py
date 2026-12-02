"""The old `@tool(name, title, description, input_model, read_only=...)` on the kit's registry.

Temporary (issue 85): the tool modules not yet written for `(ctx: ToolContext, args)` keep their
`(token, args)` handlers; the first argument is now the kit's `ToolContext` and none of them reads
it. The scope follows `read_only` (`portfolio.read` / `portfolio.write`). `functools.wraps` leaves
`__wrapped__`, so the kit's direct-write check reads the original handler body. Issue 86/87 move
the modules off this one by one; issue 89 deletes it.
"""

import functools
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel
from sandcorp_kit.mcp.registry import ToolContext
from sandcorp_kit.mcp.registry import tool as kit_tool

from mcpserver.tools import ToolResult

READ_SCOPE = "portfolio.read"
WRITE_SCOPE = "portfolio.write"


def tool[M: BaseModel](
    name: str, title: str, description: str, input_model: type[M], *, read_only: bool = True
) -> Callable[[Callable[[Any, M], ToolResult]], Callable[[Any, M], ToolResult]]:
    def register(handler: Callable[[Any, M], ToolResult]) -> Callable[[Any, M], ToolResult]:
        @functools.wraps(handler)
        def run(ctx: ToolContext, args: M) -> ToolResult:
            return handler(ctx, args)

        kit_tool(
            name=name,
            scope=READ_SCOPE if read_only else WRITE_SCOPE,
            args=input_model,
            description=description,
            read_only=read_only,
            title=title,
        )(run)
        return handler

    return register
