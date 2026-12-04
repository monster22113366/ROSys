"""Generate MJCF for the simplified coaxial five-bar quadruped.

Each leg has two coaxial cranks at the hip (crank A driven by the hip motor, crank B
by the knee motor) and two distal links that meet at the foot. Hinge axes are -y so
that a positive joint angle turns the link from straight down (-z) toward +x, which
is exactly the leg-frame convention of leg_kin.h.

mode="kinematic": the loop is closed analytically (passive angles set from qpos).
mode="dynamic":   an equality <connect> closes the loop and motors act on hip/knee.
qpos0 (all zero, both chains straight down) is a closed configuration, so MuJoCo's
compile-time anchor computation for <connect> is consistent.
"""
from xml.sax.saxutils import quoteattr

from .robot import geometry

CHAIN_OFFSET = 0.022   # lateral spacing of the two chains, schematic only


def _f(*v):
    return " ".join(f"{x:.6g}" for x in v)


def build_mjcf(robot, mode="kinematic", fixed_base=False, legs=None):
    if mode not in ("kinematic", "dynamic"):
        raise ValueError("mode 应为 kinematic 或 dynamic")
    g = geometry(robot)
    dyn = robot.get("dynamics", {})
    l1, l2 = g["l1"], g["l2"]
    bx, by, bz = robot["body"]["size"]
    selected = [leg for leg in robot["legs"] if legs is None or leg["name"] in legs]
    leg_mass = 4 * (dyn.get("thigh_mass", 0.3) + dyn.get("shank_mass", 0.2) + 2 * dyn.get("constraint_link_mass", 0.02))
    body_mass = max(0.1, dyn.get("total_mass", 12.5) - leg_mass)
    damping = dyn.get("joint_damping", 0.05)
    armature = dyn.get("reflected_rotor_inertia", 0.0)
    foot_r = dyn.get("foot_radius", 0.025)
    contact = 'contype="1" conaffinity="1"' if mode == "dynamic" else 'contype="0" conaffinity="0"'
    out = [f'<mujoco model={quoteattr(robot["name"])}>',
           '  <compiler angle="radian" autolimits="true"/>',
           '  <option timestep="0.001" gravity="0 0 -9.81" integrator="implicitfast"/>',
           f'  <default><geom {contact} density="0" friction="0.8 0.02 0.001"/>'
           f'<joint damping="{damping if mode == "dynamic" else 0}" armature="{armature if mode == "dynamic" else 0}"/></default>',
           '  <worldbody>',
           '    <light pos="0 0 2" dir="0 0 -1" directional="true"/>',
           f'    <geom name="floor" type="plane" size="3 3 0.05" rgba="0.2 0.25 0.32 1" {contact}/>']
    root = robot.get("schematic_root_height", {}).get("value", 0.30)
    out.append(f'    <body name="base" pos="0 0 {root}">')
    if not fixed_base:
        out.append('      <freejoint name="root"/>')
    out.append(f'      <geom name="body" type="box" size="{_f(bx / 2, by / 2, bz / 2)}" mass="{body_mass:.4g}" rgba="0.36 0.42 0.62 1" contype="0" conaffinity="0"/>')
    out.append('      <site name="imu" pos="0 0 0" size="0.01"/>')
    masses = dict(a=dyn.get("thigh_mass", 0.3), la=dyn.get("shank_mass", 0.2),
                  b=dyn.get("constraint_link_mass", 0.02), lb=dyn.get("constraint_link_mass", 0.02))
    for leg in selected:
        n = leg["name"]
        hx, hy, hz = leg["hip"]
        side = 1 if hy >= 0 else -1
        for chain, joint, offset, rgba, radius in (("a", "hip", 0.0, "0.48 0.64 0.97 1", 0.014),
                                                   ("b", "knee", side * CHAIN_OFFSET, "0.73 0.6 0.97 0.85", 0.009)):
            out.append(f'      <body name="{n}_crank_{chain}" pos="{_f(hx, hy + offset, hz)}">')
            out.append(f'        <joint name="{n}_{joint}" type="hinge" axis="0 -1 0"/>')
            out.append(f'        <geom name="{n}_crank_{chain}_geom" type="capsule" fromto="0 0 0 0 0 {-l1:.6g}" size="{radius}" mass="{masses[chain]}" rgba="{rgba}" contype="0" conaffinity="0"/>')
            out.append(f'        <body name="{n}_link_{chain}" pos="0 0 {-l1:.6g}">')
            out.append(f'          <joint name="{n}_{chain}_passive" type="hinge" axis="0 -1 0"/>')
            out.append(f'          <geom name="{n}_link_{chain}_geom" type="capsule" fromto="0 0 0 0 0 {-l2:.6g}" size="{radius * 0.8:.4g}" mass="{masses["l" + chain]}" rgba="{rgba}" contype="0" conaffinity="0"/>')
            out.append(f'          <site name="{n}_foot_{chain}" pos="0 0 {-l2:.6g}" size="0.012"/>')
            if chain == "a":
                out.append(f'          <geom name="{n}_foot" type="sphere" pos="0 0 {-l2:.6g}" size="{foot_r}" mass="0.01" rgba="0.88 0.69 0.41 1"/>')
            out.append('        </body>')
            out.append('      </body>')
    out.append('    </body>')
    out.append('  </worldbody>')
    if mode == "dynamic":
        out.append('  <equality>')
        for leg in selected:
            n = leg["name"]
            out.append(f'    <connect name="{n}_loop" body1="{n}_link_a" body2="{n}_link_b" anchor="0 0 {-l2:.6g}"/>')
        out.append('  </equality>')
        out.append('  <actuator>')
        for leg in selected:
            for joint in ("hip", "knee"):
                out.append(f'    <motor name="{leg["name"]}_{joint}_motor" joint="{leg["name"]}_{joint}" gear="1"/>')
        out.append('  </actuator>')
    out.append('</mujoco>')
    return "\n".join(out)
