"""The kit loads tools from each installed app's `mcp_tools.py`: importing registers them."""

from mcpserver import (  # noqa: F401  # register
    tools,
    tools_blog,
    tools_media,
    tools_proposals,
    tools_publishing,
    tools_services,
    tools_shorts,
    tools_tips,
)
