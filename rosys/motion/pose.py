"""Kinematic pose reconstruction with MuJoCo: qpos + mj_forward (O03 V1).

Only measured quantities enter qpos as measured: motor-side joint angles (when the
firmware reports them as valid) and IMU roll/pitch. Root position and yaw are not
measured: they are set to a fixed schematic value and reported as such.
"""
import math

import mujoco
import numpy as np

from .kinematics import chain_angles
from .mjcf import build_mjcf
from .robot import geometry


def euler_zyx_quat(roll, pitch, yaw=0.0):
    """Quaternion (w, x, y, z) of R = Rz(yaw) Ry(pitch) Rx(roll), the firmware's ZYX convention."""
    cr, sr = math.cos(roll / 2), math.sin(roll / 2)
    cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
    cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
    return (cr * cp * cy + sr * sp * sy, sr * cp * cy - cr * sp * sy,
            cr * sp * cy + sr * cp * sy, cr * cp * sy - sr * sp * cy)


class PoseModel:
    def __init__(self, robot):
        self.robot = robot
        self.g = geometry(robot)
        self.xml = build_mjcf(robot, "kinematic")
        self.model = mujoco.MjModel.from_xml_string(self.xml)
        self.data = mujoco.MjData(self.model)
        m = self.model
        self.legs = [leg["name"] for leg in robot["legs"]]
        self.adr = {}
        for n in self.legs:
            for j in ("hip", "knee", "a_passive", "b_passive"):
                self.adr[(n, j)] = m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{n}_{j}")]
        root = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, "root")
        self.root_adr = m.jnt_qposadr[root]
        self.root_height = robot.get("schematic_root_height", {}).get("value", 0.30)
        self.bodies = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, i) for i in range(1, m.nbody)]
        self.sites = {n: (mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, f"{n}_foot_a"),
                          mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, f"{n}_foot_b")) for n in self.legs}

    def evaluate(self, q, roll=0.0, pitch=0.0):
        """q: {leg: (qh, qk) or None}. Returns poses and per-leg validity.

        A leg whose angles are None or outside the five-bar domain keeps the fold
        pose in qpos but is flagged invalid; callers must render it as unknown.
        """
        d = self.data
        d.qpos[:] = 0
        d.qpos[self.root_adr:self.root_adr + 3] = (0, 0, self.root_height)
        d.qpos[self.root_adr + 3:self.root_adr + 7] = euler_zyx_quat(roll, pitch)
        valid = {}
        fold = self.robot["kinematics"]["q_fold"]["value"]
        for n in self.legs:
            angles = q.get(n)
            chain = chain_angles(self.g, *angles) if angles is not None else None
            valid[n] = chain is not None
            qh, qk = angles if chain is not None else fold
            chain = chain or chain_angles(self.g, *fold)
            d.qpos[self.adr[(n, "hip")]] = qh
            d.qpos[self.adr[(n, "knee")]] = qk
            d.qpos[self.adr[(n, "a_passive")]] = chain[0] - qh
            d.qpos[self.adr[(n, "b_passive")]] = chain[1] - qk
        mujoco.mj_forward(self.model, d)
        return valid

    def body_poses(self):
        return np.concatenate([self.data.xpos[1:], self.data.xquat[1:]], axis=1)

    def foot_sites(self, leg):
        a, b = self.sites[leg]
        return self.data.site_xpos[a].copy(), self.data.site_xpos[b].copy()

    def geoms(self):
        """Static render description: one entry per visual geom with its body and local pose."""
        m = self.model
        out = []
        for i in range(m.ngeom):
            body = m.geom_bodyid[i]
            if body == 0:
                continue
            kind = mujoco.mjtGeom(m.geom_type[i]).name.removeprefix("mjGEOM_").lower()
            out.append(dict(name=mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, i), body=int(body) - 1, type=kind,
                            size=[round(float(x), 6) for x in m.geom_size[i]],
                            pos=[round(float(x), 6) for x in m.geom_pos[i]],
                            quat=[round(float(x), 6) for x in m.geom_quat[i]],
                            rgba=[round(float(x), 3) for x in m.geom_rgba[i]]))
        return out
