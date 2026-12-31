import json

from fastmcp import Client
from langchain_core.tools import StructuredTool


def _client(target) -> Client:
    """target: a URL, a FastMCP object, or a Client already opened with `async with`.

    Pass an open Client to reuse one MCP session: Client is reentrant, so `async with` on it
    again does not reconnect. A URL or server object opens a new session on every call.
    """
    return target if isinstance(target, Client) else Client(target)


def mcp_client(s) -> Client:
    """The app's MCP client for MCP_URL. Open it with `async with` and pass it around."""
    return Client(s.mcp_url)


async def call_tool(target, name: str, args: dict) -> str:
    async with _client(target) as client:
        result = await client.call_tool(name, args)
        return json.dumps(result.data)


async def load_tools(target) -> list[StructuredTool]:
    """Turn every tool on an MCP server into a LangChain tool."""
    async with _client(target) as client:
        specs = await client.list_tools()

    def wrap(spec):
        async def run(**kwargs):
            return await call_tool(target, spec.name, kwargs)

        schema = getattr(spec, "input_schema", None) or spec.inputSchema
        return StructuredTool(name=spec.name, description=spec.description or spec.name,
                              args_schema=schema, coroutine=run)

    return [wrap(s) for s in specs]
