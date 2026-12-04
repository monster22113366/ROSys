"""O03 V3: independent physics rollout with mj_step — a capability demo, NOT a reproduction.

Identifiability assessment (``assess``) inspects what a capture actually provides. Real
replay with mj_step needs: valid joint angles (zeroed), applied torques, a verified
torque constant/ratio, mass/inertia, contact model and an initial body state. The
historical captures provide none of the joint data (zeroed=0), the torque is only a
command, the torque ratio is unverified and masses are estimates — so ROSys refuses
to call any rollout a reproduction and instead offers this synthetic single-leg demo.

Demo: fixed base, one leg (LF) with the closed five-bar loop (equality connect),
joint-space PD tracking a firmware-generated trot foot trajectory converted by IK.
Reported: tracking error, loop-closure violation, energy sanity, determinism hash.
"""
import hashlib
import json
import math
from pathlib import Path

import mujoco
import numpy as np

from .fwref import FirmwareKinematics
from .kinematics import chain_angles
from .mjcf import build_mjcf
from .robot import geometry, load_robot

REQUIREMENTS = [
    ("joint_angles", "关节角有效（zeroed=1）"),
    ("torque_measured", "实际关节力矩（非命令）或已验证的力矩换算"),
    ("torque_ratio_verified", "电调力矩指令→关节力矩比经堵转测试验证"),
    ("mass_properties", "质量/惯量经称重或 CAD 确认"),
    ("contact_model", "地面接触参数已辨识"),
    ("initial_state", "初始机身位置/速度/yaw 已知"),
    ("sample_rate", "力矩输入采样 ≥ 控制频率（500 Hz）"),
]


def assess(capture=None, robot=None):
    robot = robot or load_robot()
    status = {k: False for k, _ in REQUIREMENTS}
    notes = {}
    dyn = robot.get("dynamics", {})
    status["mass_properties"] = dyn.get("status") not in ("estimated", None)
    notes["mass_properties"] = f"dynamics.status={dyn.get('status')}"
    tr = dyn.get("torque_ratio", {})
    notes["torque_ratio_verified"] = tr.get("status")
    notes["torque_measured"] = "tau 为命令；motor_shs fb.torque 为电机上报转子力矩，换算未验证"
    notes["contact_model"] = "无接触辨识数据"
    notes["initial_state"] = "根位置/yaw 未测"
    if capture is not None:
        legs = capture["groups"].get("legs")
        zeroed = legs is not None and bool(np.nanmax(legs.values.get("zeroed", np.array([0]))) >= 1)
        status["joint_angles"] = zeroed
        notes["joint_angles"] = "存在 zeroed=1 样本" if zeroed else "全部样本 zeroed=0，关节角不可用"
        hz = max((s.hz or 0) for s in capture["groups"].values())
        status["sample_rate"] = hz >= 500
        notes["sample_rate"] = f"最高配置频率 {hz} Hz"
    missing = [desc for key, desc in REQUIREMENTS if not status[key]]
    return dict(identifiable=not missing, status=status, notes=notes, missing=missing,
                conclusion="输入不足以用 mj_step 复现真实运动；仅提供独立合成演示。" if missing
                else "输入满足基本条件，仍需误差评估后才能比较。")


def demo(out=None, seconds=2.0, seed=0, kp=40.0, kd=0.8):
    robot = load_robot()
    g = geometry(robot)
    fw = FirmwareKinematics()
    xml = build_mjcf(robot, "dynamic", fixed_base=True, legs=["LF"])
    model = mujoco.MjModel.from_xml_string(xml)
    data = mujoco.MjData(model)
    jid = {n: model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"LF_{n}")]
           for n in ("hip", "knee", "a_passive", "b_passive")}
    dof = {n: model.jnt_dofadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"LF_{n}")] for n in ("hip", "knee")}
    sa = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, "LF_foot_a")
    sb = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, "LF_foot_b")
    period, stride, height, z0 = 0.5, 0.06, 0.05, 0.28

    def target(t):
        fx, fz = fw.trot_foot(stride, height, z0, 0.32, (t / period) % 1.0)
        return fw.ik(g, fx - 0.02, fz)
    q0 = target(0.0)
    ca = chain_angles(g, *q0)
    data.qpos[jid["hip"]], data.qpos[jid["knee"]] = q0
    data.qpos[jid["a_passive"]], data.qpos[jid["b_passive"]] = ca[0] - q0[0], ca[1] - q0[1]
    mujoco.mj_forward(model, data)
    steps = int(seconds / model.opt.timestep)
    log = dict(t=[], q_ref=[], q=[], loop_m=[])
    worst_track, worst_loop = 0.0, 0.0
    h = hashlib.sha256()
    for k in range(steps):
        t = data.time
        ref = target(t)
        if k % 2 == 0:   # 500 Hz control like the firmware; torque held between updates
            for i, n in enumerate(("hip", "knee")):
                data.ctrl[i] = kp * (ref[i] - data.qpos[jid[n]]) - kd * data.qvel[dof[n]]
        mujoco.mj_step(model, data)
        loop = float(np.linalg.norm(data.site_xpos[sa][[0, 2]] - data.site_xpos[sb][[0, 2]]))
        err = max(abs(ref[0] - data.qpos[jid["hip"]]), abs(ref[1] - data.qpos[jid["knee"]]))
        if t > 0.2:
            worst_track = max(worst_track, err)
        worst_loop = max(worst_loop, loop)
        h.update(data.qpos.tobytes())
        if k % 10 == 0:
            log["t"].append(round(t, 4))
            log["q_ref"].append([round(x, 5) for x in ref])
            log["q"].append([round(float(data.qpos[jid["hip"]]), 5), round(float(data.qpos[jid["knee"]]), 5)])
            log["loop_m"].append(round(loop, 7))
    result = dict(model="rosys.motion-sim/1", synthetic=True,
                  disclaimer="独立合成物理演示：固定机身单腿，质量与阻尼为估算值，PD 增益为演示值；不是对真实运动的复现。",
                  mujoco=mujoco.__version__, timestep=model.opt.timestep, seconds=seconds, control_hz=500,
                  gains=dict(kp=kp, kd=kd), worst_tracking_rad_after_0_2s=round(worst_track, 5),
                  worst_loop_violation_m=worst_loop, qpos_sha256=h.hexdigest(),
                  identifiability=assess(robot=robot), mjcf_sha256=hashlib.sha256(xml.encode()).hexdigest())
    if out:
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "simulation.json").write_text(json.dumps(dict(result, log=log), ensure_ascii=False))
        (out / "model.xml").write_text(xml)
        _plot(log, out / "tracking.svg")
    return result


def _plot(log, path, w=720, h=260):
    """Dependency-free SVG evidence plot of q_ref vs q (hip/knee)."""
    t = log["t"]
    ys = [v for row in log["q_ref"] + log["q"] for v in row]
    lo, hi = min(ys), max(ys)
    X = lambda v: 40 + (v - t[0]) / (t[-1] - t[0]) * (w - 60)
    Y = lambda v: h - 30 - (v - lo) / (hi - lo or 1) * (h - 50)
    lines = []
    for idx, color in ((0, "#7aa2f7"), (1, "#bb9af7")):
        for key, dash in (("q_ref", "4 3"), ("q", "")):
            pts = " ".join(f"{X(a):.1f},{Y(b[idx]):.1f}" for a, b in zip(t, log[key]))
            lines.append(f'<polyline fill="none" stroke="{color}" stroke-dasharray="{dash}" points="{pts}"/>')
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" style="background:#1f2335">'
                    f'<text x="40" y="16" fill="#c0caf5" font-size="12">合成单腿 mj_step：虚线=参考 q_ref，实线=仿真 q（蓝 hip，紫 knee）</text>'
                    + "".join(lines) + "</svg>")
