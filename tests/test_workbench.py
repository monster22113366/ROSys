"""O05 tests: profile, control state machine, data pipeline, history, terminal, server security. All mock."""
import io
import json
import os
import shutil
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from rosys.workbench.control import Controller, MockBackend, RealBackend
from rosys.workbench.pipeline import FrameEncoder, Pipeline, load_o01_protocol
from rosys.workbench.profile import load_profile
from rosys.workbench.server import State, create_app
from rosys.workbench.store import Store
from rosys.workbench.terminal import TerminalManager

REPO = Path(__file__).resolve().parents[1]
SNAP = REPO / "snapshots/dog_test_20261203T071335Z"
SCHEMA = SNAP / "captures/20261202_162435_905452_static_swd3600/schema.json"


def make_profile(root, **over):
    data = json.loads((REPO / "configs/dog_test.workbench.json").read_text())
    data["root"] = str(SNAP)
    data["chip"] = str(REPO / "rosys/assets/stm32h723vg.json")
    data["motion"]["robot"] = str(REPO / "rosys/assets/robots/dog_test_8dof.json")
    data["profiler"]["zones"] = str(REPO / "tests/prof/rosys_prof_zones.def")
    data["outputs"] = {k: str(Path(root) / "data" / k) for k in ("captures", "memory_reports", "analysis")}
    for k, v in over.items():
        data[k] = v
    path = Path(root) / "project.json"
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
        with self.assertRaisesRegex(PermissionError, "硬件动作被禁用"):
            c.submit("flash", c.request_confirmation("flash")["token"])
        prof = load_profile(make_profile(self.dir, hardware={"enabled": True, "backend": "openocd"}))
        c = Controller(prof, Pipeline(), RealBackend(), allow_hardware=True)
        op = c.wait(c.submit("flash", c.request_confirmation("flash")["token"]).id)
        self.assertEqual(op.state, "failed")
        self.assertIn("禁用", op.error)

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


if __name__ == "__main__":
    unittest.main()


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
