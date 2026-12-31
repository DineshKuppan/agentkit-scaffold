import json

from fastmcp import Client
from langchain_core.tools import StructuredTool


async def call_tool(target, name: str, args: dict) -> str:
    async with Client(target) as client:
        result = await client.call_tool(name, args)
        return json.dumps(result.data)


async def load_tools(target) -> list[StructuredTool]:
    """Turn every tool on an MCP server into a LangChain tool. target: URL or FastMCP object."""
    async with Client(target) as client:
        specs = await client.list_tools()

    def wrap(spec):
        async def run(**kwargs):
            return await call_tool(target, spec.name, kwargs)

        schema = getattr(spec, "input_schema", None) or spec.inputSchema
        return StructuredTool(name=spec.name, description=spec.description or spec.name,
                              args_schema=schema, coroutine=run)

    return [wrap(s) for s in specs]
