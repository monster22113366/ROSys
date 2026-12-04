"""Build the rosys.motion/1 document: scene, per-frame MuJoCo poses and full-resolution signals.

Poses are evaluated with qpos + mj_forward at every Legs/IMU sample instant (union
timeline). If that exceeds ``max_frames`` the pose timeline is thinned to an even
grid; raw signals are never thinned (the viewer only downsamples for display).
"""
import hashlib
import json
import math

import numpy as np

from rosys import __version__
from .capture import read_capture
from .pose import PoseModel
from .robot import load_robot
from .state import LEGS, has_rotor_fields, replay_source, rotor_valid_column

MODEL = "rosys.motion/1"
SIGNALS = {
    "legs": [("q", "measured", "rad"), ("p", "derived", "m"), ("p_ref", "commanded", "m"), ("f", "virtual", "N"),
             ("tau", "commanded", "Nm"), ("trot_phase", "commanded", "cycle"), ("mode", "state", "enum"),
             ("zeroed", "state", "bool"), ("fault", "state", "enum")],
    "imu": [("roll", "measured", "rad"), ("pitch", "measured", "rad"), ("gyro", "measured", "rad/s"), ("ok", "state", "bool")],
    "motor_shs": [("fb.pos", "measured", "turn"), ("fb.vel", "measured", "turn/s"),
                  ("fb.rotor_pos", "measured", "turn"), ("fb.rotor_vel", "measured", "turn/s"),
                  ("rotor_valid", "state", "bool"), ("fb.rotor_valid", "state", "bool"),
                  ("fb.torque", "measured", "Nm"), ("target", "commanded", "mode-dependent")],
    "ctrl": [("exec_us", "measured", "us")],
}


def _round(v, digits=6):
    return None if v is None or not math.isfinite(v) else round(float(v), digits)


def _rotate(quat, v):
    w, x, y, z = quat
    vx, vy, vz = v
    # v' = q v q*, expanded
    tx, ty, tz = 2 * (y * vz - z * vy), 2 * (z * vx - x * vz), 2 * (x * vy - y * vx)
    return (vx + w * tx + y * tz - z * ty, vy + w * ty + z * tx - x * tz, vz + w * tz + x * ty - y * tx)


def _signals(capture):
    out = []
    for group, specs in SIGNALS.items():
        series = capture["groups"].get(group)
        if series is None:
            continue
        modern = group == "motor_shs" and has_rotor_fields(series.values)
        for column, meta in series.meta.items():
            for field, kind, unit in specs:
                if meta["field"] == field:
                    if modern and field in ("fb.pos", "fb.vel"):
                        continue
                    values = series.values[column]
                    if group == "motor_shs" and field in ("fb.rotor_pos", "fb.rotor_vel"):
                        motor = column.rsplit(".", 1)[-1]
                        valid = rotor_valid_column(series.values, motor)
                        values = [None] * len(values) if valid is None else np.where(series.values[valid] == 1, values, np.nan)
                    out.append(dict(group=group, name=column, kind=kind, unit=meta.get("unit") or unit,
                                    values=[_round(v) for v in values]))
    return out


def build_trace(capture_path, robot_path=None, max_frames=20000):
    capture = read_capture(capture_path)
    robot = load_robot(robot_path)
    model = PoseModel(robot)
    source = replay_source(capture)
    stamps = sorted({float(t) for name in ("legs", "imu") if name in capture["groups"]
                     for t in capture["groups"][name].valid_t})
    if not stamps:
        raise ValueError("实验中没有带有效时间戳的 Legs/IMU 样本")
    thinned = len(stamps) > max_frames
    if thinned:
        stamps = list(np.linspace(stamps[0], stamps[-1], max_frames))
    poses, q_status, attitude, feet_ref, feet_fw, forces, modes = [], [], [], [], [], [], []
    counts = dict(measured_q=0, unknown_q=0, measured_attitude=0, unknown_attitude=0)
    for t in stamps:
        st = source.sample(t)
        q = {leg: st["legs"][leg]["q"] for leg in LEGS}
        att = st.get("attitude")
        model.evaluate(q, *(att or (0.0, 0.0)))
        base = model.data.xpos[1].copy(), model.data.xquat[1].copy()
        poses.append([_round(v, 5) for v in model.body_poses().ravel()])
        q_status.append([st["legs"][leg]["q_status"] for leg in LEGS])
        attitude.append(st["attitude_status"])
        counts["measured_q"] += sum(s == "measured" for s in q_status[-1])
        counts["unknown_q"] += sum(s != "measured" for s in q_status[-1])
        counts["measured_attitude" if att else "unknown_attitude"] += 1
        modes.append(st["mode"])
        refs, fws, fs = [], [], []
        for spec in robot["legs"]:
            entry = st["legs"][spec["name"]]
            for target, value in ((refs, entry["p_ref"]), (fws, entry["p"])):
                if value and all(v is not None and math.isfinite(v) for v in value):
                    local = (spec["hip"][0] + value[0], spec["hip"][1], spec["hip"][2] - value[1])
                    world = _rotate(base[1], local)
                    target.extend(_round(base[0][i] + world[i], 5) for i in range(3))
                else:
                    target.extend([None] * 3)
            f = entry["f"]
            if f and all(v is not None and math.isfinite(v) for v in f):
                # Leg-frame force on ground (x fwd, z down) → body frame (z up) → world.
                fs.extend(_round(v, 4) for v in _rotate(base[1], (f[0], 0.0, -f[1])))
            else:
                fs.extend([None] * 3)
        feet_ref.append(refs)
        feet_fw.append(fws)
        forces.append(fs)
    groups = {name: dict(count=len(s), hz=s.hz, t=[_round(v, 1) for v in s.t],
                         invalid_timestamps=int(np.isnan(s.t).sum()))
              for name, s in capture["groups"].items() if name in SIGNALS}
    doc = dict(model=MODEL, tool=__version__,
               robot=dict(name=robot["name"], disclaimer=robot["disclaimer"], sources=robot["sources"],
                          frames=robot["frames"], legs=[leg["name"] for leg in robot["legs"]],
                          kinematics={k: robot["kinematics"][k] for k in ("formula", "l1", "l2", "q_fold")}),
               capture=dict(name=capture["name"], path=capture["path"], synthetic=capture["synthetic"],
                            schema_fingerprint=capture["schema"]["fingerprint"],
                            elf_sha256=capture["metadata"].get("elf_sha256"),
                            note=capture["metadata"].get("note"), enums=capture["enums"]),
               scene=dict(bodies=model.bodies, geoms=model.geoms(), mjcf_sha256=hashlib.sha256(model.xml.encode()).hexdigest()),
               frames=dict(t=[_round(v, 1) for v in stamps], thinned=thinned, poses=poses, q_status=q_status,
                           attitude=attitude, mode=modes, feet_ref=feet_ref, feet_fw=feet_fw, force=forces),
               groups=groups, signals=_signals(capture), counts=counts,
               semantics=dict(
                   root="根位置与 yaw 未测量：机身固定在示意高度，yaw=0。",
                   q="关节角仅在 zeroed=1、样本未过期且有限时视为实测；否则为 unknown，腿以折叠位姿虚影绘制。",
                   attitude="roll/pitch 仅在 IMU ok=1 且未过期时使用；否则姿态未知，机身按水平示意绘制。",
                   p="足端 p 由固件按实测关节角正解得到（derived）。",
                   p_ref="足端目标 p_ref 是控制命令，不是实际位置；未零位时固件内容无意义，不显示。",
                   f="虚拟力 f 是 VMC 计算的期望足端对地力，不是测得接触力。",
                   tau="tau 是关节力矩命令，不是实测力矩。",
                   rotor="转子角和速度与关节角独立。新版取 fb.rotor_pos / fb.rotor_vel，仅在 rotor_valid=1 时显示；只有旧档用 fb.pos / fb.vel。",
                   stale=f"样本超过该组配置周期 3 倍未更新即视为过期；不插值、不外推。"))
    return doc


def dumps(doc):
    return json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
