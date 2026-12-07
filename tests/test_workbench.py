"""O05 tests: mock + fake OpenOCD (ordinary local subprocess and loopback, never a probe)."""
import hashlib
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import time
import threading
import unittest
import zipfile
from pathlib import Path
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from rosys.workbench import hardware
from rosys.workbench.control import Controller, MockBackend, RealBackend
from rosys.workbench.pipeline import FrameEncoder, Pipeline, load_o01_protocol
from rosys.workbench.profile import load_profile
from rosys.workbench.server import State, create_app
from rosys.workbench.store import Store
from rosys.workbench.terminal import TerminalManager

REPO = Path(__file__).resolve().parents[1]
SNAP = (REPO / "snapshots/dog_test_20261203T071335Z").resolve()
SCHEMA = SNAP / "captures/20261202_162435_905452_static_swd3600/schema.json"


def make_profile(directory, **over):
    data = json.loads((REPO / "configs/dog_test.workbench.json").read_text())
    data["root"] = str(SNAP)
    data["chip"] = str(REPO / "rosys/assets/stm32h723vg.json")
    data["motion"]["robot"] = str(REPO / "rosys/assets/robots/dog_test_8dof.json")
    data["profiler"]["zones"] = str(REPO / "tests/prof/rosys_prof_zones.def")
    data["outputs"] = {k: str(Path(directory) / "data" / k) for k in ("captures", "memory_reports", "analysis")}
    for k, v in over.items():
        data[k] = v
    path = Path(directory) / "project.json"
    path.write_text(json.dumps(data))
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.profile_path = make_profile(self.dir)
        self.profile = load_profile(self.profile_path)

    def tearDown(self):
        self.tmp.cleanup()


class ProfileTests(Base):
    def test_relative_paths_and_migration(self):
        self.assertEqual(self.profile.resolve("firmware", "elf"), SNAP / "build/dog_test.elf")
        legacy = self.dir / "legacy.json"
        legacy.write_text(json.dumps(dict(root=str(SNAP), elf="build/dog_test.elf", map="build/dog_test.map",
                                          confirmed_partition=None, reserved_sections=["x"])))
        p = load_profile(legacy)
        self.assertEqual(p.data["model"], "rosys.project/1")
        self.assertTrue(p.notes and "迁移" in p.notes[0])
        self.assertEqual(p.data["memory"]["reserved_sections"], ["x"])
        self.assertFalse(p.data["hardware"]["enabled"])
        moved = self.dir / "sub"
        moved.mkdir()
        rel = json.loads(self.profile_path.read_text())
        rel["root"] = os.path.relpath(SNAP, moved)
        (moved / "p.json").write_text(json.dumps(rel))
        self.assertEqual(load_profile(moved / "p.json").root, SNAP)

    def test_invalid(self):
        for bad in ({"model": "rosys.project/9"}, {"model": "rosys.project/1", "build": {"command": "rm -rf /"}},
                    {"model": "rosys.project/1", "telemetry": {"port": 0}},
                    {"model": "rosys.project/1", "hardware": {"enabled": "yes"}}):
            p = self.dir / "bad.json"
            p.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                load_profile(p)


    def test_real_binary_pin_and_native_adapter(self):
        binary = self.dir / "never-executed"
        binary.write_bytes(b"\x7fELF" + hardware.PATCH_MARKER)
        binary.chmod(0o700)
        scripts = self.dir / "scripts"
        for cfg in ("interface/cmsis-dap.cfg", "target/stm32h7x.cfg"):
            path = scripts / cfg
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        profile_path = make_profile(self.dir, telemetry=dict(openocd=dict(binary=str(binary), scripts=str(scripts),
                                                                          binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest())))
        command = hardware._openocd_command(load_profile(profile_path))
        self.assertEqual(command[:3], [str(binary), "-s", str(scripts)])
        binary.write_bytes(b"#!/bin/sh\n# " + hardware.PATCH_MARKER)
        with self.assertRaisesRegex(PermissionError, "不匹配"):
            hardware._openocd_command(load_profile(profile_path))


class ControlTests(Base):
    def ctl(self, **kw):
        return Controller(self.profile, Pipeline(), MockBackend(**kw.pop("backend", {})), **kw)

    def run_action(self, c, action):
        op = c.submit(action, c.request_confirmation(action)["token"])
        return c.wait(op.id)

    def test_full_mock_flow(self):
        c = self.ctl()
        for action in ("build", "flash", "reset", "capture_start"):
            self.assertEqual(self.run_action(c, action).state, "succeeded", action)
        time.sleep(0.5)
        with self.assertRaisesRegex(RuntimeError, "采集进行中"):
            c.submit("flash", c.request_confirmation("flash")["token"])
        stop = self.run_action(c, "capture_stop")
        self.assertEqual(stop.state, "succeeded")
        self.assertIn("不是安全停机", stop.result["note"])
        cap = Path(stop.result["capture"]["dir"])
        self.assertTrue((cap / "raw.bin").stat().st_size > 0)
        meta = json.loads((cap / "metadata.json").read_text())
        self.assertTrue(meta["synthetic"])
        self.assertEqual(meta["decoder_errors"].get("crc", 0), 0)

    def test_confirmation_required_and_single_use(self):
        c = self.ctl()
        with self.assertRaises(PermissionError):
            c.submit("build", None)
        tok = c.request_confirmation("reset")["token"]
        with self.assertRaises(PermissionError):
            c.submit("flash", tok)                         # token bound to one action
        with self.assertRaises(PermissionError):
            c.submit("reset", tok)                         # and consumed by the failed attempt

    def test_mutual_exclusion_cancel_timeout_failure(self):
        c = self.ctl(backend=dict(hang={"flash"}), timeouts=dict(flash=0.8))
        op = c.submit("flash", c.request_confirmation("flash")["token"])
        time.sleep(0.6)
        with self.assertRaisesRegex(RuntimeError, "占用"):
            c.submit("reset", c.request_confirmation("reset")["token"])
        self.assertEqual(c.wait(op.id).state, "timed_out")
        self.assertNotIn("target", c.busy)
        c = self.ctl(backend=dict(hang={"build"}))
        op = c.submit("build", c.request_confirmation("build")["token"])
        time.sleep(0.5)
        c.cancel(op.id)
        self.assertEqual(c.wait(op.id).state, "cancelled")
        c = self.ctl(backend=dict(fail={"reset"}))
        op = self.run_action(c, "reset")
        self.assertEqual(op.state, "failed")
        self.assertIn("注入", op.error)

    def test_real_backend_and_hardware_gate(self):
        c = Controller(self.profile, Pipeline(), RealBackend(), allow_hardware=False)
        with self.assertRaisesRegex(PermissionError, "动作被禁用"):
            c.submit("flash", c.request_confirmation("flash")["token"])
        prof = load_profile(make_profile(self.dir, hardware={"enabled": True, "backend": "openocd"}))
        c = Controller(prof, Pipeline(), RealBackend(), allow_hardware=True)
        op = c.wait(c.submit("flash", c.request_confirmation("flash")["token"]).id)
        self.assertEqual(op.state, "failed")
        self.assertIn("probe_serial", op.error)

    def test_timeout_does_not_release_busy_before_worker_exits(self):
        release = threading.Event()
        started = threading.Event()

        class SlowBackend(MockBackend):
            def run(self, *args):
                started.set()
                release.wait(8)

        c = Controller(self.profile, Pipeline(), SlowBackend(), timeouts={"flash": 0.1})
        try:
            op = c.submit("flash", c.request_confirmation("flash")["token"])
            self.assertTrue(started.wait(1))
            self.assertEqual(c.wait(op.id, 3).state, "timed_out")
            self.assertEqual(c.busy.get("target"), op.id)
            with self.assertRaisesRegex(RuntimeError, "占用"):
                c.submit("reset", c.request_confirmation("reset")["token"])
        finally:
            release.set()
            c.shutdown()
        self.assertFalse(c.busy)

    def test_failed_capture_start_leaves_no_session(self):
        c = self.ctl(backend=dict(fail={"capture_start"}))
        self.assertEqual(self.run_action(c, "capture_start").state, "failed")
        self.assertFalse(c.pipeline.running)


class PipelineTests(Base):
    def test_mock_frames_decode_with_o01_decoder(self):
        proto = load_o01_protocol(SNAP / "tools/telemetry")
        schema = json.loads(SCHEMA.read_text())
        enc = FrameEncoder(schema)
        data = b"".join(enc.frame(g, 1000 + i, {}) for i in range(3) for g in enc.groups)
        dec = proto.SchemaDecoder(schema)
        frames = list(dec.feed(data, final=True))
        self.assertEqual(len(frames), 3 * len(enc.groups))
        self.assertEqual(sum(dec.errors.values()), 0)

    def test_slow_ui_never_blocks_recording(self):
        p = Pipeline()
        session = p.start_mock(self.profile, rate=4.0, corrupt_every=50)
        slow = session.subscribe(maxsize=8)                # never read: simulates a stalled UI
        time.sleep(1.5)
        summary = p.stop()
        self.assertGreater(summary["bytes_received"], 10000)
        self.assertGreater(slow.dropped, 0)
        self.assertLessEqual(slow.q.qsize(), 8)
        self.assertGreater(summary["decoder_errors"].get("crc", 0), 0)       # injected corruption is counted
        raw = (Path(summary["dir"]) / "raw.bin").read_bytes()
        self.assertEqual(len(raw), summary["bytes_received"])             # persistence independent of UI
        proto = load_o01_protocol(SNAP / "tools/telemetry")
        offline = proto.SchemaDecoder(json.loads(SCHEMA.read_text()))
        n = sum(1 for _ in offline.feed(raw, final=True))
        self.assertEqual(n, sum(summary["frames"].values()))               # offline re-decode reproduces live
        meta = json.loads((Path(summary["dir"]) / "metadata.json").read_text())
        self.assertEqual(sum(meta["offline_export"]["frames"].values()), n)
        from rosys.motion.capture import read_capture
        cap = read_capture(summary["dir"])                                 # O03 can open a mock capture
        self.assertTrue(cap["synthetic"])
        self.assertIn("legs", cap["groups"])


class StoreTests(Base):
    def test_export_import_roundtrip_and_zip_slip(self):
        cap = self.profile.output("captures") / "exp1"
        cap.mkdir(parents=True)
        (cap / "raw.bin").write_bytes(b"\xa5\x5a" * 100)
        (cap / "metadata.json").write_text(json.dumps(dict(source="mock", synthetic=True)))
        store = Store(self.profile)
        self.assertEqual([e["name"] for e in store.list()], ["exp1"])
        z = store.export("captures", "exp1", self.dir)
        with self.assertRaises(FileExistsError):
            store.import_zip(z)
        shutil.rmtree(cap)
        self.assertEqual(store.import_zip(z)["files"], 2)
        self.assertEqual((cap / "raw.bin").read_bytes(), b"\xa5\x5a" * 100)
        evil = self.dir / "evil.zip"
        with zipfile.ZipFile(evil, "w") as zf:
            zf.writestr("MANIFEST.json", json.dumps(dict(model="rosys.export/1", kind="captures", name="x",
                                                         files={"../../escape.txt": "0"})))
            zf.writestr("x/../../escape.txt", "pwned")
        with self.assertRaises(PermissionError):
            store.import_zip(evil)
        self.assertFalse((self.dir / "escape.txt").exists())
        tampered = self.dir / "tampered.zip"
        with zipfile.ZipFile(z) as src, zipfile.ZipFile(tampered, "w") as dst:
            for info in src.infolist():
                data = src.read(info)
                dst.writestr(info, b"changed" if info.filename.endswith("raw.bin") else data)
        shutil.rmtree(cap)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            store.import_zip(tampered)
        self.assertFalse(cap.exists())
        for bad in ("..", "a/b", ".hidden", ""):
            with self.assertRaises((ValueError, PermissionError)):
                store.path("captures", bad)


class TerminalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "proj"
        (self.root / "sub").mkdir(parents=True)
        self.mgr = TerminalManager(self.root, detach_grace_s=0.5, shell="/bin/sh")

    def tearDown(self):
        self.mgr.shutdown()
        self.tmp.cleanup()

    def read_until(self, s, needle, timeout=5):
        buf, end = b"", time.time() + timeout
        while time.time() < end and needle not in buf:
            chunk = s.read(0.05)
            if chunk:
                buf += chunk
        return buf

    def test_lifecycle_and_cwd(self):
        s = self.mgr.create(self.root / "sub")
        s.write(b"pwd; echo ROSYS_$((40+2))\n")
        out = self.read_until(s, b"ROSYS_42")
        self.assertIn(b"ROSYS_42", out)
        self.assertIn(str(self.root / "sub").encode(), out)
        s.write(b"env\n")
        self.assertNotIn(b"ROSYS_UI_TOKEN", self.read_until(s, b"ROSYS_PROJECT_ROOT"))
        pid = s.pid
        self.mgr.close(s.id)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        with self.assertRaises(PermissionError):
            self.mgr.create(Path(self.tmp.name))
        with self.assertRaises(PermissionError):
            self.mgr.create(self.root / ".." )

    def test_detached_session_is_reaped_and_cap(self):
        s = self.mgr.create()
        s.detached_since = time.time()
        time.sleep(1.6)
        self.assertNotIn(s.id, self.mgr.sessions)
        made = [self.mgr.create() for _ in range(4)]
        for m in made:
            m.detached_since = None
        with self.assertRaisesRegex(RuntimeError, "上限"):
            self.mgr.create()


class ServerTests(Base):
    def setUp(self):
        super().setUp()
        self.state = State(self.profile_path, detach_grace_s=1.0, shell="/bin/sh")
        self.client = TestClient(create_app(self.state))
        self.ui = {"Authorization": f"Bearer {self.state.ui_token}"}
        self.ai = {"Authorization": f"Bearer {self.state.ai_token}"}

    def tearDown(self):
        self.state.terminals.shutdown()
        if self.state.pipeline.running:
            self.state.pipeline.stop()
        super().tearDown()

    def test_auth_and_roles(self):
        self.assertEqual(self.client.get("/api/v1/project").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/project", headers={"Authorization": "Bearer wrong"}).status_code, 401)
        self.assertEqual(self.client.get("/api/v1/project", headers=self.ai).status_code, 200)
        self.assertEqual(self.client.post("/api/v1/actions/flash/confirm", headers=self.ai).status_code, 403)
        self.assertEqual(self.client.post("/api/v1/terminals", headers=self.ai).status_code, 403)
        self.assertEqual(self.client.post("/api/v1/actions/build", headers=self.ui, json={}).status_code, 403)

    def test_ai_propose_requires_human(self):
        r = self.client.post("/api/v1/ai/propose", headers=self.ai, json=dict(action="flash", reason="model says so"))
        pid = r.json()["id"]
        self.assertEqual(r.json()["status"], "pending")
        self.assertEqual(self.client.post(f"/api/v1/ai/proposals/{pid}/approve", headers=self.ai).status_code, 403)
        self.assertEqual(self.state.controller.ops, {})
        r = self.client.post(f"/api/v1/ai/proposals/{pid}/approve", headers=self.ui).json()
        self.assertEqual(self.state.controller.wait(r["operation"]).state, "succeeded")
        self.assertEqual(self.client.post("/api/v1/ai/query", headers=self.ai, json=dict(tool="exec")).status_code, 400)
        q = self.client.post("/api/v1/ai/query", headers=self.ai, json=dict(tool="status")).json()
        self.assertEqual(q["result"]["backend"], "mock")

    def test_memory_motion_layout_flow(self):
        r = self.client.post("/api/v1/memory/analyze", headers=self.ui)
        self.assertEqual(r.status_code, 200, r.text)
        name = r.json()["name"]
        self.assertEqual(self.client.get(f"/api/v1/memory/{name}", headers=self.ai).json()["model"], "rosys.memory/2")
        q = self.client.post("/api/v1/ai/query", headers=self.ai,
                             json=dict(tool="memory_lookup", args=dict(name=name, address="0x20000000"))).json()
        self.assertTrue(q["result"]["symbols"])
        self.assertEqual(self.client.get("/api/v1/memory/..%2F..%2Fetc", headers=self.ui).status_code, 404)
        cap = self.profile.output("captures") / "real"
        shutil.copytree(SCHEMA.parent, cap, copy_function=shutil.copyfile)
        for q in [cap, *cap.rglob("*")]:
            q.chmod(0o755 if q.is_dir() else 0o644)
        doc = self.client.get("/api/v1/motion/real", headers=self.ui).json()
        self.assertEqual(doc["model"], "rosys.motion/1")
        self.assertEqual(doc["counts"]["measured_q"], 0)
        bad = self.client.put("/api/v1/layout", headers=self.ui, json=dict(model="x", layout={}))
        self.assertEqual(bad.status_code, 400)
        ok = self.client.put("/api/v1/layout", headers=self.ui, json=dict(model="rosys.layout/1", layout={"grid": 1}))
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/layout", headers=self.ui).json()["layout"], {"grid": 1})
        z = self.client.get("/api/v1/export/captures/real", headers=self.ui)
        self.assertEqual(z.status_code, 200)
        shutil.rmtree(cap)
        r = self.client.post("/api/v1/import", headers=self.ui, files={"file": ("x.zip", io.BytesIO(z.content), "application/zip")})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue((cap / "raw.bin").is_file())

    def test_live_websocket_and_disconnect(self):
        c = self.state.controller
        op = c.submit("capture_start", c.request_confirmation("capture_start")["token"])
        self.assertEqual(c.wait(op.id).state, "succeeded")
        with self.assertRaises(Exception):
            with self.client.websocket_connect(f"/api/v1/live?token={self.state.ai_token}") as ws:
                ws.receive_text()
        frames = 0
        with self.client.websocket_connect(f"/api/v1/live?token={self.state.ui_token}") as ws:
            for _ in range(5):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "frames":
                    frames += len(msg["frames"])
        self.assertGreater(frames, 0)
        time.sleep(0.3)                                        # disconnected client: recording continues
        self.assertTrue(self.state.pipeline.running)
        self.assertEqual(self.state.pipeline.session.subscribers, set())
        c.wait(c.submit("capture_stop", c.request_confirmation("capture_stop")["token"]).id)
        self.assertFalse(self.state.pipeline.running)

    def test_terminal_websocket(self):
        r = self.client.post("/api/v1/terminals", headers=self.ui, json=dict(cols=80, rows=24))
        sid = r.json()["id"]
        with self.client.websocket_connect(f"/api/v1/terminals/{sid}/ws?token={self.state.ui_token}") as ws:
            ws.send_text(json.dumps(dict(type="resize", cols=120, rows=40)))
            ws.send_bytes(b"stty size; echo DONE_$((6*7))\n")
            buf = b""
            while b"DONE_42" not in buf:
                buf += ws.receive_bytes()
            self.assertIn(b"40 120", buf)
        self.assertEqual(self.client.post("/api/v1/terminals", headers=self.ui, json=dict(cwd="../../")).status_code, 403)
        time.sleep(2.0)                                        # detach grace 1 s → reaped
        self.assertNotIn(sid, self.state.terminals.sessions)


class McpTests(Base):
    def test_mcp_tools_are_read_only_or_proposals(self):
        import asyncio
        from rosys.workbench.mcp_server import build
        state = State(self.profile_path)
        client = TestClient(create_app(state), headers={"Authorization": f"Bearer {state.ai_token}"})
        server = build("http://testserver", state.ai_token, client=client)
        names = {t.name for t in asyncio.run(server.list_tools())}
        self.assertEqual(names, {"project", "experiments", "status", "memory_summary", "memory_lookup",
                                 "profile_stats", "propose_action"})
        asyncio.run(server.call_tool("propose_action", {"action": "reset", "reason": "test"}))
        self.assertEqual(state.controller.ops, {})                    # nothing executed
        self.assertEqual([p["status"] for p in state.proposals.values()], ["pending"])
        out = asyncio.run(server.call_tool("status", {}))
        self.assertIn("mock", json.dumps(out, default=str, ensure_ascii=False))
        state.terminals.shutdown()


FAKE_OPENOCD = """import hashlib, json, os, socket, sys, time
from pathlib import Path
args = sys.argv[1:]
usb = os.environ["ROSYS_DAP_SERIAL"]
dap = os.environ["ROSYS_EXPECT_DAP_SERIAL"]
elf = os.environ.get("ROSYS_ELF")
record = dict(argv=args, usb=usb, dap=dap, pid=os.getpid(),
              elf_sha=hashlib.sha256(Path(elf).read_bytes()).hexdigest() if elf else None)
with open("fake-calls.jsonl", "a") as f:
    f.write(json.dumps(record) + "\\n")
print("Info : CMSIS-DAP: Serial# = " + dap, flush=True)
if not any(a.startswith("set RTT_PORT ") for a in args):
    sys.exit(0)
port = int(next(a.split()[-1] for a in args if a.startswith("set RTT_PORT ")))
with socket.socket() as listener:
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", port))
    listener.listen(1)
    print("ROSYS_WATERMARK 2", flush=True)
    stream, _ = listener.accept()
    with stream:
        stream.sendall(Path("fake-wire.bin").read_bytes())
        while not Path("fake-disconnect").exists():
            if Path("fake-restart").exists():
                stream.sendall(Path("fake-wire.bin").read_bytes())
                Path("fake-restart").unlink()
            time.sleep(0.02)
"""


class RealBackendTests(Base):
    def setUp(self):
        super().setUp()
        self.fake = self.dir / "fake_openocd.py"
        self.fake.write_text(FAKE_OPENOCD)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        config_path = self.dir / "openocd_rtt.cfg"
        config_path.write_text("# fake only; nothing in this file is executed\n")
        self.profile_path = make_profile(
            self.dir, root=str(self.dir),
            hardware=dict(enabled=True, backend="openocd", probe_serial="fake-usb-AP", dap_info_serial="fake-DAP-STA"),
            telemetry=dict(tools=str(SNAP / "tools/telemetry"), schema=str(SCHEMA), transport="rtt-tcp",
                           host="127.0.0.1", port=port,
                           openocd=dict(config=str(config_path), heartbeat_timeout_s=2)),
            firmware=dict(elf=str(SNAP / "build/dog_test.elf")),
            build=dict(command=[sys.executable, "-c", "print('FAKE HOST BUILD ONLY')"], cwd=".", timeout_s=5),
        )
        self.profile = load_profile(self.profile_path)
        self.elf_path = self.profile.resolve("firmware", "elf")
        self.identity, _ = hardware.elf_identity(*hardware.read_arm_elf(self.elf_path))
        patches = [
            patch("rosys.workbench.hardware._openocd_command",
                  return_value=[sys.executable, str(self.fake), *hardware.DONT_EXPOSE_DEBUG]),
            patch("rosys.workbench.hardware.claim_target", side_effect=lambda *_: nullcontext()),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _wire(self, crc_offset=0, same_chunk_mismatch=False):
        schema = json.loads(SCHEMA.read_text())
        enc = FrameEncoder(schema)
        group = next(g for g in enc.groups if g["id"] == 0)
        tag = int(schema["fingerprint"][:16], 16)
        crc = self.identity["elf_flash_crc32"]
        vals = dict(schema_tag=tag, firmware_crc=crc ^ crc_offset)
        enc.seq[0] = 1
        stale = enc.frame(group, 100_000, {"schema_tag": tag ^ 1, "firmware_crc": crc})
        fresh = enc.frame(group, 1_100_000, vals)
        if same_chunk_mismatch:
            fresh += enc.frame(group, 2_100_000, dict(schema_tag=tag, firmware_crc=crc ^ 1))
        block = stale + fresh
        (self.dir / "fake-wire.bin").write_bytes(block)
        return block

    def _api_call(self, c, state, action):
        headers = dict(Authorization=f"Bearer {state.ui_token}")
        tok = c.post(f"/api/v1/actions/{action}/confirm", headers=headers)
        self.assertEqual(tok.status_code, 200, tok.text)
        res = c.post(f"/api/v1/actions/{action}", headers=headers, json={"confirm": tok.json()["token"]})
        self.assertIn(res.status_code, (200, 202), res.text)
        return state.controller.wait(res.json()["id"], 12)

    def _calls(self):
        return [json.loads(line) for line in (self.dir / "fake-calls.jsonl").read_text().splitlines()]

    def test_real_api_build_flash_reset_and_gated_rtt(self):
        wire = self._wire()
        state = State(self.profile_path, allow_hardware=True)
        self.assertEqual(state.controller.backend.name, "openocd")
        with TestClient(create_app(state)) as c:
            for action in ("build", "flash", "reset", "capture_start"):
                op = self._api_call(c, state, action)
                self.assertEqual(op.state, "succeeded", (action, op.error, op.log[-10:]))
                if action in ("build", "flash"):
                    self.assertEqual(op.result["elf_sha256"], self.identity["elf_sha256"])
            cap = Path(op.result["capture"]["dir"])
            self.assertEqual(op.result["capture"]["identity"], "matched")
            with self.assertRaisesRegex(RuntimeError, "采集进行中"):
                state.controller.submit("flash", state.controller.request_confirmation("flash")["token"])
            stopped = self._api_call(c, state, "capture_stop")
            self.assertEqual(stopped.state, "succeeded", (stopped.error, stopped.log))
            self.assertIn("不是安全停机", stopped.result["note"])
        self.assertEqual((cap / "raw.bin").read_bytes(), wire)
        meta = json.loads((cap / "metadata.json").read_text())
        self.assertEqual(meta["next_system_sequence"], 2)
        self.assertEqual(meta["identity"], "matched")
        self.assertEqual(meta["decoded_frames"], {"system": 1})
        self.assertEqual(meta["offline_export"]["frames"], {"system": 1})
        self.assertEqual(meta["continuity"]["prestart_frames"], 1)
        rows = self._calls()
        self.assertEqual(len(rows), 3)
        self.assertIn("program [env ROSYS_ELF] verify exit", rows[0]["argv"])
        self.assertIn("init; reset run; shutdown", rows[1]["argv"])
        self.assertEqual(rows[0]["elf_sha"], self.identity["elf_sha256"])
        self.assertEqual(rows[2]["elf_sha"], self.identity["elf_sha256"])
        for row in rows:
            self.assertEqual((row["usb"], row["dap"]), ("fake-usb-AP", "fake-DAP-STA"))
            self.assertFalse(Path(f"/proc/{row['pid']}").exists(), row["pid"])

    def test_mismatch_from_fresh_system_is_not_committed_as_success(self):
        for params in (dict(crc_offset=1), dict(same_chunk_mismatch=True)):
            self._wire(**params)
            state = State(self.profile_path, allow_hardware=True)
            with TestClient(create_app(state)) as c:
                op = self._api_call(c, state, "capture_start")
                self.assertEqual(op.state, "failed", (params, op.error))
                self.assertIn("mismatch", op.error)
            self.assertFalse(state.pipeline.running)
        captures = [path for path in self.profile.output("captures").iterdir() if path.is_dir()]
        self.assertEqual(len(captures), 2)
        for cap in captures:
            m = json.loads((cap / "metadata.json").read_text())
            self.assertEqual(m["identity"], "mismatch")
            self.assertIn("mismatch", m["offline_export"]["problem"])

    def test_disconnect_shuts_down_and_archives_without_user_stop(self):
        self._wire()
        state = State(self.profile_path, allow_hardware=True)
        with TestClient(create_app(state)) as c:
            op = self._api_call(c, state, "capture_start")
            self.assertEqual(op.state, "succeeded", op.error)
            session = state.pipeline.session
            (self.dir / "fake-disconnect").touch()
            self.assertTrue(session.done.wait(5))
            self.assertIn("断开", session.end_reason)
            self.assertFalse(state.pipeline.running)
            self.assertTrue((session.dir / "metadata.json").is_file())
        self.assertFalse(Path(f"/proc/{self._calls()[-1]['pid']}").exists())

    def test_server_shutdown_stops_live_capture_and_archives(self):
        self._wire()
        state = State(self.profile_path, allow_hardware=True)
        with TestClient(create_app(state)) as c:
            op = self._api_call(c, state, "capture_start")
            self.assertEqual(op.state, "succeeded", op.error)
            session = state.pipeline.session
        self.assertFalse(session.running)
        self.assertTrue((session.dir / "metadata.json").is_file())
        self.assertFalse(Path(f"/proc/{self._calls()[-1]['pid']}").exists())

    def test_real_binding_refused_even_with_unsafe_bind(self):
        from rosys.workbench.cli import run
        args = SimpleNamespace(cmd="serve", project=self.profile_path, host="0.0.0.0",
                               unsafe_bind=True, allow_hardware=True, port=8765)
        with patch("uvicorn.run") as serving:
            with self.assertRaisesRegex(PermissionError, "回环"):
                run(args)
            serving.assert_not_called()
        self.assertFalse((self.dir / "fake-calls.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
