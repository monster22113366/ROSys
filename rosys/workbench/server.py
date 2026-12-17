"""ROSys workbench server (FastAPI). Local only, token-authenticated.

Security model
- Binds 127.0.0.1 by default; non-loopback binds are refused unless --unsafe-bind.
- Two random tokens per server start: UI (full) and AI (read-only + proposals).
  HTTP: "Authorization: Bearer <token>". WebSocket: "?token=" plus an Origin check.
- Every control action needs a one-time confirmation token issued to the UI.
  The AI token can only *propose* an action; a human approves it in the UI.
- Imported files are data only; nothing in them is executed or triggers actions.
- Tokens are never written to disk or into the repository.
"""
import asyncio
import json
import secrets
import time
import queue
import threading
from contextvars import ContextVar
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles

from rosys import __version__
from .control import ACTIONS, NOT_SAFETY, Controller
from .pipeline import Pipeline
from .profile import Profile, load_profile
from .projects import Projects
from . import deployment
from .store import Store
from .terminal import TerminalManager

API = "/api/v1"
STATIC = Path(__file__).resolve().parent / "static"
LAYOUT_MODEL = "rosys.layout/1"
AI_READ_TOOLS = ("project", "experiments", "status", "memory_summary", "memory_lookup", "profile_stats")
AI_TOOL_DETAILS = {
    "project": ("当前工程、配置路径及文件检查", "无", "工程描述"),
    "experiments": ("当前工程实验索引", "无", "实验列表"),
    "status": ("工作台操作及采集状态", "无", "状态对象"),
    "memory_summary": ("静态内存摘要", "name", "区域统计摘要"),
    "memory_lookup": ("按地址反查静态内存对象", "name, address, space（可选）", "区域、Section 和符号"),
    "profile_stats": ("动态性能函数统计", "name", "函数统计对象"),
    "propose_action": ("提交人工审批提议", "action, reason", "提议记录"),
}
PROPOSAL_TTL_S = 600


def expire_proposals(proposals, now):
    for item in proposals.values():
        if item["status"] == "pending" and now >= item["expires"]:
            item.update(status="expired", error="已超过审批有效期")


class ProjectState:
    def __init__(self, profile, allow_hardware=False, backend=None):
        self.profile = profile
        self.pipeline = Pipeline()
        self.controller = Controller(profile, self.pipeline, backend, allow_hardware)
        self.store = Store(profile)
        self.proposals = {}
        self.motion_cache = {}
        self.reviewed_deployment = None
        self.layout_path = profile.output("analysis").parent / "workbench_layout.json"


class State:
    def __init__(self, profile_path, allow_hardware=False, backend=None, detach_grace_s=30.0, shell=None,
                 projects_root=None):
        profile = profile_path if isinstance(profile_path, Profile) else load_profile(profile_path)
        self.active = ProjectState(profile, allow_hardware, backend)
        self.contexts = {profile.path: self.active}
        self.local = ContextVar("rosys_project", default=None)
        self.selection_lock = threading.RLock()
        self.registry = Projects(projects_root, profile)
        self.terminals = TerminalManager(profile.root, detach_grace_s, shell)
        self.ui_token = secrets.token_urlsafe(24)
        self.ai_token = secrets.token_urlsafe(24)

    def __getattr__(self, key):
        return getattr(self.local.get() or self.active, key)

    def activate(self, profile):
        with self.selection_lock:
            current = self.active
            if current.controller.busy or current.pipeline.running:
                raise RuntimeError("请等待当前工程任务结束并停止采集后切换")
            previous = self.contexts.get(profile.path)
            if previous is None or previous.profile.sha256 != profile.sha256:
                self.contexts[profile.path] = ProjectState(profile)
            self.active = self.contexts[profile.path]
            return profile.public()


def create_app(state: State, allowed_origins=()):
    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            # Closing the server must cancel operations and wait for every owned child and capture.
            try:
                for context in state.contexts.values():
                    await asyncio.to_thread(context.controller.shutdown)
            finally:
                state.terminals.shutdown()

    app = FastAPI(title="ROSys Workbench", version=__version__, docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.rosys = state

    @app.middleware("http")
    async def security_headers(request, call_next):
        context = state.active
        key = state.local.set(context)
        try:
            requested = request.headers.get("X-ROSys-Project")
            if requested and requested != context.profile.sha256 and request.url.path not in {API + "/projects/activate", API + "/project", API + "/projects"}:
                return JSONResponse({"error": "工程已切换，请刷新项目上下文"}, status_code=409)
            response = await call_next(request)
        finally:
            state.local.reset(key)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    def role(request: Request):
        auth = request.headers.get("authorization", "")
        token = auth[7:] if auth.lower().startswith("bearer ") else None
        if token and secrets.compare_digest(token, state.ui_token):
            return "ui"
        if token and secrets.compare_digest(token, state.ai_token):
            return "ai"
        raise HTTPException(401, "缺少或无效的访问令牌")

    def ui_only(r=Depends(role)):
        if r != "ui":
            raise HTTPException(403, "该操作只允许工作台界面（人工）执行")
        return r

    def ws_ok(ws: WebSocket):
        token = ws.query_params.get("token", "")
        origin = ws.headers.get("origin")
        host = ws.headers.get("host", "")
        same = origin in (None, f"http://{host}") or origin in allowed_origins
        return same and secrets.compare_digest(token, state.ui_token)

    @app.exception_handler(ValueError)
    async def value_error(_, exc):
        return JSONResponse({"error": str(exc)}, 400)

    @app.exception_handler(PermissionError)
    async def perm_error(_, exc):
        return JSONResponse({"error": str(exc)}, 403)

    @app.exception_handler(FileNotFoundError)
    async def nf_error(_, exc):
        return JSONResponse({"error": str(exc)}, 404)

    @app.exception_handler(FileExistsError)
    async def exists_error(_, exc):
        return JSONResponse({"error": str(exc)}, 409)

    @app.exception_handler(RuntimeError)
    async def conflict(_, exc):
        return JSONResponse({"error": str(exc)}, 409)

    @app.get(API + "/health")
    def health():
        return dict(ok=True, version=__version__)

    @app.get(API + "/project")
    def project(r=Depends(role)):
        return state.profile.public()

    @app.get(API + "/status")
    def status(r=Depends(role)):
        return state.controller.status()

    @app.get(API + "/experiments")
    def experiments(r=Depends(role)):
        return state.store.list()

    # ---- control (UI only) ----
    @app.post(API + "/actions/{action}/confirm")
    def confirm(action: str, r=Depends(ui_only)):
        return state.controller.request_confirmation(action)

    @app.post(API + "/actions/{action}")
    async def act(action: str, request: Request, r=Depends(ui_only)):
        body = await request.json() if await request.body() else {}
        with state.selection_lock:
            if state.controller is not state.active.controller:
                raise RuntimeError("工程已切换，需重新确认操作")
            op = state.controller.submit(action, body.get("confirm"))
        return dict(op.public(), note=NOT_SAFETY if action.startswith("capture") else None)

    @app.get(API + "/operations/{op_id}")
    def operation(op_id: str, r=Depends(role)):
        op = state.controller.ops.get(op_id)
        if not op:
            raise HTTPException(404, "无此操作")
        return op.public()

    @app.post(API + "/operations/{op_id}/cancel")
    def cancel(op_id: str, r=Depends(ui_only)):
        try:
            return state.controller.cancel(op_id).public()
        except KeyError:
            raise HTTPException(404, "无此操作") from None

    # ---- AI interface: read-only tools + proposals ----
    @app.get(API + "/ai/tools")
    def ai_tools(r=Depends(role)):
        return dict(model="rosys.ai/1", read=list(AI_READ_TOOLS), propose=sorted(ACTIONS),
                    transport="stdio", project=state.profile.data["name"], token_configured=bool(state.ai_token),
                    tools=[dict(name=name, summary=fields[0], args=fields[1], returns=fields[2],
                                permission="proposal" if name=="propose_action" else "read")
                           for name,fields in AI_TOOL_DETAILS.items()],
                    policy="提议只进入待确认队列；只有工作台界面中的人工确认才会执行。")

    @app.post(API + "/ai/query")
    async def ai_query(request: Request, r=Depends(role)):
        body = await request.json()
        tool, args = body.get("tool"), body.get("args") or {}
        if tool not in AI_READ_TOOLS:
            raise HTTPException(400, f"未知或不允许的只读工具 {tool!r}")
        return dict(tool=tool, result=_read_tool(state, tool, args))

    @app.post(API + "/ai/propose")
    async def ai_propose(request: Request, r=Depends(role)):
        body = await request.json()
        action = body.get("action")
        if action not in ACTIONS:
            raise HTTPException(400, f"未知动作 {action!r}")
        with state.selection_lock:
            if state.profile is not state.active.profile:
                raise RuntimeError("工程已切换")
            now = time.time()
            reason = str(body.get("reason", "")).strip()[:500]
            expire_proposals(state.proposals, now)
            for existing in state.proposals.values():
                if existing["status"]=="pending" and (existing["action"],existing["reason"],existing["by"])==(action,reason,r):
                    return existing
            pid = secrets.token_hex(6)
            state.proposals[pid] = dict(id=pid, action=action, reason=reason, by=r, project=state.profile.data["name"],
                                        created=now, expires=now+PROPOSAL_TTL_S, status="pending")
            return state.proposals[pid]

    @app.get(API + "/ai/proposals")
    def proposals(r=Depends(role)):
        with state.selection_lock:
            expire_proposals(state.proposals, time.time())
            operations={o["id"]:o for o in state.controller.status()["operations"]}
            return [dict(p, result=operations.get(p.get("operation"))) for p in state.proposals.values()]

    @app.post(API + "/ai/proposals/{pid}/{decision}")
    def decide(pid: str, decision: str, r=Depends(ui_only)):
        with state.selection_lock:
            expire_proposals(state.proposals, time.time())
            p = state.proposals.get(pid)
            if not p or p["status"] != "pending" or decision not in ("approve", "reject"):
                raise HTTPException(400, "提议不存在、已处理或决定无效")
            if decision == "reject":
                p["status"] = "rejected"
                return p
            if state.controller is not state.active.controller:
                raise RuntimeError("工程已切换，需重新确认操作")
            c = state.controller.request_confirmation(p["action"])
            op = state.controller.submit(p["action"], c["token"])
            p.update(status="approved", operation=op.id)
            return p

    @app.get(API + "/projects")
    def projects(r=Depends(role)):
        return dict(projects=state.registry.list(), active=str(state.profile.path),
                    scope=str(state.registry.root) if state.registry.root else None)

    @app.post(API + "/projects/activate")
    def select_project(body: dict, r=Depends(ui_only)):
        return state.activate(state.registry.load(body.get("id")))

    @app.get(API + "/project/directories")
    def directories(path: str | None = None, r=Depends(ui_only)):
        return state.registry.browse(path)

    @app.get(API + "/project/scan-directory")
    def scan_directory(path: str, r=Depends(ui_only)):
        return deployment.scan(state.registry.directory(path))

    @app.post(API + "/project/register")
    def register_directory(body: dict, r=Depends(ui_only)):
        with state.selection_lock:
            return state.registry.register(body.get("path"),body.get("label"))

    @app.post(API + "/projects/{key}")
    def put_project(key: str, body: dict, r=Depends(ui_only)):
        mode = body.get("operation")
        if mode not in ("create", "edit", "import", "fixture"):
            raise ValueError("未知工程操作")
        with state.selection_lock:
            folder = state.registry.load(key).root if mode=="edit" else state.registry.path(key)
            active = state.active
            if active.profile.root == folder and (active.controller.busy or active.pipeline.running):
                raise RuntimeError("工程操作正在运行")
            result = state.registry.save(key, body.get("settings", {}), mode)
            if folder == active.profile.root:
                state.activate(state.registry.load(key))
            return result

    @app.delete(API + "/projects/{key}")
    def remove_project(key: str, r=Depends(ui_only)):
        with state.selection_lock:
            if state.registry.load(key).path == state.active.profile.path:
                raise RuntimeError("请先切换到另一个工程")
            state.registry.remove(key)
        return dict(removed=True)

    @app.post(API + "/open-directory")
    def open_directory(body: dict, r=Depends(ui_only)):
        import os
        import subprocess
        path = state.profile.root if body.get("kind") is None else state.store.path(body["kind"], body.get("name"))
        if not path.is_dir():
            raise FileNotFoundError(path)
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            raise ValueError(f"当前后端没有桌面会话。目录：{path}")
        subprocess.Popen(["xdg-open", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return dict(path=str(path))

    @app.get(API + "/project/scan")
    def scan_project(r=Depends(ui_only)):
        return deployment.scan(state.profile.root,build_settings())

    def probe_root():
        from hashlib import sha256
        return deployment.safe(state.registry.root,".cmake-probes/"+sha256(str(state.profile.path).encode()).hexdigest()[:16])

    def build_settings():
        settings=state.profile.data["build"].copy()
        configured=settings["directory"]
        if configured:
            root=state.profile.root
            path=(root/configured).resolve()
            probes=probe_root() if state.registry.root else None
            if not path.is_relative_to(root) and not (probes and path.is_relative_to(probes)):
                raise PermissionError("构建目录须位于该工程或 ROSys 管理的独立配置目录")
        return settings

    def deployment_root(write=False):
        root = state.profile.root
        scope = state.registry.root
        row=next((x for x in state.registry.list() if x.get("path")==str(state.profile.path)),None)
        if row is None or row.get("root")!=str(root):
            raise PermissionError("工程未注册或根目录已变化")
        if write:
            protected=(Path.home()/"Projects/ROSys",Path.home()/"Projects/ELECT/my_project/dog_monster/dog_test",
                       Path.home()/"Projects/ELECT/my_project/CODE/vscode/STM32/gd32f470vet6_cmake_test_1")
            if any(root.is_relative_to(path.resolve()) for path in protected):
                raise PermissionError("指定参考工程仅可读取")
            if scope is None or root == state.registry.primary.root:
                raise PermissionError("只允许对已注册的独立工程执行变更")
            require_idle()
        return root

    @app.post(API + "/project/configure")
    def configure_project(body: dict,r=Depends(ui_only)):
        from . import cmake
        import tempfile
        with state.selection_lock:
            if body.get("confirmed") is not True:
                raise PermissionError("需要显式确认运行工程的 CMake 配置脚本")
            root=deployment_root(write=True)
            settings=build_settings()
            probes=probe_root()
            probes.mkdir(parents=True,exist_ok=True)
            output=Path(tempfile.mkdtemp(prefix="configure-",dir=probes))
            log=cmake.run(cmake.configure(root,output,settings),root)
            return dict(ok=log["exit_code"]==0,log=log,
                        scan=deployment.scan(root,settings|{"directory":str(output)}) if log["exit_code"]==0 else None,
                        directory=str(output))

    @app.get(API + "/deployment/preview")
    def deployment_preview(modules: str = "o01,o04", r=Depends(ui_only)):
        with state.selection_lock:
            if state.profile is not state.active.profile:
                raise RuntimeError("工程已切换")
            preview=deployment.plan(deployment_root(),modules.split(","),build_settings(),state.profile.sha256)[0]
            state.active.reviewed_deployment=preview["id"] if not preview["conflicts"] else None
            return preview

    @app.post(API + "/deployment/{action}")
    def deployment_change(action: str, body: dict, r=Depends(ui_only)):
        with state.selection_lock:
            if state.profile is not state.active.profile:
                raise RuntimeError("工程已切换")
            if body.get("confirmed") is not True:
                raise PermissionError("需要界面明确确认")
            root = deployment_root(write=True)
            if action == "apply":
                plan_id=body.get("plan_id")
                if not plan_id or plan_id!=state.active.reviewed_deployment:
                    raise RuntimeError("需要重新预览并确认当前计划")
                state.active.reviewed_deployment=None
                return deployment.apply(root,plan_id,body.get("modules",("o01","o04")),build_settings(),state.profile.sha256)
            if action == "rollback":
                return deployment.rollback(root)
            if action == "verify":
                return deployment.combinations(root,build_settings())
            raise ValueError("未知部署操作")

    # ---- data ----
    @app.post(API + "/memory/analyze")
    def memory_analyze(body: dict | None = None, r=Depends(ui_only)):
        from datetime import datetime, timezone
        from rosys.memory import analyze, write_report
        profile = state.profile
        if body and body.get("elf") and body.get("map"):
            def local(key):
                if not body.get(key):
                    return None
                path = (profile.root / body[key]).resolve()
                if not path.is_relative_to(profile.root) or not path.is_file():
                    raise ValueError(f"{key} 须为工程范围内普通文件")
                return path
            report = analyze(elf=local("elf"), map_path=local("map"), chip=local("chip") or profile.resolve("chip"), root=profile.root)
        else:
            with _o02_config_file(profile) as config:
                report = analyze(config)
        out = state.profile.output("memory_reports") / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        write_report(report, out)
        state.store.mark_managed("memory_reports",out.name)
        return dict(name=out.name, complete=report["complete"])

    @app.get(API + "/memory/{name}")
    def memory(name: str, r=Depends(role)):
        return FileResponse(state.store.artifact("memory_reports", name, "memory.json"), media_type="application/json")

    def model_override(alternate):
        return state.layout_path.parent / ("rigid-model.json" if alternate else "project-model.json")

    def model_path(alternate):
        override=model_override(alternate)
        if override.is_file():
            return override
        configured=state.profile.resolve("motion","alternate" if alternate else "robot")
        if alternate and configured is None:
            return Path(__file__).resolve().parents[1]/"assets/robots/rigid.json"
        return configured

    @app.get(API + "/motion/config")
    def motion_config(alternate: bool=False, r=Depends(role)):
        from rosys.motion.robot import DEFAULT_ROBOT
        path=model_path(alternate)
        return json.loads((path or DEFAULT_ROBOT).read_text())

    @app.put(API + "/motion/config")
    def save_motion_config(body: dict, alternate: bool=False, r=Depends(ui_only)):
        import tempfile
        from rosys.motion.trace import Renderer
        raw=json.dumps(body,ensure_ascii=False,allow_nan=False)
        if len(raw.encode())>1024*1024:
            raise ValueError("模型配置不能超过 1 MiB")
        with state.selection_lock:
            require_idle()
            path=model_override(alternate)
            path.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,suffix=".json",delete=False) as file:
                file.write(raw)
            candidate=Path(file.name)
            try:
                renderer=Renderer(candidate)
                candidate.replace(path)
            finally:
                candidate.unlink(missing_ok=True)
            state.motion_cache.clear()
            return dict(robot=renderer.robot,scene=renderer.scene)

    @app.get(API + "/motion/scene")
    def motion_scene(alternate: bool = False, r=Depends(role)):
        from rosys.motion.trace import Renderer
        renderer = Renderer(model_path(alternate))
        return dict(scene=renderer.scene, robot=renderer.robot,groups=sorted(renderer.groups),
                    mapping=renderer.rigid,curves=renderer.curve_schema())

    @app.get(API + "/motion/{name}")
    def motion(name: str, alternate: bool = False, r=Depends(role)):
        from rosys.motion.trace import build_trace, dumps
        path = state.store.path("captures", name)
        key = (name, alternate, max((p.stat().st_mtime_ns for p in path.rglob("*") if p.is_file()), default=0))
        if key not in state.motion_cache:
            robot = model_path(alternate)
            state.motion_cache.clear()
            state.motion_cache[key] = dumps(build_trace(path, robot))
        return JSONResponse(content=json.loads(state.motion_cache[key]))

    @app.get(API + "/analysis/{name}/profile")
    def profile_report(name: str, r=Depends(role)):
        return FileResponse(state.store.artifact("analysis", name, "profile.json"), media_type="application/json")

    @app.get(API + "/analysis/{name}/perfetto")
    def performance_trace(name: str, r=Depends(role)):
        from rosys.profiler.perfetto import export
        profile=json.loads(state.store.artifact("analysis", name, "profile.json").read_text())
        return JSONResponse(export(profile))

    @app.get(API + "/artifacts/{kind}/{name}/{rel:path}")
    def artifact(kind: str, name: str, rel: str, r=Depends(ui_only)):
        path = state.store.artifact(kind, name, rel)
        return FileResponse(path, media_type="application/octet-stream", filename=path.name,
                            headers={"Content-Security-Policy": "sandbox; default-src 'none'"})

    @app.get(API + "/telemetry/catalog")
    def telemetry_schema(name: str | None = None, r=Depends(role)):
        from .telemetry import catalog
        path = state.store.path("captures", name) if name else state.profile.resolve("telemetry", "schema")
        return catalog(path) if path else []

    @app.get(API + "/telemetry/{name}/series")
    def telemetry_series(name: str, fields: str, start: int | None = None, end: int | None = None, relative: bool = False, r=Depends(role)):
        from .telemetry import series
        selected = fields.split(",") if fields else []
        if len(selected) > 384:
            raise ValueError("每次最多选择 384 个信号")
        return series(state.store.path("captures", name), selected, start, end, relative=relative)

    @app.get(API + "/telemetry/{name}/report")
    def telemetry_report(name: str, r=Depends(role)):
        from .telemetry import report_data
        directory = state.store.path("captures", name)
        meta = json.loads(state.store.artifact("captures",name,"metadata.json").read_text())
        return report_data(directory,meta)

    @app.post(API + "/telemetry/select")
    def telemetry_select(body: dict, r=Depends(ui_only)):
        with state.selection_lock:
            if state.controller is not state.active.controller or state.controller.busy or state.pipeline.running:
                raise RuntimeError("工程已切换或采集正在进行")
            name = body.get("name")
            if name:
                state.store.artifact("captures", name, "raw.bin")
            state.pipeline.selection = name
        return dict(selected=name)

    def reprocess(directory, make_archive=True):
        from .pipeline import load_o01_protocol, load_o01_session
        from .telemetry import finalize
        tools = state.profile.resolve("telemetry", "tools")
        if not tools:
            raise ValueError("工程须配置 telemetry.tools")
        meta = json.loads((directory / "metadata.json").read_text())
        schema = json.loads((directory / "schema.json").read_text())
        if meta.get("import_format") == "dog_test-telemetry-v1" or meta.get("transport") == "rtt-tcp":
            session = load_o01_session(tools)
            decoder = lambda: session(schema, meta)
        else:
            protocol = load_o01_protocol(tools)
            decoder = lambda: protocol.SchemaDecoder(schema)
        managed=make_archive and state.store.owns("captures",directory.name)
        return finalize(directory,meta,decoder,make_archive=managed,store=state.store if managed else None,force=True)

    @app.post(API + "/telemetry/{name}/reanalyze")
    def telemetry_reanalyze(name: str, r=Depends(ui_only)):
        with state.selection_lock:
            if state.controller is not state.active.controller or state.pipeline.running:
                raise RuntimeError("工程已切换或采集正在进行")
            return reprocess(state.store.path("captures",name))

    @app.post(API + "/experiments/rename")
    def experiment_rename(body: dict, r=Depends(ui_only)):
        with state.selection_lock:
            require_idle()
            return state.store.rename(body.get("kind"),body.get("name"),body.get("label"))

    def require_idle():
        if state.controller is not state.active.controller or state.controller.busy or state.pipeline.running:
            raise RuntimeError("工程已切换或任务正在进行")

    @app.post(API + "/experiments/remove")
    def experiment_remove(body: dict, r=Depends(ui_only)):
        with state.selection_lock:
            require_idle()
            mode=body.get("mode")
            if mode not in ("hide","delete") or body.get("confirmed") is not True:
                raise ValueError("需要确认移除方式")
            items=body.get("items")
            result=state.store.remove(items,delete=mode=="delete")
            if any(item["kind"]=="captures" and item["name"]==state.pipeline.selection for item in items):
                state.pipeline.selection=None
            return result

    @app.get(API + "/export/{kind}/{name}")
    def export(kind: str, name: str, r=Depends(ui_only)):
        path = state.store.export(kind, name)
        def cleanup():
            path.unlink(missing_ok=True)
            path.parent.rmdir()
        return FileResponse(path, media_type="application/zip", filename=path.name, background=BackgroundTask(cleanup))

    @app.post(API + "/import")
    async def import_zip(file: UploadFile = File(...), r=Depends(ui_only)):
        import tempfile
        with tempfile.TemporaryDirectory(prefix="rosys-upload-") as directory:
            filename = Path(file.filename or "capture.zip").name
            target = Path(directory) / (filename if filename not in ("", ".", "..") else "capture.zip")
            with target.open("xb") as tmp:
                size = 0
                while chunk := await file.read(1 << 20):
                    size += len(chunk)
                    if size > 2 * 1024 ** 3:
                        raise HTTPException(413, "文件过大")
                    tmp.write(chunk)
            def prepare(directory):
                if not state.profile.resolve("telemetry", "tools"):
                    return
                reprocess(directory, make_archive=False)
            return await asyncio.to_thread(state.store.import_zip, target, prepare_legacy=prepare)

    @app.get(API + "/layout")
    def get_layout(r=Depends(role)):
        if state.layout_path.is_file():
            data = json.loads(state.layout_path.read_text())
            if data.get("model") == LAYOUT_MODEL:
                return data
        return dict(model=LAYOUT_MODEL, layout=None)

    @app.put(API + "/layout")
    async def put_layout(request: Request, r=Depends(ui_only)):
        body = await request.json()
        if body.get("model") != LAYOUT_MODEL or not isinstance(body.get("layout"), dict):
            raise HTTPException(400, f"布局必须是 {LAYOUT_MODEL} 且包含 layout 对象")
        raw = json.dumps(body, ensure_ascii=False)
        if len(raw) > 1_000_000:
            raise HTTPException(413, "布局过大")
        state.layout_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = state.layout_path.with_suffix(".tmp")
        tmp.write_text(raw)
        tmp.replace(state.layout_path)
        return dict(saved=True)

    # ---- terminals ----
    @app.post(API + "/terminals")
    async def new_terminal(request: Request, r=Depends(ui_only)):
        body = await request.json() if await request.body() else {}
        cwd = body.get("cwd")
        s = state.terminals.create(state.profile.root / cwd if cwd else None, body.get("cols", 100),
                                   body.get("rows", 30), root=state.profile.root, persistent=body.get("persistent") is True)
        return s.public()

    @app.get(API + "/terminals")
    def list_terminals(r=Depends(ui_only)):
        return [s.public() for s in list(state.terminals.sessions.values())]

    @app.delete(API + "/terminals/{sid}")
    def close_terminal(sid: str, r=Depends(ui_only)):
        return dict(exit_code=state.terminals.close(sid))

    @app.websocket(API + "/terminals/{sid}/ws")
    async def terminal_ws(ws: WebSocket, sid: str):
        if not ws_ok(ws):
            await ws.close(code=4401)
            return
        try:
            s = state.terminals.get(sid)
        except KeyError:
            await ws.close(code=4404)
            return
        await ws.accept()
        s.attach()
        loop = asyncio.get_running_loop()

        async def pump():
            cursor = 0
            while True:
                if s.persistent:
                    data, cursor = s.history(cursor)
                    if not data and not s.alive():
                        data = None
                    if data == b"":
                        await asyncio.sleep(.04)
                else:
                    data = await loop.run_in_executor(None, s.read, 0.1)
                if data is None:
                    await ws.send_text(json.dumps(dict(type="exit", code=s.exit_code if not s.alive() else None)))
                    return
                if data:
                    await ws.send_bytes(data)
        reader = asyncio.create_task(pump())
        try:
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes"):
                    await asyncio.to_thread(s.write, msg["bytes"][:65536])
                elif msg.get("text"):
                    ctl = json.loads(msg["text"])
                    if ctl.get("type") == "resize":
                        s.resize(ctl["cols"], ctl["rows"])
                    elif ctl.get("type") == "input":
                        await asyncio.to_thread(s.write, ctl["data"].encode()[:65536])
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            reader.cancel()
            s.detach()

    # ---- live telemetry ----
    @app.websocket(API + "/live")
    async def live(ws: WebSocket):
        if not ws_ok(ws):
            await ws.close(code=4401)
            return
        await ws.accept()
        session = state.pipeline.session
        if session is None or not session.running:
            status = state.pipeline.public()
            await ws.send_text(json.dumps(dict(type="end" if status else "idle", capture=status)))
            await ws.close()
            return
        try:
            capacity = int(ws.query_params.get("queue", 512))
        except ValueError:
            await ws.close(code=4400)
            return
        renderer = motion_state = None
        if ws.query_params.get("motion") == "1":
            from rosys.motion.state import live_source
            from rosys.motion.trace import Renderer
            motion_state = live_source({g["name"]:g.get("hz") for g in session.schema["groups"]},
                                       clock_domain=session.meta.get("clock_domain"))
            try:
                renderer = Renderer(model_path(ws.query_params.get("alternate") == "1"))
            except (ValueError, OSError) as exc:
                await ws.send_text(json.dumps(dict(type="error", message=str(exc))))
                await ws.close(code=4400)
                return
        sub = session.subscribe(capacity)
        latest_gap = {}
        last_frame_host = last_attitude_host = time.monotonic()
        waiting = False
        if motion_state is not None:
            mapping = renderer.rigid or {"source_group":"imu"}
            attitude_group = mapping["source_group"]
            from rosys.motion.state import staleness_limit
            host_timeout = staleness_limit(next((g.get("hz") for g in session.schema["groups"]
                                                   if g["name"]==attitude_group),None))/1e6
        try:
            while session.running or not sub.q.empty():
                batch = []
                attitude_received=False
                deadline = time.monotonic() + 0.05
                while time.monotonic() < deadline and len(batch) < 200:
                    try:
                        batch.append(sub.q.get_nowait())
                    except queue.Empty:
                        await asyncio.sleep(0.01)
                if batch:
                    message = dict(type="frames", frames=batch, dropped=sub.dropped, source=session.meta.get("source"))
                    if motion_state is not None:
                        stamps, accepted = set(), set()
                        last_frame_host=time.monotonic()
                        for frame in batch:
                            stamp, group = frame["t_us"], frame["group"]
                            if stamp is None:
                                continue
                            try:
                                motion_state.push(group, stamp, frame["fields"])
                            except ValueError:
                                continue
                            accepted.add((stamp,group))
                            if group==attitude_group:
                                last_attitude_host=last_frame_host
                                attitude_received=True
                            if group in renderer.groups:
                                stamps.add(stamp)
                        collected=[]
                        for stamp,group in sorted(accepted):
                            for row in renderer.curve_gaps(motion_state,stamp):
                                key=(row["group"],row["name"])
                                if row["t"]>latest_gap.get(key,float("-inf")):
                                    latest_gap[key]=row["t"]
                                    collected.append(row)
                                    stamps.add(stamp)
                            collected.extend(renderer.curve_values(motion_state,stamp,group))
                        message["poses"] = [dict(t=t, **renderer.sample(motion_state,t)) for t in sorted(stamps)]
                        message.update(motion_series=collected,time_origin_us=session.time_origin_us)
                    await ws.send_text(json.dumps(message, allow_nan=False))
                if motion_state is not None:
                    missing=(not session.record_done.is_set() and not attitude_received
                             and time.monotonic()-last_attitude_host>host_timeout)
                    if missing!=waiting:
                        waiting=missing
                        await ws.send_text(json.dumps(dict(type="motion_waiting",missing=missing,
                                                           stream_silent=time.monotonic()-last_frame_host>host_timeout)))
            await ws.send_text(json.dumps(dict(type="end", dropped=sub.dropped, capture=session.public())))
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            session.unsubscribe(sub)

    if STATIC.is_dir():
        app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
    return app


@contextmanager
def _o02_config_file(profile):
    import tempfile
    with tempfile.TemporaryDirectory(prefix="rosys-o02-") as directory:
        path = Path(directory) / "o02_config.json"
        path.write_text(json.dumps(profile.o02_config(), ensure_ascii=False, indent=2))
        yield path



def _read_tool(state, tool, args):
    if tool == "project":
        return state.profile.public()
    if tool == "experiments":
        return state.store.list()
    if tool == "status":
        return state.controller.status()
    if tool in ("memory_summary", "memory_lookup"):
        from rosys.memory import lookup, read_report, summary
        report = read_report(state.store.path("memory_reports", args["name"]) / "memory.json")
        if tool == "memory_summary":
            return summary(report)
        address = int(str(args["address"]), 0)
        return lookup(report, address, args.get("space", "vma"))
    if tool == "profile_stats":
        return json.loads((state.store.path("analysis", args["name"]) / "profile.json").read_text())["stats"]
    raise ValueError(tool)
