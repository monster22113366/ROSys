"""Synthetic O01-format captures for O03 demonstrations and tests. ALWAYS labelled synthetic.

The archived schema of a real capture is reused unchanged (fingerprint intact), so the
synthetic CSVs have exactly the real column layout. Foot targets come from the
firmware's gait_trot_foot and joint angles from the firmware's leg_ik (compiled from
the snapshot), so the data obey the firmware's kinematics bit-for-bit in float32.

Scenario "trot" (deterministic for a given seed):
- 0 .. 1 s: PASSIVE, not zeroed (q reported as 0 by firmware → must render unknown)
- 1 .. T s: TROT, zeroed; small tracking error between p_ref and p
- one 300 ms gap of Legs frames and one 400 ms IMU outage (ok=0)
- one Legs row with UINT64_MAX timestamp (MCU time unavailable)
"""
import csv
import json
import math
import random
import shutil
from pathlib import Path

from .capture import INVALID_TIME, columns, schema_fingerprint
from .fwref import FirmwareKinematics
from .robot import geometry, load_robot

LEGS = ("LF", "RF", "LB", "RB")
TROT_OFFSET = {"LF": 0.0, "RB": 0.0, "RF": 0.5, "LB": 0.5}     # app_legs.c app_legs_trot_phase


def generate(out, schema_source, seconds=12.0, seed=7, robot=None, hz=50.0, start_us=5_000_000, scenario="legacy"):
    out = Path(out)
    if out.exists():
        raise FileExistsError(f"输出目录已存在: {out}")
    schema = json.loads(Path(schema_source).read_text(encoding="utf-8"))
    if schema_fingerprint(schema) != schema["fingerprint"]:
        raise ValueError("源 schema 指纹无效")
    robot = robot or load_robot()
    g = geometry(robot)
    fold = robot["kinematics"]["q_fold"]["value"]
    gear = robot["kinematics"]["gear"]["value"]
    fw = FirmwareKinematics()
    rng = random.Random(seed)
    groups = {grp["name"]: grp for grp in schema["groups"] if grp["enabled"]}
    period, stride, height, z0, stand_x, apex = 0.5, 0.06, 0.05, 0.28, -0.02, 0.32
    pos0 = {f"{leg}_{j}": rng.uniform(-3, 3) for leg in LEGS for j in ("hip", "knee")}
    signs = {leg["name"]: leg["sign"] for leg in robot["legs"]}
    dt = 1.0 / hz
    n = int(seconds * hz)
    legs_rows, imu_rows, motor_rows = [], [], []
    gap = (int(4.0 * hz), int(4.3 * hz))
    imu_out = (int(7.0 * hz), int(7.4 * hz))
    last_motor = {}
    for k in range(n):
        t = k * dt
        zeroed = t >= 1.0
        steady = scenario == "legacy"
        moving = steady or 8 <= t < seconds-4
        rise = min(1, max(0, (t-1)/3)) if not steady else 1
        amplitude = min(1, max(0, (t-8)/2), max(0, (seconds-4-t)/2)) if not steady else 1
        if scenario == "fault" and 2 <= t < 3:
            zeroed = False
        clock = ((t - 1.0) / period) % 1.0 if zeroed else 0.0
        row = dict(cmd=3 if zeroed else 0, mode=(3 if moving else 2) if zeroed else 0, zero_req=0, zeroed=int(zeroed), fault=0,
                   stand_x=stand_x, stand_z=z0, kp_x=600, kp_z=1200, kd_x=20, kd_z=30, ff_z=32.6, hold_kp=15,
                   hold_kd=0.3, tau_max=15, period=period, stride=stride, height=height, att_kp=0, att_ki=0,
                   att_kd=0, att_dz_max=0.04)
        motor = {}
        for leg in LEGS:
            phase = (clock + TROT_OFFSET[leg]) % 1.0 if zeroed else 0.75
            row[f"dz.{leg}"] = 0.0
            row[f"trot_phase.{leg}"] = phase
            if zeroed:
                fx, fz = fw.trot_foot(stride * amplitude, height * amplitude, z0, apex, phase)
                fz = z0 + (fz-z0)*amplitude - .07*(1-rise)
                ref = (fx + stand_x, fz)
                err = (0.004 * math.sin(2 * math.pi * (t * 1.7 + LEGS.index(leg) / 4)),
                       0.003 * math.cos(2 * math.pi * (t * 1.3 + LEGS.index(leg) / 4)))
                q = fw.ik(g, ref[0] + err[0], ref[1] + err[1])
                p = fw.fk(g, *q)
                J = fw.jacobian(g, *q)
                f = (600 * (ref[0] - p[0]), 1200 * (ref[1] - p[1]) + (65.2 if phase >= 0.5 else 0.0))
                tau = (J[0][0] * f[0] + J[1][0] * f[1], J[0][1] * f[0] + J[1][1] * f[1])
            else:
                ref, q, p, f, tau = (0.0, 0.0), (0.0, 0.0), (0.0, 0.0), (0.0, 0.0), (0.0, 0.0)
            for j, name in enumerate(("hip", "knee")):
                row[f"q.{leg}.{name}"] = q[j]
                row[f"tau.{leg}.{name}"] = tau[j]
            for j, axis in enumerate(("x", "z")):
                row[f"p.{leg}.{axis}"] = p[j]
                row[f"p_ref.{leg}.{axis}"] = ref[j]
                row[f"f.{leg}.{axis}"] = f[j]
            qa = q if zeroed else fold
            for j, name in enumerate(("hip", "knee")):
                key = f"{leg}_{name}"
                motor[key] = pos0[key] + signs[leg][j] * (qa[j] - fold[j]) * gear / (2 * math.pi)
        stamp = start_us + round(t * 1e6)
        fault = scenario in ("legacy", "fault")
        if not (fault and gap[0] <= k < gap[1]):
            legs_rows.append((INVALID_TIME if fault and k == int(9.5 * hz) else stamp, k, row))
        imu_ok = not (fault and imu_out[0] <= k < imu_out[1])
        roll = 0.03 * math.sin(2 * math.pi * t / period) if zeroed else 0.0
        pitch = 0.02 * math.sin(2 * math.pi * t / period + 1.0) if zeroed else 0.0
        if scenario != "legacy":
            roll += rng.uniform(-.0015,.0015)
            pitch += rng.uniform(-.001,.001)
        if scenario == "fault" and 1.5 < t < 1.7:
            roll = float("nan")
        imu_rows.append((stamp + 7000, k, dict(init_err=0, kf_r=0.001, roll=roll, pitch=pitch, ok=int(imu_ok), count=k * 10,
                                               **{f"gyro.{a}": 0.0 for a in "xyz"}, **{f"gyro_raw.{a}": 0.0 for a in "xyz"},
                                               **{"acc.x": 0.0, "acc.y": 0.0, "acc.z": 9.81})))
        motor_values = {f"fb.pos.{m}": v for m, v in motor.items()}
        for motor_id, motor_pos in motor.items():
            prev = last_motor.get(motor_id, motor_pos)
            leg, joint = motor_id.split("_")
            tau = row[f"tau.{leg}.{joint}"]
            motor_values.update({f"fb.vel.{motor_id}": (motor_pos-prev)/dt, f"fb.rotor_pos.{motor_id}": motor_pos,
                                 f"fb.rotor_vel.{motor_id}": (motor_pos-prev)/dt, f"rotor_valid.{motor_id}": int(zeroed),
                                 f"fb.torque.{motor_id}": tau*.90 + rng.uniform(-.03,.03), f"target.{motor_id}": tau})
        last_motor = motor
        motor_rows.append((stamp + 3000, k, motor_values))
    out.mkdir(parents=True)
    (out / "data").mkdir()
    shutil.copyfile(schema_source, out / "schema.json")
    for name, rows in (("legs", legs_rows), ("imu", imu_rows), ("motor_shs", motor_rows)):
        cols = [c["column"] for c in columns(schema, groups[name])]
        with open(out / "data" / f"{name}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["timestamp_us", "sequence", *cols])
            for stamp, seq, values in rows:
                w.writerow([stamp, seq, *[repr(float(values.get(c, 0.0))) if isinstance(values.get(c, 0.0), float)
                                          else values.get(c, 0) for c in cols]])
    meta = dict(name=f"synthetic_trot_seed{seed}", synthetic=True, generator="rosys.motion.synthetic",
                seed=seed, seconds=seconds, schema_fingerprint=schema["fingerprint"],
                note="合成数据：由固件 gait_trot_foot/leg_ik 生成，不是实测；用于演示与测试。",
                firmware_sources=fw.sources, injected=dict(legs_gap_s=[4.0, 4.3], imu_not_ok_s=[7.0, 7.4],
                                                           legs_invalid_timestamp_s=9.5, not_zeroed_until_s=1.0))
    (out / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    return out
