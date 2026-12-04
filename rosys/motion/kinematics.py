"""Reference planar kinematics of the coaxial five-bar leg, written from leg_kin.h's conventions.

Leg frame: origin at hip axis, +x forward, +z DOWN; angles from +z toward +x.
This module is the independent reference that MuJoCo results and the firmware's
compiled C code are cross-checked against (tests/test_motion.py).
"""
import math


def fk(g, qh, qk):
    """Foot (x, z_down) for motor angles; None where the firmware's leg_fk would fail."""
    gamma, psi = 0.5 * (qh + qk), 0.5 * (qk - qh)
    radicand = g["l2"] ** 2 - (g["l1"] * math.sin(psi)) ** 2
    if radicand < 0 or not all(map(math.isfinite, (qh, qk))):
        return None
    length = g["l1"] * math.cos(psi) + math.sqrt(radicand)
    return (length * math.sin(gamma), length * math.cos(gamma))


def ik(g, x, z):
    length = math.hypot(x, z)
    if not (g["l_min"] <= length <= g["l_max"]) or length <= 0:
        return None
    gamma = math.atan2(x, z)
    c = (length ** 2 + g["l1"] ** 2 - g["l2"] ** 2) / (2 * g["l1"] * length)
    psi = math.acos(max(-1.0, min(1.0, c)))
    return gamma - psi, gamma + psi


def chain_angles(g, qh, qk):
    """Absolute angles of both distal links (from crank tips to the foot), leg frame.

    Returns (alpha_a, alpha_b, foot) or None. Crank A is driven by qh, crank B by qk.
    Distal joint angles relative to their crank are alpha - q.
    """
    foot = fk(g, qh, qk)
    if foot is None:
        return None
    ax, az = g["l1"] * math.sin(qh), g["l1"] * math.cos(qh)
    bx, bz = g["l1"] * math.sin(qk), g["l1"] * math.cos(qk)
    alpha_a = math.atan2(foot[0] - ax, foot[1] - az)
    alpha_b = math.atan2(foot[0] - bx, foot[1] - bz)
    return alpha_a, alpha_b, foot


def leg_to_world(hip, x, z_down):
    """Leg-frame point to body frame (z up), before root rotation."""
    return (hip[0] + x, hip[1], hip[2] - z_down)


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi
