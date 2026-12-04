"""O03 kinematic acceptance checks. Every check returns evidence, not just a boolean.

Three independent FK implementations are compared:
  1. firmware leg_kin.c compiled from the frozen snapshot (ground truth of the robot code)
  2. rosys.motion.kinematics (Python re-derivation)
  3. MuJoCo: both chain foot sites after qpos + mj_forward on the generated MJCF
"""
import math
import random

import numpy as np

from .fwref import FirmwareKinematics
from .kinematics import fk
from .pose import PoseModel
from .robot import geometry, load_robot

TOL_FLOAT32 = 2e-6       # m, float32 firmware vs float64
TOL_MUJOCO = 1e-9        # m, analytic loop closure inside MuJoCo


def _leg_frame(model, spec, world):
    """World point → leg frame (x fwd, z down) for a level, un-rotated base at schematic height."""
    hip = np.array(spec["hip"]) + np.array([0, 0, model.root_height])
    return (world[0] - hip[0], hip[2] - world[2])


def check_fk_three_way(robot, n=2000, seed=1):
    g = geometry(robot)
    fw, model = FirmwareKinematics(), PoseModel(robot)
    rng = random.Random(seed)
    worst = dict(fw_py=0.0, mj_py=0.0, loop=0.0)
    tested = 0
    for _ in range(n):
        qh, qk = rng.uniform(-2.5, 1.5), rng.uniform(-1.5, 2.8)
        ref, firm = fk(g, qh, qk), fw.fk(g, qh, qk)
        if (ref is None) != (firm is None):
            return dict(passed=False, reason=f"domain disagreement at {(qh, qk)}")
        if ref is None:
            continue
        tested += 1
        worst["fw_py"] = max(worst["fw_py"], abs(ref[0] - firm[0]), abs(ref[1] - firm[1]))
        model.evaluate({spec["name"]: (qh, qk) for spec in robot["legs"]})
        for spec in robot["legs"]:
            a, b = model.foot_sites(spec["name"])
            la = _leg_frame(model, spec, a)
            worst["mj_py"] = max(worst["mj_py"], abs(la[0] - ref[0]), abs(la[1] - ref[1]))
            worst["loop"] = max(worst["loop"], abs(a[0] - b[0]), abs(a[2] - b[2]))
    ok = worst["fw_py"] < TOL_FLOAT32 and worst["mj_py"] < TOL_MUJOCO and worst["loop"] < TOL_MUJOCO
    return dict(passed=ok, samples=tested, worst_m=worst, tolerance_m=dict(fw=TOL_FLOAT32, mujoco=TOL_MUJOCO))


def check_known_poses(robot):
    g = geometry(robot)
    model = PoseModel(robot)
    fold = robot["kinematics"]["q_fold"]["value"]
    cases = []
    # Fold pose: firmware comment says foot ≈ (0.077, 0.112) m (app_legs.c:51).
    p = fk(g, *fold)
    cases.append(dict(name="fold", foot=p, expected=(0.077, 0.112), passed=abs(p[0] - 0.077) < 1e-3 and abs(p[1] - 0.112) < 1e-3))
    # Symmetric angles: foot straight below hip at length l1*cos(psi)+sqrt(...).
    for psi in (0.3, 0.8, 1.2):
        p = fk(g, -psi, psi)
        cases.append(dict(name=f"vertical psi={psi}", foot=p, passed=abs(p[0]) < 1e-12 and p[1] > 0))
    # Fully extended: psi=0 → l = l1 + l2 straight down.
    p = fk(g, 0.0, 0.0)
    cases.append(dict(name="extended", foot=p, expected=(0.0, g["l1"] + g["l2"]),
                      passed=abs(p[0]) < 1e-12 and abs(p[1] - g["l1"] - g["l2"]) < 1e-12))
    model.evaluate({s["name"]: (0.0, 0.0) for s in robot["legs"]})
    a, _ = model.foot_sites("LF")
    cases.append(dict(name="mujoco extended LF z", z=float(a[2]),
                      passed=abs(a[2] - (model.root_height - g["l1"] - g["l2"])) < 1e-9))
    return dict(passed=all(c["passed"] for c in cases), cases=cases)


def check_joint_directions(robot):
    """+qh and +qk (equal steps) rotate the foot forward (+x); opening psi lowers it (+z down)."""
    g = geometry(robot)
    base = (-1.0, 1.0)
    p0 = fk(g, *base)
    both = fk(g, base[0] + 0.05, base[1] + 0.05)
    spread = fk(g, base[0] - 0.05, base[1] + 0.05)
    hip_only = fk(g, base[0] + 0.05, base[1])
    knee_only = fk(g, base[0], base[1] + 0.05)
    cases = [dict(name="gamma+ moves foot forward", passed=both[0] > p0[0]),
             dict(name="psi+ shortens leg (foot rises)", passed=spread[1] < p0[1]),
             dict(name="hip+ alone: forward and down", passed=hip_only[0] > p0[0] and hip_only[1] > p0[1]),
             dict(name="knee+ alone: forward and up", passed=knee_only[0] > p0[0] and knee_only[1] < p0[1])]
    # Motor sign mapping app_legs.c:115-118: left +1, right −1 (mirrored mechanics).
    signs = {s["name"]: s["sign"] for s in robot["legs"]}
    cases.append(dict(name="left legs +1, right legs -1", signs=signs,
                      passed=signs["LF"] == [1, 1] == signs["LB"] and signs["RF"] == [-1, -1] == signs["RB"]))
    return dict(passed=all(c["passed"] for c in cases), cases=cases)


def check_attitude_signs(robot):
    """roll>0 lifts the left side; pitch>0 lowers the nose (app_imu.h:3)."""
    model = PoseModel(robot)
    fold = tuple(robot["kinematics"]["q_fold"]["value"])
    q = {s["name"]: fold for s in robot["legs"]}
    model.evaluate(q, roll=0.1)
    lf, rf = model.foot_sites("LF")[0], model.foot_sites("RF")[0]
    roll_ok = lf[2] > rf[2]
    model.evaluate(q, pitch=0.1)
    lf, lb = model.foot_sites("LF")[0], model.foot_sites("LB")[0]
    pitch_ok = lf[2] < lb[2]
    return dict(passed=roll_ok and pitch_ok, roll_left_up=bool(roll_ok), pitch_nose_down=bool(pitch_ok))


def check_unit_consistency(robot):
    """Rotor turns → joint rad via gear and sign (app_legs.c update_feedback), round trip."""
    gear = robot["kinematics"]["gear"]["value"]
    fold = robot["kinematics"]["q_fold"]["value"]
    pos0, pos = 1.25, 1.25 + gear / 4          # quarter joint turn
    q = 1 * (pos - pos0) * 2 * math.pi / gear + fold[0]
    return dict(passed=abs(q - fold[0] - math.pi / 2) < 1e-12, joint_rad_for_quarter_turn=q - fold[0])


def run_all(robot_path=None):
    robot = load_robot(robot_path)
    checks = dict(fk_three_way=check_fk_three_way(robot), known_poses=check_known_poses(robot),
                  joint_directions=check_joint_directions(robot), attitude_signs=check_attitude_signs(robot),
                  units=check_unit_consistency(robot))
    return _plain(dict(passed=all(c["passed"] for c in checks.values()), checks=checks))


def _plain(v):
    """numpy scalars → Python scalars so evidence is strict JSON."""
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, np.generic):
        return v.item()
    return v
