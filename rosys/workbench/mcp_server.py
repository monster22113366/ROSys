"""MCP (stdio) adapter for AI clients. Uses the AI token only: read-only tools plus proposals.

Run: rosys workbench mcp --url http://127.0.0.1:8765  (token from env ROSYS_AI_TOKEN; never on the command line)
Proposals appear in the workbench UI and execute only after a human approves them.
"""
import json
import os

import httpx
from mcp.server import MCPServer


def build(url, token, client=None):
    http = client or httpx.Client(base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    server = MCPServer(name="rosys", version="1",
                       instructions="ROSys 只读查询与动作提议。提议需要人在工作台中确认后才会执行；停止采集不是安全停机。")

    def call(tool, **args):
        r = http.post("/api/v1/ai/query", json=dict(tool=tool, args=args))
        r.raise_for_status()
        return r.json()["result"]

    @server.tool(description="工程配置、路径检查与硬件开关状态（只读）")
    def project() -> dict:
        return call("project")

    @server.tool(description="实验历史：captures/memory_reports/analysis（只读）")
    def experiments() -> list:
        return call("experiments")

    @server.tool(description="控制器与采集状态（只读）")
    def status() -> dict:
        return call("status")

    @server.tool(description="O02 内存报告摘要（只读）")
    def memory_summary(name: str) -> str:
        return call("memory_summary", name=name)

    @server.tool(description="O02 地址反查（只读）。address 可写 0x 前缀十六进制")
    def memory_lookup(name: str, address: str, space: str = "vma") -> dict:
        return call("memory_lookup", name=name, address=address, space=space)

    @server.tool(description="O04 区间统计（只读）")
    def profile_stats(name: str) -> dict:
        return call("profile_stats", name=name)

    @server.tool(description="提议一个动作（build/flash/reset/capture_start/capture_stop）。不会执行，只进入人工确认队列。")
    def propose_action(action: str, reason: str) -> dict:
        r = http.post("/api/v1/ai/propose", json=dict(action=action, reason=reason))
        r.raise_for_status()
        return r.json()
    return server


def main(url):
    token = os.environ.get("ROSYS_AI_TOKEN")
    if not token:
        raise SystemExit("需要环境变量 ROSYS_AI_TOKEN（由 rosys workbench serve 启动时打印）")
    build(url, token).run("stdio")
