"""Real MCP client test — spawns mcp_server.py over stdio, lists tools, calls list_figures.

Run: arch -arm64 venv/bin/python3 scripts/test_mcp_server.py
"""

import asyncio
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BACKEND_DIR = Path(__file__).resolve().parent.parent


async def main() -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(BACKEND_DIR / "mcp_server.py")],
        cwd=str(BACKEND_DIR),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            print("initialized:", init.server_info.name, init.server_info.version)

            tools = await session.list_tools()
            print(f"\n{len(tools.tools)} tools:")
            for t in tools.tools:
                print(f"  - {t.name}: {t.description.splitlines()[0][:80]}")

            print("\ncalling list_figures(search='세종')...")
            result = await session.call_tool("list_figures", {"search": "세종"})
            for block in result.content:
                if block.type == "text":
                    print(block.text[:2000])


if __name__ == "__main__":
    asyncio.run(main())
