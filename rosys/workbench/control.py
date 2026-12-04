"""Experiment control: build / flash / reset / capture start / capture stop.

Each action is an independent operation with its own state machine:
    pending → running → succeeded | failed | cancelled | timed_out
Actions are mutually exclusive per resource:
    "target" (flash, reset) excludes other target actions AND a running capture start
    "build"  (build)         excludes concurrent builds
    "capture" is a long-lived session; flash/reset are refused while it runs.
Stopping a capture stops data acquisition only. It does NOT stop the robot's
control loop and is NOT a safety stop; the API says so in every response.

Real actions require the opted-in backend, profile.hardware.enabled, server allow_hardware,
and an explicit per-request confirmation token. Mock remains the default.
"""
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field

from .hardware import RealBackend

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
        if len(self.log) > 220:
            del self.log[:len(self.log) - 200]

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


class Controller:
    def __init__(self, profile, pipeline, backend=None, allow_hardware=False, timeouts=None, on_change=None):
        self.profile, self.pipeline = profile, pipeline
        self.backend = backend if backend is not None else (
            RealBackend() if profile.data["hardware"]["backend"] == "openocd" else MockBackend())
        self.allow_hardware = allow_hardware
        heartbeat = profile.data["telemetry"]["openocd"]["heartbeat_timeout_s"]
        self.timeouts = dict(build=profile.data["build"]["timeout_s"], flash=60, reset=10,
                             capture_start=max(15, 2 * heartbeat + 3), capture_stop=10) | (timeouts or {})
        self.ops = {}
        self.workers = {}
        self.closing = False
        self.busy = {}                     # resource -> op id
        self.lock = threading.Lock()
        self.confirmations = {}            # token -> (action, expires)
        self.on_change = on_change or (lambda op: None)

    # Confirmation: a client must first ask for a token describing exactly one action, then submit it.
    def request_confirmation(self, action, ttl=60):
        if action not in ACTIONS:
            raise ValueError(f"未知动作 {action}")
        token = secrets.token_urlsafe(16)
        now = time.time()
        real = self.backend.name != "mock"
        warnings = {"flash": "真实烧录会改写 Flash；先确认受控台架和调试器已释放。",
                    "reset": "真实复位会运行板上当前已有固件，不验证其版本；先确认受控台架和调试器已释放。",
                    "capture_start": "真实 RTT 会占用调试器；请先确认调试器已释放。",
                    "build": "会执行项目配置中的本机构建命令。"}
        with self.lock:
            if self.closing:
                raise RuntimeError("工作台正在关闭")
            self.confirmations = {k: v for k, v in self.confirmations.items() if v[1] >= now}
            self.confirmations[token] = (action, now + ttl)
        return dict(token=token, action=action, expires_in=ttl, hardware=action in HARDWARE,
                    warning=NOT_SAFETY if action == "capture_stop" else warnings.get(action) if real else None)

    def _gate(self, action, token):
        entry = self.confirmations.pop(token, None) if token else None
        if not entry or entry[0] != action or entry[1] < time.time():
            raise PermissionError("缺少有效的一次性确认令牌（每个动作需单独确认）")
        if self.closing:
            raise RuntimeError("工作台正在关闭")
        real = self.backend.name != "mock"
        if real and action != "capture_stop":
            if not (self.allow_hardware and self.profile.data["hardware"]["enabled"]):
                raise PermissionError("真实后端动作被禁用：需要 profile.hardware.enabled=true 且服务以 --allow-hardware 启动")
            if action == "build" and (self.pipeline.running or "capture" in self.busy or "target" in self.busy):
                raise RuntimeError("采集或目标操作期间禁止覆写固件构建产物")
            if action in HARDWARE and "build" in self.busy:
                raise RuntimeError("构建进行中，禁止使用可能正在被修改的固件")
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
            runner = threading.Thread(target=self._run, args=(op, resource), daemon=True, name=f"op-{action}")
            self.workers[op.id] = runner
            runner.start()
        return op

    def _notify(self, op):
        # Optional observer errors must not leave an operation reservation stuck.
        try:
            self.on_change(op)
        except Exception as exc:
            op.emit(f"状态通知失败: {exc}")

    def _run(self, op, resource):
        op.state, op.started = "running", time.time()
        self._notify(op)
        done = threading.Event()
        outcome = {}

        def work():
            try:
                outcome["result"] = self.backend.run(op, self.profile, self.pipeline)
            except Cancelled:
                outcome["cancelled"] = True
            except Exception as exc:
                outcome["error"] = f"{type(exc).__name__}: {exc}"
            finally:
                done.set()

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        timeout = self.timeouts[op.action]
        timed_out = not done.wait(timeout)
        if timed_out:
            op.cancel_event.set()
            timeout_message = f"超过 {timeout} s 未完成"
            if not done.wait(1):
                # Publish timeout promptly, but do not release a process or capture still cleaning up.
                with self.lock:
                    op.error, op.finished = timeout_message, time.time()
                    op.state = "timed_out"
                op.emit("仍在回收资源；暂时拒绝冲突操作")
                self._notify(op)
        worker.join()
        if timed_out:
            state, error = "timed_out", timeout_message
        elif outcome.get("cancelled"):
            state, error = "cancelled", None
        elif "error" in outcome:
            state, error = "failed", outcome["error"]
        else:
            state, error = "succeeded", None
        if op.action == "capture_start" and state != "succeeded" and self.pipeline.session is not None:
            if self.pipeline.running:
                try:
                    self.pipeline.stop()
                except Exception as exc:
                    op.emit(f"采集清理失败：{exc}")
        with self.lock:
            # Release only after the child and the related workers are reaped.
            self.busy.pop(resource, None)
            op.error = error
            op.result = outcome.get("result") if state == "succeeded" else None
            if op.action == "capture_stop" and op.result is not None:
                op.result["note"] = NOT_SAFETY
            op.finished = op.finished or time.time()
            op.state = state
        self._notify(op)
        with self.lock:
            self.workers.pop(op.id, None)

    def shutdown(self):
        with self.lock:
            self.closing = True
            for op_id in self.workers:
                self.ops[op_id].cancel_event.set()
            runners = tuple(self.workers.values())
        for runner in runners:
            runner.join()
        if self.pipeline.running:
            self.pipeline.stop()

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
        with self.lock:
            busy, operations = dict(self.busy), list(self.ops.values())[-50:]
        return dict(backend=self.backend.name, hardware_allowed=self.backend.name != "mock"
                    and self.allow_hardware and self.profile.data["hardware"]["enabled"],
                    busy=busy, capture=self.pipeline.public(), note=NOT_SAFETY,
                    operations=[op.public() for op in operations])
