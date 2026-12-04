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
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from rosys import __version__
from .control import ACTIONS, NOT_SAFETY, Controller
from .pipeline import Pipeline
from .profile import Profile, load_profile
from .store import Store
from .terminal import TerminalManager

API = "/api/v1"
STATIC = Path(__file__).resolve().parent / "static"
LAYOUT_MODEL = "rosys.layout/1"
AI_READ_TOOLS = ("project", "experiments", "status", "memory_summary", "memory_lookup", "profile_stats")


class State:
    def __init__(self, profile_path, allow_hardware=False, backend=None, detach_grace_s=30.0, shell=None):
        self.profile = profile_path if isinstance(profile_path, Profile) else load_profile(profile_path)
        self.pipeline = Pipeline()
        self.controller = Controller(self.profile, self.pipeline, backend, allow_hardware)
        self.store = Store(self.profile)
        self.terminals = TerminalManager(self.profile.root, detach_grace_s, shell)
        self.ui_token = secrets.token_urlsafe(24)
        self.ai_token = secrets.token_urlsafe(24)
        self.proposals = {}
        self.motion_cache = {}
        self.layout_path = self.profile.output("analysis").parent / "workbench_layout.json"


def create_app(state: State, allowed_origins=()):
    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            # Closing the server must cancel operations and wait for every owned child and capture.
            try:
                await asyncio.to_thread(state.controller.shutdown)
            finally:
                state.terminals.shutdown()

    app = FastAPI(title="ROSys Workbench", version=__version__, docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.rosys = state

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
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
        pid = secrets.token_hex(6)
        state.proposals[pid] = dict(id=pid, action=action, reason=str(body.get("reason", ""))[:500], by=r,
                                    created=time.time(), status="pending")
        return state.proposals[pid]

    @app.get(API + "/ai/proposals")
    def proposals(r=Depends(role)):
        return list(state.proposals.values())

    @app.post(API + "/ai/proposals/{pid}/{decision}")
    def decide(pid: str, decision: str, r=Depends(ui_only)):
        p = state.proposals.get(pid)
        if not p or p["status"] != "pending" or decision not in ("approve", "reject"):
            raise HTTPException(400, "提议不存在、已处理或决定无效")
        p["status"] = decision + "d"
        if decision == "reject":
            return p
        c = state.controller.request_confirmation(p["action"])
        op = state.controller.submit(p["action"], c["token"])
        p["operation"] = op.id
        return p

    # ---- data ----
    @app.post(API + "/memory/analyze")
    def memory_analyze(r=Depends(ui_only)):
        from datetime import datetime, timezone
        from rosys.memory import analyze, write_report
        report = analyze(_o02_config_file(state.profile))
        out = state.profile.output("memory_reports") / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        write_report(report, out)
        return dict(name=out.name, complete=report["complete"])

    @app.get(API + "/memory/{name}")
    def memory(name: str, r=Depends(role)):
        return FileResponse(state.store.path("memory_reports", name) / "memory.json", media_type="application/json")

    @app.get(API + "/motion/{name}")
    def motion(name: str, r=Depends(role)):
        from rosys.motion.trace import build_trace, dumps
        path = state.store.path("captures", name)
        key = (name, max(p.stat().st_mtime_ns for p in path.rglob("*") if p.is_file()))
        if key not in state.motion_cache:
            robot = state.profile.resolve("motion", "robot")
            state.motion_cache = {key: dumps(build_trace(path, robot))}
        return JSONResponse(content=json.loads(state.motion_cache[key]))

    @app.get(API + "/analysis/{name}/profile")
    def profile_report(name: str, r=Depends(role)):
        return FileResponse(state.store.path("analysis", name) / "profile.json", media_type="application/json")

    @app.get(API + "/export/{kind}/{name}")
    def export(kind: str, name: str, r=Depends(ui_only)):
        path = state.store.export(kind, name)
        return FileResponse(path, media_type="application/zip", filename=path.name)

    @app.post(API + "/import")
    async def import_zip(file: UploadFile = File(...), r=Depends(ui_only)):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
            size = 0
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > 2 * 1024 ** 3:
                    raise HTTPException(413, "文件过大")
                tmp.write(chunk)
        try:
            return state.store.import_zip(tmp.name)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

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
        s = state.terminals.create(state.profile.root / cwd if cwd else None, body.get("cols", 100), body.get("rows", 30))
        return s.public()

    @app.get(API + "/terminals")
    def list_terminals(r=Depends(ui_only)):
        return [s.public() for s in state.terminals.sessions.values()]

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
        s.detached_since = None
        loop = asyncio.get_running_loop()

        async def pump():
            while True:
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
                    s.write(msg["bytes"])
                elif msg.get("text"):
                    ctl = json.loads(msg["text"])
                    if ctl.get("type") == "resize":
                        s.resize(ctl["cols"], ctl["rows"])
                    elif ctl.get("type") == "input":
                        s.write(ctl["data"].encode())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            reader.cancel()
            s.detached_since = time.time()

    # ---- live telemetry ----
    @app.websocket(API + "/live")
    async def live(ws: WebSocket):
        if not ws_ok(ws):
            await ws.close(code=4401)
            return
        await ws.accept()
        session = state.pipeline.session
        if session is None:
            await ws.send_text(json.dumps(dict(type="idle")))
            await ws.close()
            return
        sub = session.subscribe(int(ws.query_params.get("queue", 512)))
        try:
            while session.running or not sub.q.empty():
                batch = []
                deadline = time.monotonic() + 0.05
                while time.monotonic() < deadline and len(batch) < 200:
                    try:
                        batch.append(sub.q.get_nowait())
                    except Exception:
                        await asyncio.sleep(0.01)
                if batch:
                    await ws.send_text(json.dumps(dict(type="frames", frames=batch, dropped=sub.dropped), allow_nan=False))
            await ws.send_text(json.dumps(dict(type="end", dropped=sub.dropped)))
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            session.unsubscribe(sub)

    if STATIC.is_dir():
        app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
    return app


def _o02_config_file(profile):
    """Materialise the O02 view of the profile (absolute paths) next to the analysis outputs."""
    path = profile.output("analysis").parent / "o02_config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(profile.o02_config(), ensure_ascii=False, indent=2))
    return path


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
