"""`rosys workbench ...` subcommands."""
import ipaddress
import json


def register(top):
    wb = top.add_parser("workbench", help="O05 统一工作台").add_subparsers(dest="cmd", required=True)
    serve = wb.add_parser("serve", help="启动本地工作台服务")
    serve.add_argument("--project", required=True)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--projects-root", help="注册工程的受控父目录")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--unsafe-bind", action="store_true", help="允许非回环地址（不推荐）")
    serve.add_argument("--allow-hardware", action="store_true", help="允许已明确配置的真实 OpenOCD 后端（仅回环，仍需逐项确认）")
    check = wb.add_parser("check", help="校验并显示工程配置（含迁移说明）")
    check.add_argument("--project", required=True)
    mcp = wb.add_parser("mcp", help="MCP stdio 适配器（AI 只读 + 提议）")
    mcp.add_argument("--url", default="http://127.0.0.1:8765")
    for p in (serve, check, mcp):
        p.add_argument("--json", action="store_true")
        p.set_defaults(handler=run)


def run(a):
    if a.cmd == "check":
        from .profile import load_profile
        print(json.dumps(load_profile(a.project).public(), ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "mcp":
        from .mcp_server import main
        main(a.url)
        return 0
    address = ipaddress.ip_address(a.host)
    if not address.is_loopback and not a.unsafe_bind:
        raise PermissionError("拒绝绑定非回环地址；如确有需要请加 --unsafe-bind 并自行负责网络隔离")
    from .profile import load_profile
    profile = load_profile(a.project)
    if not address.is_loopback and profile.data["hardware"]["backend"] != "mock":
        raise PermissionError("真实后端只允许回环绑定，不能用 --unsafe-bind 覆盖")
    import uvicorn
    from .server import State, create_app
    state = State(profile, allow_hardware=a.allow_hardware, projects_root=a.projects_root)
    app = create_app(state)
    url_host = f"[{address}]" if address.version == 6 else str(address)
    print(f"ROSys 工作台: http://{url_host}:{a.port}/#token={state.ui_token}", flush=True)
    print(f"AI/MCP 只读令牌（设置为 ROSYS_AI_TOKEN）: {state.ai_token}", flush=True)
    backend = state.controller.backend.name
    enabled = bool(state.controller.status()["hardware_allowed"])
    note = "（真实动作可用；仍需逐项确认）" if enabled else "（真实硬件动作禁用）"
    print(f"后端: {backend}{note}", flush=True)
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")
    return 0
