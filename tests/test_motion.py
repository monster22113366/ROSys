"""O03 tests: kinematics vs firmware C, capture adapter, state semantics, replay, physics demo."""
import hashlib
import csv
import json
import math
import shutil
import tempfile
import time
import tracemalloc
import unittest
from pathlib import Path

import numpy as np

from rosys.motion.capture import read_capture, schema_fingerprint
from rosys.motion.report import write_motion_report
from rosys.motion.robot import load_robot
from rosys.motion.simulate import assess, demo
from rosys.motion.state import live_source, replay_source
from rosys.motion.synthetic import generate
from rosys.motion.trace import build_trace, dumps
from rosys.motion.verify import run_all

REPO = Path(__file__).resolve().parents[1]
REAL = REPO / "snapshots/dog_test_20261203T071335Z/captures/20261202_162435_905452_static_swd3600"
SCHEMA = REAL / "schema.json"


def tree_hash(path):
    h = hashlib.sha256()
    for p in sorted(Path(path).rglob("*")):
        if p.is_file() and p.name != "metadata.json":
            h.update(p.name.encode() + p.read_bytes())
    return h.hexdigest()


class Motion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.syn = generate(cls.root / "syn", SCHEMA, seconds=12, seed=7)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_kinematic_acceptance(self):
        result = run_all()
        self.assertTrue(result["passed"], json.dumps(result, ensure_ascii=False)[:2000])
        self.assertGreater(result["checks"]["fk_three_way"]["samples"], 1000)

    def test_robot_validation(self):
        bad = json.loads((REPO / "rosys/assets/robots/dog_test_8dof.json").read_text())
        bad["kinematics"]["type"] = "go2_12dof"
        p = self.root / "bad_robot.json"
        p.write_text(json.dumps(bad))
        with self.assertRaisesRegex(ValueError, "腿型"):
            load_robot(p)

    def test_real_capture_never_invents_joint_angles(self):
        cap = read_capture(REAL)
        self.assertFalse(cap["synthetic"])
        self.assertEqual(set(np.unique(cap["groups"]["legs"].values["zeroed"])), {0.0})
        doc = build_trace(REAL)
        self.assertEqual(doc["counts"]["measured_q"], 0)
        statuses = {s for f in doc["frames"]["q_status"] for s in f}
        self.assertNotIn("measured", statuses)
        self.assertIn("unknown:not-zeroed", statuses)
        self.assertGreater(doc["counts"]["measured_attitude"], 0)
        self.assertFalse(assess(cap)["identifiable"])
        self.assertIn("关节角", "".join(assess(cap)["missing"]))

    def test_capture_validation(self):
        broken = self.root / "broken"
        shutil.copytree(self.syn, broken)
        schema = json.loads((broken / "schema.json").read_text())
        schema["control_hz"] = 1
        (broken / "schema.json").write_text(json.dumps(schema))
        with self.assertRaisesRegex(ValueError, "指纹"):
            read_capture(broken)
        missing = self.root / "missing_col"
        shutil.copytree(self.syn, missing)
        legs = (missing / "data/legs.csv").read_text().splitlines()
        legs[0] = legs[0].replace("q.LF.hip", "q.LF.HIP")
        (missing / "data/legs.csv").write_text("\n".join(legs))
        with self.assertRaisesRegex(ValueError, "缺少"):
            read_capture(missing)
        with self.assertRaises(FileNotFoundError):
            read_capture(self.root / "nowhere")

    def test_state_semantics(self):
        cap = read_capture(self.syn)
        legs = cap["groups"]["legs"]
        self.assertEqual(int(np.isnan(legs.t).sum()), 1)                    # UINT64_MAX → NaN, not 0
        src = replay_source(cap)
        t0 = float(np.nanmin(legs.t))
        self.assertEqual(src.sample(t0 - 1)["legs"]["LF"]["q_status"], "missing")
        self.assertEqual(src.sample(t0 + 0.5e6)["legs"]["LF"]["q_status"], "unknown:not-zeroed")
        live = src.sample(t0 + 2e6)
        self.assertEqual(live["legs"]["LF"]["q_status"], "measured")
        self.assertEqual(live["root"], "schematic")
        self.assertEqual(src.sample(t0 + 4.2e6)["legs"]["LF"]["q_status"], "stale")    # injected 300 ms gap
        self.assertEqual(src.sample(t0 + 7.2e6)["attitude_status"], "unknown:imu-not-ok")
        self.assertIsNone(src.sample(t0 + 7.2e6).get("attitude"))

    def test_live_matches_replay(self):
        cap = read_capture(self.syn)
        replay = replay_source(cap)
        live = live_source({k: s.hz for k, s in cap["groups"].items()})
        events = []
        for name in ("legs", "imu", "motor_shs"):
            s = cap["groups"][name]
            for i, t in enumerate(s.t):
                if not math.isnan(t):
                    events.append((t, name, {k: float(v[i]) for k, v in s.values.items()}))
        events.sort(key=lambda e: e[0])
        for t, name, row in events:
            live.push(name, t, row)
        for t in np.linspace(events[0][0], events[-1][0], 300):
            a, b = replay.sample(t), live.sample(t)
            self.assertEqual(json.dumps(a, sort_keys=True, default=str), json.dumps(b, sort_keys=True, default=str))
        with self.assertRaisesRegex(ValueError, "时间倒退"):
            live.push("legs", events[0][0] - 1, events[0][2])

    def test_rotor_replay_prefers_valid_new_measurements(self):
        """Mirror the real R5 RF-hip mismatch and check the exported curve, not just state."""
        modern = self.root / "modern_rotor"
        shutil.copytree(self.syn, modern)
        schema_path = modern / "schema.json"
        schema = json.loads(schema_path.read_text())
        motor = next(g for g in schema["groups"] if g["name"] == "motor_shs")
        pos = next(f for f in motor["fields"] if f["name"] == "fb.pos")
        motor["fields"].extend([
            {**pos, "name": "rotor_valid", "type": "u8", "unit": "bool"},
            {**pos, "name": "fb.rotor_pos", "unit": "turn"},
            {**pos, "name": "fb.rotor_vel", "unit": "turn/s"},
        ])
        schema["fingerprint"] = schema_fingerprint(schema)
        schema_path.write_text(json.dumps(schema))
        meta_path = modern / "metadata.json"
        meta = json.loads(meta_path.read_text())
        meta["schema_fingerprint"] = schema["fingerprint"]
        meta_path.write_text(json.dumps(meta))
        path = modern / "data/motor_shs.csv"
        with path.open(newline="") as fh:
            header, *rows = csv.reader(fh)
        axes = schema["axes"]["motor"]
        additions = [f"{field}.{axis}" for field in ("rotor_valid", "fb.rotor_pos", "fb.rotor_vel") for axis in axes]
        with path.open("w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(header + additions)
            for row, (flag, angle, speed) in zip(rows, ((1, 0.3082818985, -0.125), (0, 9.0, 8.0), (1, "nan", "inf"))):
                row[header.index("fb.pos.RF_hip")] = "0"
                row[header.index("fb.vel.RF_hip")] = "0"
                by_column = {"rotor_valid.RF_hip": flag, "fb.rotor_pos.RF_hip": angle, "fb.rotor_vel.RF_hip": speed}
                writer.writerow(row + [by_column.get(key, 0) for key in additions])
        cap = read_capture(modern)
        source = replay_source(cap)
        times = cap["groups"]["motor_shs"].t
        self.assertAlmostEqual(source.sample(times[0])["legs"]["RF"]["rotor_pos"][0], 0.3082818985)
        self.assertEqual(source.sample(times[0])["legs"]["RF"]["rotor_vel"], (-0.125, None))
        for t in times[1:]:
            self.assertEqual(source.sample(t)["legs"]["RF"]["rotor_pos"], (None, None))
            self.assertEqual(source.sample(t)["legs"]["RF"]["rotor_vel"], (None, None))
        self.assertNotIn("rotor_pos", source.sample(times[-1] + 1e6)["legs"]["RF"])
        doc = build_trace(modern, max_frames=100)
        curves = {s["name"]: s["values"] for s in doc["signals"]}
        self.assertEqual(curves["fb.rotor_pos.RF_hip"], [0.308282, None, None])
        self.assertEqual(curves["fb.rotor_vel.RF_hip"], [-0.125, None, None])
        self.assertEqual(curves["rotor_valid.RF_hip"], [1.0, 0.0, 1.0])
        self.assertNotIn("fb.pos.RF_hip", curves)
        legacy = build_trace(self.syn, max_frames=100)
        self.assertTrue(any(s["name"] == "fb.pos.RF_hip" for s in legacy["signals"]))
        self.assertEqual(doc["frames"], legacy["frames"])  # no change to the measured leg pose

    def test_rotor_live_missing_validity_is_not_legacy(self):
        src = live_source({"motor_shs": 50})
        legacy = {"fb.pos.RF_hip": 0.125, "fb.vel.RF_hip": 0.25}
        src.push("motor_shs", 0, legacy)
        self.assertEqual(src.sample(0)["legs"]["RF"]["rotor_pos"], (0.125, None))
        src.push("motor_shs", 20000, legacy | {"fb.rotor_pos.RF_hip": 0.308})
        self.assertEqual(src.sample(20000)["legs"]["RF"]["rotor_pos"], (None, None))
        src.push("motor_shs", 40000, legacy | {"rotor_valid.RF_hip": 1, "fb.rotor_pos.RF_hip": 0.308})
        self.assertEqual(src.sample(40000)["legs"]["RF"]["rotor_pos"], (0.308, None))
        self.assertEqual(src.sample(40000)["legs"]["RF"]["rotor_vel"], (None, None))
        src.push("motor_shs", 60000, legacy)
        self.assertEqual(src.sample(60000)["legs"]["RF"]["rotor_pos"], (None, None))

    def test_long_running_live_memory_bounded(self):
        live = live_source({"legs": 50, "imu": 50, "motor_shs": 50}, capacity=2048)
        row = {f"q.{l}.{j}": 0.1 for l in ("LF", "RF", "LB", "RB") for j in ("hip", "knee")} | {"zeroed": 1.0, "ok": 1.0,
                                                                                                "roll": 0.0, "pitch": 0.0}
        tracemalloc.start()
        started = time.monotonic()
        for k in range(50 * 3600):                       # one hour at 50 Hz
            t = k * 20000.0
            live.push("legs", t, row)
            live.push("imu", t + 7000, row)
            if k % 50 == 0:
                self.assertEqual(live.sample(t + 1000)["legs"]["LF"]["q_status"], "measured")
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        self.assertLessEqual(len(live.groups["legs"].t), 2048)
        self.assertLess(peak, 64 * 1024 * 1024)
        self.assertLess(time.monotonic() - started, 120)

    def test_synthetic_and_replay_deterministic(self):
        other = generate(self.root / "syn2", SCHEMA, seconds=12, seed=7)
        self.assertEqual(tree_hash(self.syn), tree_hash(other))
        self.assertTrue(json.loads((other / "metadata.json").read_text())["synthetic"])
        da, db = build_trace(self.syn), build_trace(other)
        da["capture"]["path"] = db["capture"]["path"] = None   # only the directory name differs
        a, b = dumps(da), dumps(db)
        self.assertEqual(hashlib.sha256(a.encode()).digest(), hashlib.sha256(b.encode()).digest())

    def test_time_sync_and_thinning(self):
        full = build_trace(self.syn)
        legs_t = [t for t in full["groups"]["legs"]["t"] if t is not None]
        imu_t = full["groups"]["imu"]["t"]
        frames = set(full["frames"]["t"])
        self.assertTrue(set(legs_t) <= frames and set(imu_t) <= frames)     # every sample instant has a pose
        thin = build_trace(self.syn, max_frames=100)
        self.assertTrue(thin["frames"]["thinned"])
        self.assertEqual(len(thin["frames"]["t"]), 100)
        lens = {s["name"]: len(s["values"]) for s in thin["signals"]}
        self.assertEqual(lens["q.LF.hip"], full["groups"]["legs"]["count"])  # raw signals never thinned
        self.assertTrue(full["capture"]["synthetic"])

    def test_report_bundle(self):
        doc = build_trace(self.syn)
        out = write_motion_report(doc, self.root / "report")
        self.assertEqual({p.name for p in out.iterdir()}, {"report.html", "motion.json", "summary.md", "metadata.json"})
        self.assertIn("合成数据", (out / "summary.md").read_text())
        with self.assertRaises(FileExistsError):
            write_motion_report(doc, out)

    def test_physics_demo(self):
        a, b = demo(seconds=0.6), demo(seconds=0.6)
        self.assertEqual(a["qpos_sha256"], b["qpos_sha256"])
        self.assertTrue(a["synthetic"])
        self.assertLess(a["worst_loop_violation_m"], 5e-3)
        self.assertFalse(a["identifiability"]["identifiable"])


if __name__ == "__main__":
    unittest.main()
