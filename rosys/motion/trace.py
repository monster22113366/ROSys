"""Build the rosys.motion/1 document: scene, per-frame MuJoCo poses and full-resolution signals.

Poses are evaluated with qpos + mj_forward at every Legs/IMU sample instant (union
timeline). If that exceeds ``max_frames`` the pose timeline is thinned to an even
grid; raw signals are never thinned (the viewer only downsamples for display).
"""
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from rosys import __version__
from .capture import read_capture
from .kinematics import ik
from .pose import PoseModel, euler_zyx_quat
from .robot import load_robot
from .state import IMU_ATTITUDE, LEGS, has_rotor_fields, replay_source, rotor_valid_column, staleness_limit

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


def _signals(capture,source):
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
                    flag = ("zeroed" if group == "legs" and kind != "state" else
                            "ok" if group == "imu" and kind == "measured" else None)
                    if flag:
                        out.append(dict(group=group, name=column + " (raw)", kind="diagnostic", unit=meta.get("unit") or unit,
                                        values=[_round(v) for v in values]))
                        mask = np.asarray(series.values.get(flag, np.zeros(len(values)))) == 1
                        if group == "imu" and field in ("roll", "pitch"):
                            for axis in ("roll", "pitch"):
                                mask &= np.isfinite(series.values.get(axis, np.full(len(values), np.nan)))
                        values = np.where(mask, values, np.nan)
                        if group=="imu" and field in ("roll","pitch"):
                            values=[attitude_value(source,t,IMU_ATTITUDE,field)[0] for t in series.t]
                    if group == "motor_shs" and field in ("fb.rotor_pos", "fb.rotor_vel"):
                        motor = column.rsplit(".", 1)[-1]
                        valid = rotor_valid_column(series.values, motor)
                        values = [None] * len(values) if valid is None else np.where(series.values[valid] == 1, values, np.nan)
                    label = "synthetic-feedback" if kind == "measured" and capture["synthetic"] else kind
                    out.append(dict(group=group, name=column, kind=label, unit=meta.get("unit") or unit,
                                    values=[_round(v) for v in values]))
    return out


def attitude_value(source,t,mapping,axis):
    pair,status=source.mapped_attitude(t,mapping)
    return (_round(pair[axis=="pitch"]) if pair is not None else None),status


class Renderer:
    """Same observation-state and pose adapter for live and replay consumers."""

    def __init__(self, robot_path=None):
        config = json.loads(Path(robot_path).read_text()) if robot_path else {}
        if not isinstance(config,dict):
            raise ValueError("模型描述须为 JSON 对象")
        self.rigid = config if config.get("model") == "rosys.rigid/1" else None
        if self.rigid:
            for name,mapping in [("actual",config),("target",config.get("target"))]:
                if mapping is None:
                    continue
                if not isinstance(mapping,dict) or any(not isinstance(mapping.get(k),str) or not mapping[k].strip() for k in ("source_group","roll","pitch")):
                    raise ValueError(f"{name} 映射需要 source_group、roll、pitch")
                if mapping.get("unit","rad") not in ("rad","deg") or not isinstance(mapping.get("valid"),(str,type(None))):
                    raise ValueError(f"{name} 映射的单位或有效性字段无效")
            if not isinstance(config.get("size"),list) or len(config["size"])!=3 or any(type(v) not in (float,int) or not 0<v<10 for v in config["size"]):
                raise ValueError("刚体尺寸无效")
            if not isinstance(config.get("name"),str) or not config["name"].strip() or not isinstance(config.get("height"),(int,float)) or not math.isfinite(config["height"]):
                raise ValueError("刚体需要名称和有限的根高度")
            if not isinstance(config.get("rgba"),list) or len(config["rgba"])!=4 or any(type(v) not in (int,float) or not 0<=v<=1 for v in config["rgba"]):
                raise ValueError("刚体颜色须为四个 0–1 RGBA 数值")
            self.robot = dict(name=config["name"], disclaimer="固定根位置；姿态由信号映射恢复。",
                              frames=dict(world="右手系，+Z 向上，长度 m，角度 rad"), legs=[], sources={})
            self.scene = dict(bodies=[config["name"]], geoms=[dict(name="body", body=0, type="box", size=config["size"],
                pos=[0,0,0], quat=[1,0,0,0], rgba=config["rgba"])],
                mjcf_sha256=hashlib.sha256(Path(robot_path).read_bytes()).hexdigest())
            self.groups={config["source_group"]}
            if config.get("target"):
                self.groups.add(config["target"]["source_group"])
            for key in ("vectors","curves"):
                rows=config.get(key,[])
                if not isinstance(rows,list) or len(rows)>24:
                    raise ValueError(f"{key} 须为最多 24 项的配置列表")
                for row in rows:
                    if not isinstance(row,dict) or any(not isinstance(row.get(k),str) or not row[k].strip() for k in ("name","source_group","unit")):
                        raise ValueError(f"{key} 须配置 name、source_group 和 unit")
                    fields=row.get("fields") if key=="vectors" else [row.get("field")]
                    if not isinstance(fields,list) or len(fields)!=(3 if key=="vectors" else 1) or not all(isinstance(v,str) and v.strip() for v in fields):
                        raise ValueError(f"{key} 的字段映射格式无效")
                    if key=="vectors" and (row.get("frame","world") not in ("world","local") or
                            not isinstance(row.get("scale"),(float,int)) or not 0 < row["scale"] <= 10):
                        raise ValueError("矢量需要正的显示比例 scale，坐标系应为 world 或 local")
            self.scene["vectors"]=[dict(name=v["name"],unit=v["unit"],scale=v["scale"],frame=v.get("frame","world"))
                                   for v in config.get("vectors",[])]
            self.groups.update(v["source_group"] for v in config.get("vectors",[]))
        else:
            robot = self.spec = load_robot(robot_path)
            self.model = model = PoseModel(robot)
            self.robot = dict(name=robot["name"], disclaimer=robot["disclaimer"], sources=robot["sources"],
                              frames=robot["frames"], legs=[leg["name"] for leg in robot["legs"]],
                              kinematics={k: robot["kinematics"][k] for k in ("formula", "l1", "l2", "q_fold")})
            self.scene = dict(bodies=model.bodies, geoms=model.geoms(), mjcf_sha256=hashlib.sha256(model.xml.encode()).hexdigest())
            self.groups={"legs","imu"}

    def sample(self, source, t):
        if not self.rigid:
            return self.frame(source.sample(t))
        att,status=source.mapped_attitude(t,self.rigid)
        target,_=source.mapped_attitude(t,self.rigid["target"]) if self.rigid.get("target") else (None,None)
        vectors=[source.mapped_values(t,row,row["fields"])[0] for row in self.rigid.get("vectors",[])]
        return self.frame(dict(attitude=att, attitude_status=status, target=target,vectors=vectors))

    def curves(self):
        mappings=[("measured",self.rigid or IMU_ATTITUDE)]
        if self.rigid and self.rigid.get("target"):
            mappings.append(("commanded",self.rigid["target"]))
        for kind,mapping in mappings:
            for axis in ("roll","pitch"):
                yield dict(group=mapping["source_group"], name=axis if kind=="measured" else "target "+axis,
                           field=mapping[axis],kind=kind,unit="rad"),mapping,axis
        if self.rigid:
            for mapping in self.rigid.get("curves",[]):
                yield dict(group=mapping["source_group"],name=mapping["name"],field=mapping["field"],
                           kind=mapping.get("kind","diagnostic"),unit=mapping["unit"]),mapping,None

    def curve_schema(self):
        return [row for row,_,_ in self.curves()]

    def curve_values(self,source,t,group=None):
        for row,mapping,axis in self.curves():
            if group is not None and row["group"]!=group:
                continue
            if axis:
                value,status=attitude_value(source,t,mapping,axis)
            else:
                pair,status=source.mapped_values(t,mapping,[row["field"]])
                value=_round(pair[0]) if pair is not None else None
            quality="Valid" if status=="measured" else "Missing" if status in ("stale","missing") else (
                "Invalid" if status in ("unknown:invalid","unknown:non-finite") else "Unknown")
            yield dict(**row,t=t,value=value,quality=quality,reason=status)

    def curve_gaps(self,source,t):
        for row in self.curve_schema():
            gap=source.gap_start(row["group"],t)
            if gap is not None:
                yield dict(**row,t=gap,value=None,quality="Missing",reason="stale")

    def frame(self, state):
        att = state.get("attitude")
        if self.rigid:
            pose = [0,0,self.rigid["height"],*euler_zyx_quat(*(att or (0,0)))]
            return dict(poses=[_round(v,5) for v in pose], q_status=[], attitude=state["attitude_status"],
                        mode=None, feet_ref=[], feet_fw=[], force=[],
                        vectors=state.get("vectors",[]),
                        target_pose=[0,0,self.rigid["height"],*euler_zyx_quat(*state["target"])] if state.get("target") else None)
        specs = self.spec["legs"]
        q = {leg["name"]: state["legs"][leg["name"]]["q"] for leg in specs}
        valid = self.model.evaluate(q, *(att or (0.0, 0.0)))
        base = self.model.data.xpos[1], self.model.data.xquat[1]
        refs, fws, fs, statuses = [], [], [], []
        for spec in specs:
            entry = state["legs"][spec["name"]]
            statuses.append(entry["q_status"] if entry["q"] is None or valid[spec["name"]] else "unknown:kinematic-domain")
            for target, value in ((refs, entry["p_ref"]), (fws, entry["p"])):
                if value and all(v is not None and math.isfinite(v) for v in value):
                    local = (spec["hip"][0]+value[0], spec["hip"][1], spec["hip"][2]-value[1])
                    world = _rotate(base[1], local)
                    target.extend(_round(base[0][i]+world[i],5) for i in range(3))
                else:
                    target.extend([None]*3)
            f = entry["f"]
            fs.extend((_round(v,4) for v in _rotate(base[1],(f[0],0,-f[1])))
                      if f and all(v is not None and math.isfinite(v) for v in f) else [None]*3)
        pose = [_round(v,5) for v in self.model.body_poses().ravel()]
        targets = {}
        for spec in specs:
            name = spec["name"]
            ref = state["legs"][name]["p_ref"]
            if ref and all(v is not None and math.isfinite(v) for v in ref):
                targets[name] = ik(self.model.g, *ref)
        target_pose = None
        if len(targets) == len(specs) and all(v is not None for v in targets.values()):
            if all(self.model.evaluate(targets, *(att or (0,0))).values()):
                target_pose = [_round(v,5) for v in self.model.body_poses().ravel()]
        return dict(poses=pose, q_status=statuses, target_pose=target_pose,
                    attitude=state["attitude_status"], mode=_round(state["mode"]), feet_ref=refs, feet_fw=fws, force=fs)


def build_trace(capture_path, robot_path=None, max_frames=20000):
    capture = read_capture(capture_path)
    renderer = Renderer(robot_path)
    source = replay_source(capture)
    stamps = sorted({float(t) for name in renderer.groups if name in capture["groups"]
                     for t in capture["groups"][name].valid_t if math.isfinite(t)})
    if not stamps:
        raise ValueError("实验中没有与模型映射匹配的有效时间戳")
    thinned = len(stamps) > max_frames
    if thinned:
        stamps = list(np.linspace(stamps[0], stamps[-1], max_frames))
    frames = [renderer.sample(source,t) for t in stamps]
    counts = dict(measured_q=sum(s == "measured" for f in frames for s in f["q_status"]),
                  unknown_q=sum(s != "measured" for f in frames for s in f["q_status"]),
                  measured_attitude=sum(f["attitude"] == "measured" for f in frames),
                  unknown_attitude=sum(f["attitude"] != "measured" for f in frames))
    curve_groups={v["source_group"] for v in renderer.rigid.get("curves",[])} if renderer.rigid else set()
    groups = {name: dict(count=len(s), hz=s.hz, stale_after_us=staleness_limit(s.hz), t=[_round(v, 1) for v in s.t],
                         invalid_timestamps=int(np.isnan(s.t).sum()))
              for name, s in capture["groups"].items() if name in SIGNALS or name in renderer.groups or name in curve_groups}
    signals=_signals(capture,source)
    if renderer.rigid:
        signals=[]
        for row,mapping,axis in renderer.curves():
            group=row["group"]
            if group not in groups:
                continue
            values=[]
            for t in groups[group]["t"]:
                if axis:
                    values.append(attitude_value(source,t,mapping,axis)[0])
                else:
                    sample,_=source.mapped_values(t,mapping,[row["field"]])
                    values.append(_round(sample[0]) if sample else None)
            signals.append({**row,"values":values})
    doc = dict(model=MODEL, tool=__version__,
               robot=renderer.robot,
               capture=dict(name=capture["name"], path=capture["path"], synthetic=capture["synthetic"],
                            time_origin_us=capture["metadata"].get("time_origin_us"),
                            schema_fingerprint=capture["schema"]["fingerprint"],
                            elf_sha256=capture["metadata"].get("elf_sha256"),
                            source=capture["metadata"].get("source", "Synthetic" if capture["synthetic"] else "Measured"),
                            note=capture["metadata"].get("note"), enums=capture["enums"]),
               scene=renderer.scene,
               frames=dict(t=[_round(v,1) for v in stamps], thinned=thinned,
                           **{key:[frame[key] for frame in frames] for key in frames[0]}),
               groups=groups, signals=signals, counts=counts,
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
    if renderer.rigid:
        doc["semantics"]=dict(root="根位置固定于模型配置，yaw 未映射。",attitude="使用实际和可选目标姿态映射；仅显示有效且未过期的样本。",
                              stale="样本最多保持三个信号组周期。")
    return doc


def dumps(doc):
    return json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
