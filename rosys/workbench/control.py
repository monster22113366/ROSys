"""Experiment control: build / flash / reset / capture start / capture stop.

Each action is an independent operation with its own state machine:
    pending → running → succeeded | failed | cancelled | timed_out
Actions are mutually exclusive per resource:
    "target" (flash, reset) excludes other target actions AND a running capture start
    "build"  (build)         excludes concurrent builds
    "capture" is a long-lived session; flash/reset are refused while it runs.
Stopping a capture stops data acquisition only. It does NOT stop the robot's
control loop and is NOT a safety stop; the API says so in every response.

Hardware actions need ALL of: backend supports it, profile.hardware.enabled, the server
started with allow_hardware=True, and an explicit per-request confirmation token. In this
delivery only MockBackend is wired; RealBackend refuses every action.
"""
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field

ACTIONS = {"build": "build", "flash": "target", "reset": "target", "capture_start": "capture", "capture_stop": "capture"}
HARDWARE = {"flash", "reset", "capture_start"}
TERMINAL = {"succeeded", "failed", "cancelled", "timed_out", "rejected"}
NOT_SAFETY = "停止采集只停止数据接收，不会停止机器人控制，也不是安全停机。"


class Cancelled(Exception):
    pass


@dataclass
class Operation:
    action: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    state: str = "pending"
    created: float = field(default_factory=time.time)
    started: float | None = None
    finished: float | None = None
    log: list = field(default_factory=list)
    error: str | None = None
    result: dict | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def public(self):
        return dict(id=self.id, action=self.action, state=self.state, created=self.created, started=self.started,
                    finished=self.finished, log=self.log[-200:], error=self.error, result=self.result)

    def emit(self, line):
        self.log.append(dict(t=time.time(), line=str(line)))

    def checkpoint(self):
        if self.cancel_event.is_set():
            raise Cancelled()


class MockBackend:
    """Deterministic simulated toolchain/target. Delays and failures are injectable for tests."""
    name = "mock"

    def __init__(self, delays=None, fail=None, hang=None):
        self.delays = dict(build=0.3, flash=0.4, reset=0.1, capture_start=0.1, capture_stop=0.05) | (delays or {})
        self.fail = set(fail or ())
        self.hang = set(hang or ())
        self.capture_running = False

    def run(self, op, profile, pipeline):
        steps = 10
        for i in range(steps):
            op.checkpoint()
            time.sleep(self.delays[op.action] / steps)
            op.emit(f"[mock] {op.action} {int(100 * (i + 1) / steps)}%")
        while op.action in self.hang:
            op.checkpoint()
            time.sleep(0.02)
        if op.action in self.fail:
            raise RuntimeError(f"[mock] {op.action} 失败（注入的错误）")
        if op.action == "capture_start":
            session = pipeline.start_mock(profile)
            self.capture_running = True
            return dict(capture=session.public(), note="mock 数据源：由 schema 生成的合成 V1 帧，不是 MCU 数据")
        if op.action == "capture_stop":
            stopped = pipeline.stop()
            self.capture_running = False
            return dict(capture=stopped, note=NOT_SAFETY)
        if op.action == "flash":
            return dict(note="[mock] 未连接任何调试器；没有执行烧录")
        if op.action == "reset":
            return dict(note="[mock] 未连接任何调试器；没有执行复位")
        return dict(note="[mock] 未执行真实构建命令", command=profile.data["build"]["command"])


class RealBackend:
    """Placeholder for OpenOCD/cmake. Refuses everything until the hardware acceptance phase."""
    name = "openocd"

    def run(self, op, profile, pipeline):
        raise PermissionError("真实硬件后端在本交付中被禁用（等待 O01 完成后的授权验收）")


class Controller:
    def __init__(self, profile, pipeline, backend=None, allow_hardware=False, timeouts=None, on_change=None):
        self.profile, self.pipeline = profile, pipeline
        self.backend = backend or MockBackend()
        self.allow_hardware = allow_hardware
        self.timeouts = dict(build=profile.data["build"]["timeout_s"], flash=60, reset=10, capture_start=15,
                             capture_stop=10) | (timeouts or {})
        self.ops = {}
        self.busy = {}                     # resource -> op id
        self.lock = threading.Lock()
        self.confirmations = {}            # token -> (action, expires)
        self.on_change = on_change or (lambda op: None)

    # Confirmation: a client must first ask for a token describing exactly one action, then submit it.
    def request_confirmation(self, action, ttl=60):
        if action not in ACTIONS:
            raise ValueError(f"未知动作 {action}")
        token = secrets.token_urlsafe(16)
        self.confirmations[token] = (action, time.time() + ttl)
        return dict(token=token, action=action, expires_in=ttl, hardware=action in HARDWARE,
                    warning=NOT_SAFETY if action == "capture_stop" else None)

    def _gate(self, action, token):
        entry = self.confirmations.pop(token, None) if token else None
        if not entry or entry[0] != action or entry[1] < time.time():
            raise PermissionError("缺少有效的一次性确认令牌（每个动作需单独确认）")
        if action in HARDWARE and self.backend.name != "mock":
            if not (self.allow_hardware and self.profile.data["hardware"]["enabled"]):
                raise PermissionError("硬件动作被禁用：需要 profile.hardware.enabled=true 且服务以 --allow-hardware 启动")
        resource = ACTIONS[action]
        if action in ("flash", "reset") and (self.pipeline.running or "capture" in self.busy):
            raise RuntimeError("采集进行中，禁止烧录/复位；请先停止采集")
        if action == "capture_start" and (self.pipeline.running or "target" in self.busy):
            raise RuntimeError("采集已在运行或目标正被烧录/复位")
        if action == "capture_stop" and not self.pipeline.running and "capture" not in self.busy:
            raise RuntimeError("当前没有运行中的采集")
        if resource in self.busy:
            raise RuntimeError(f"资源 {resource} 正被操作 {self.busy[resource]} 占用")
        return resource

    def submit(self, action, token):
        with self.lock:
            resource = self._gate(action, token)
            op = Operation(action)
            self.ops[op.id] = op
            self.busy[resource] = op.id
        threading.Thread(target=self._run, args=(op, resource), daemon=True, name=f"op-{action}").start()
        return op

    def _run(self, op, resource):
        op.state, op.started = "running", time.time()
        self.on_change(op)
        done = threading.Event()
        outcome = {}

        def work():
            try:
                outcome["result"] = self.backend.run(op, self.profile, self.pipeline)
            except Cancelled:
                outcome["cancelled"] = True
            except Exception as exc:      # backend errors are reported, never raised into the server
                outcome["error"] = f"{type(exc).__name__}: {exc}"
            finally:
                done.set()
        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        if not done.wait(self.timeouts[op.action]):
            op.cancel_event.set()                       # ask the backend to stop
            done.wait(5)
            op.state, op.error = "timed_out", f"超过 {self.timeouts[op.action]} s 未完成"
        elif outcome.get("cancelled"):
            op.state = "cancelled"
        elif "error" in outcome:
            op.state, op.error = "failed", outcome["error"]
        else:
            op.state, op.result = "succeeded", outcome.get("result")
        op.finished = time.time()
        if op.action == "capture_start" and op.state != "succeeded" and self.pipeline.running:
            self.pipeline.stop()                        # never leave a half-started capture behind
        with self.lock:
            self.busy.pop(resource, None)
        self.on_change(op)

    def cancel(self, op_id):
        op = self.ops.get(op_id)
        if op is None:
            raise KeyError(op_id)
        if op.state in TERMINAL:
            return op
        op.cancel_event.set()
        op.emit("取消请求已发送")
        return op

    def wait(self, op_id, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            if self.ops[op_id].state in TERMINAL:
                return self.ops[op_id]
            time.sleep(0.01)
        raise TimeoutError(op_id)

    def status(self):
        return dict(backend=self.backend.name, hardware_allowed=self.allow_hardware and self.profile.data["hardware"]["enabled"],
                    busy=dict(self.busy), capture=self.pipeline.public(), note=NOT_SAFETY,
                    operations=[op.public() for op in sorted(self.ops.values(), key=lambda o: o.created)][-50:])
