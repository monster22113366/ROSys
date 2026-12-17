"""Unified motion state for live and replay (O03 V1/V2).

``sample(t_us)`` returns what is known at time t from the latest sample at or before t
in every group (zero-order hold, no interpolation, no extrapolation). Each quantity
carries a provenance class and age; nothing is filled with zero to look measured.

Provenance classes
- measured:  reported by sensors/encoders (IMU attitude, joint angles after zeroing)
- derived:   computed by firmware from measured values (foot position p)
- commanded: controller outputs (foot target p_ref, joint torque command tau)
- virtual:   VMC virtual force f (not a measured contact force)
- schematic: drawn for orientation only (root position, yaw)
- unknown:   not available (not zeroed, missing, stale, outside kinematic domain)
"""
import bisect
from collections import deque

import numpy as np

LEGS = ("LF", "RF", "LB", "RB")
IMU_ATTITUDE = dict(source_group="imu",roll="roll",pitch="pitch",valid="ok",unit="rad")
STALE_FACTOR = 3.0          # a sample older than 3 configured periods is stale
ROTOR_FIELDS = ("fb.rotor_pos", "fb.rotor_vel", "rotor_valid", "fb.rotor_valid")


def has_rotor_fields(columns):
    """Select the explicit-validity format for the whole motor group, not per value."""
    return any(column.rsplit(".", 1)[0] in ROTOR_FIELDS for column in columns)


def rotor_valid_column(columns, motor):
    """The archived firmware schema calls this rotor_valid (without fb.)."""
    return next((key for field in ROTOR_FIELDS[2:] if (key := f"{field}.{motor}") in columns), None)


def _rotor_value(row, motor, field, modern):
    if modern:
        valid = rotor_valid_column(row, motor)
        if valid is None or row[valid] != 1:
            return None
    value = row.get(f"fb.{'rotor_' if modern else ''}{field}.{motor}")
    return value if value is not None and np.isfinite(value) else None


def staleness_limit(hz):
    return STALE_FACTOR * 1e6 / hz if hz else 1e6


class _Row:
    """Read-only view of one sample in columnar storage (no per-row dict copies)."""
    __slots__ = ("values", "i")

    def __init__(self, values, i):
        self.values, self.i = values, i

    def get(self, key, default=None):
        col = self.values.get(key)
        return default if col is None else float(col[self.i])

    def __getitem__(self, key):
        return float(self.values[key][self.i])

    def __contains__(self, key):
        return key in self.values


class _Group:
    """Time-ordered samples of one group: columnar arrays (replay) or a bounded deque (live)."""

    def __init__(self, name, hz, t=None, values=None, capacity=None):
        self.name, self.hz, self.limit = name, hz, staleness_limit(hz)
        self.live = t is None
        self.modern_rotor = name == "motor_shs" and has_rotor_fields(values or {})
        if self.live:
            self.t, self.rows = deque(maxlen=capacity), deque(maxlen=capacity)
        else:
            keep = np.isfinite(t)
            order = np.argsort(t[keep], kind="stable")
            self.t = t[keep][order]
            self.values = {k: v[keep][order] for k, v in values.items()}

    def push(self, t, row):
        if not self.live:
            raise TypeError("回放数据只读")
        if not np.isfinite(t):
            raise ValueError(f"{self.name}: 时间必须有限")
        if self.t and t < self.t[-1]:
            raise ValueError(f"{self.name}: 时间倒退 {t} < {self.t[-1]}")
        if self.name == "motor_shs" and not self.modern_rotor:
            self.modern_rotor = has_rotor_fields(row)
        self.t.append(t)
        self.rows.append(row)

    def at(self, t):
        if self.live:
            i = bisect.bisect_right(self.t, t) - 1
            return (None, None) if i < 0 else (self.rows[i], t - self.t[i])
        i = int(np.searchsorted(self.t, t, side="right")) - 1
        return (None, None) if i < 0 else (_Row(self.values, i), t - float(self.t[i]))


class MotionState(dict):
    pass


class StateSource:
    """Shared by replay and live. ``enums`` maps names for display only."""

    def __init__(self, groups, clock_domain=None):
        self.groups = groups
        self.clock_domain=clock_domain

    def gap_start(self, group, stamp):
        source=self.groups.get(group)
        if source is None:
            return None
        index=bisect.bisect_left(source.t,stamp)-1
        if index<0:
            return None
        expires=source.t[index]+source.limit
        return float(expires) if stamp>expires else None

    def mapped_values(self, t, mapping, fields):
        domain=mapping.get("clock_domain")
        if domain is not None and domain!=self.clock_domain:
            return None,"unknown:clock-domain"
        if t is None or not np.isfinite(t):
            return None,"unknown:timestamp"
        group = self.groups.get(mapping["source_group"])
        if group is None:
            return None,"missing"
        row,age = group.at(t)
        if row is None:
            return None,"missing"
        if age > group.limit:
            return None,"stale"
        flag=mapping.get("valid")
        if flag and row.get(flag)!=1:
            return None,"unknown:invalid"
        values=tuple(row.get(field) for field in fields)
        if any(v is None or not np.isfinite(v) for v in values):
            return None,"unknown:non-finite"
        return tuple(float(value) for value in values),"measured"

    def mapped_attitude(self, t, mapping):
        values,status=self.mapped_values(t,mapping,(mapping["roll"],mapping["pitch"]))
        if values is None:
            return None,status
        factor=np.pi/180 if mapping.get("unit")=="deg" else 1
        return tuple(v*factor for v in values),status

    def sample(self, t):
        state = MotionState(t=t, legs={}, attitude=None, notes=[])
        legs, age = self.groups["legs"].at(t) if "legs" in self.groups else (None, None)
        _, imu_age = self.groups["imu"].at(t) if "imu" in self.groups else (None, None)
        motor_group = self.groups.get("motor_shs")
        motor, motor_age = motor_group.at(t) if motor_group is not None else (None, None)
        legs_stale = legs is not None and age > self.groups["legs"].limit
        for leg in LEGS:
            entry = dict(q=None, q_status="missing", p=None, p_ref=None, f=None, tau=None, phase=None)
            if legs is not None:
                zeroed = legs.get("zeroed") == 1
                q = (legs.get(f"q.{leg}.hip"), legs.get(f"q.{leg}.knee"))
                finite = all(v is not None and np.isfinite(v) for v in q)
                if legs_stale:
                    entry["q_status"] = "stale"
                elif not zeroed:
                    entry["q_status"] = "unknown:not-zeroed"
                elif not finite:
                    entry["q_status"] = "unknown:non-finite"
                else:
                    entry.update(q=q, q_status="measured")
                if not legs_stale and zeroed:
                    entry["p"] = (legs.get(f"p.{leg}.x"), legs.get(f"p.{leg}.z"))
                # Before zeroing app_legs.c copies the zero-initialised feedback into p_ref and outputs no
                # force/torque, so these values carry no meaning and are withheld.
                if not legs_stale and zeroed:
                    entry["p_ref"] = (legs.get(f"p_ref.{leg}.x"), legs.get(f"p_ref.{leg}.z"))
                    entry["f"] = (legs.get(f"f.{leg}.x"), legs.get(f"f.{leg}.z"))
                    entry["tau"] = (legs.get(f"tau.{leg}.hip"), legs.get(f"tau.{leg}.knee"))
                    entry["phase"] = legs.get(f"trot_phase.{leg}")
            if motor is not None and motor_age <= motor_group.limit:
                for field in ("pos", "vel"):
                    entry[f"rotor_{field}"] = tuple(
                        _rotor_value(motor, f"{leg}_{joint}", field, motor_group.modern_rotor)
                        for joint in ("hip", "knee")
                    )
            state["legs"][leg] = entry
        state["legs_age_us"] = age
        state["mode"] = None if legs is None or legs_stale else legs.get("mode")
        state["fault"] = None if legs is None or legs_stale else legs.get("fault")
        attitude,status=self.mapped_attitude(t,IMU_ATTITUDE)
        state["attitude"]=attitude
        state["attitude_status"]="unknown:imu-not-ok" if status=="unknown:invalid" else status
        state["imu_age_us"] = imu_age
        state["root"] = "schematic"          # position and yaw are never measured
        return state


def replay_source(capture):
    groups = {name: _Group(name, s.hz, s.t, s.values) for name, s in capture["groups"].items()
              }
    return StateSource(groups,capture["metadata"].get("clock_domain"))


def live_source(hz, capacity=4096, clock_domain=None):
    """Live variant: push(group, t_us, row) as frames arrive; sample() is identical to replay."""
    src = StateSource({name: _Group(name, rate, capacity=capacity) for name,rate in hz.items()},clock_domain)
    src.push = lambda group, t, row: src.groups[group].push(t, row) if group in src.groups else None
    return src
