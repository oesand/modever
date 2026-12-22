import asyncio
from shutil import which

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def test_standalone_launcher(tmp_path):
    script = which("modever-mcp")
    assert script

    async def check():
        config = StdioServerParameters(command=str(script), cwd=tmp_path)
        async with stdio_client(config) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert {"ignore", "consider"} <= {tool.name for tool in tools.tools}
                assert len(tools.tools) == 11
                result = await session.call_tool("init", {"here": True})
                assert not result.isError
                for command in ("ignore", "consider"):
                    result = await session.call_tool(command, {"paths": ["cache"]})
                    assert not result.isError
                    assert result.structuredContent["ignored"] == (
                        ["cache"] if command == "ignore" else []
                    )
                assert (tmp_path / ".modever/manifest.json").is_file()

    asyncio.run(check())
