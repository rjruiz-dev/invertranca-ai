"""In-process MCP server with financial tools.

Exports:
    list_tools   — discover available tools with JSON schemas
    call_tool    — validate + dispatch tool calls
"""

from adaptadores_mcp.mcp_server import call_tool, list_tools

__all__ = ["list_tools", "call_tool"]
