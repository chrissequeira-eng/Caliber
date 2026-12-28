"""Bridge from the FastMCP tool server to LangChain tools.

We use FastMCP's own client instead of langchain-mcp-adapters: the adapter package
currently needs mcp 1.x while FastMCP 4 needs mcp 2.x, so the two cannot be installed
together (the adapter fails at import). This bridge is about 25 lines.

Each tool call opens a short MCP session. Tools return the {"ok": ...} envelope.
A wrong argument type is rejected by FastMCP before our code runs; we turn that into
the same envelope (invalid_argument) so the agent sees one error format.
"""

from typing import Any

from fastmcp import Client
from fastmcp.exceptions import ToolError
from langchain_core.tools import StructuredTool


async def load_mcp_tools(url: str) -> list[StructuredTool]:
    """Connect to the tool server and return one LangChain tool per MCP tool."""
    async with Client(url) as client:
        listed = await client.list_tools()
    return [_to_langchain_tool(url, tool) for tool in listed]


def _to_langchain_tool(url: str, mcp_tool: Any) -> StructuredTool:
    name = mcp_tool.name

    async def call(**arguments: Any) -> dict[str, Any]:
        try:
            async with Client(url) as client:
                result = await client.call_tool(name, arguments)
        except ToolError as error:
            return {"ok": False, "error": {"code": "invalid_argument", "message": str(error)}}
        return result.data

    return StructuredTool(
        name=name,
        description=mcp_tool.description or "",
        args_schema=mcp_tool.input_schema,
        coroutine=call,
    )
