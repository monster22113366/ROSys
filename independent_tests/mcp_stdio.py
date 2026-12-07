"""Live local MCP stdio protocol exchange against an isolated Mock server."""
import asyncio
import os
import re
import sys
from pathlib import Path

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check(log):
    text = log.read_text()
    address, ui = re.search(r"工作台: (http://[^/]+)/#token=(\S+)",text).groups()
    ai = re.search(r"ROSYS_AI_TOKEN\）: (\S+)",text)[1]
    params = StdioServerParameters(command=sys.executable,args=["-m","rosys","workbench","mcp","--url",address],
                                    env={k:os.environ[k] for k in ("PATH","LANG","PYTHONPATH") if k in os.environ} | {"ROSYS_AI_TOKEN":ai})
    async with stdio_client(params) as (reader,writer):
        async with ClientSession(reader,writer) as session:
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            assert "project" in names and "propose_action" in names and "flash" not in names
            project = await session.call_tool("project",{})
            assert not project.is_error and "ROSys_" in str(project.content)
            proposed = await session.call_tool("propose_action",{"action":"build","reason":"offline stdio test"})
            assert not proposed.is_error
    async with httpx.AsyncClient(base_url=address) as client:
        ai_auth = {"Authorization":"Bearer "+ai}
        ui_auth = {"Authorization":"Bearer "+ui}
        proposals = (await client.get("/api/v1/ai/proposals",headers=ai_auth)).json()
        proposal = next(p for p in proposals if p["reason"] == "offline stdio test")
        assert proposal["status"] == "pending"
        endpoint = "/api/v1/ai/proposals/"+proposal["id"]+"/approve"
        assert (await client.post(endpoint,headers=ai_auth)).status_code == 403
        accepted = await client.post(endpoint,headers=ui_auth)
        assert accepted.status_code == 200, accepted.text
        op = accepted.json()["operation"]
        for _ in range(30):
            status = (await client.get("/api/v1/operations/"+op,headers=ai_auth)).json()["state"]
            if status == "succeeded":
                break
            await asyncio.sleep(.1)
        assert status == "succeeded"
    print("PASS MCP stdio initialize/list/query/propose, UI-only approval, Mock result")


if __name__ == "__main__":
    asyncio.run(check(Path(sys.argv[1])))
