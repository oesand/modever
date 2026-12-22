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
                assert {"ignore", "consider", "begin"} <= {
                    tool.name for tool in tools.tools
                }
                assert len(tools.tools) == 12
                result = await session.call_tool("init", {"here": True})
                assert not result.isError
                for command in ("ignore", "consider"):
                    result = await session.call_tool(command, {"paths": ["cache"]})
                    assert not result.isError
                    assert result.structuredContent["ignored"] == (
                        ["cache"] if command == "ignore" else []
                    )
                assert (tmp_path / ".modever/manifest.json").is_file()
                (tmp_path / "scene").write_text("initial")
                result = await session.call_tool("track", {"paths": ["scene"]})
                assert not result.isError
                stable = tmp_path / ".modever/stable"
                result = await session.call_tool("begin", {})
                assert not result.isError
                assert (stable / "scene").read_text() == "initial"
                result = await session.call_tool("end", {})
                assert not result.isError
                assert not stable.exists()

    asyncio.run(check())
