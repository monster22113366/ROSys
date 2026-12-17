"""Load and validate a versioned robot description (rosys.robot/1)."""
import json
from pathlib import Path
from .state import LEGS

DEFAULT_ROBOT = Path(__file__).resolve().parents[1] / "assets" / "robots" / "dog_test_8dof.json"
MODEL = "rosys.robot/1"


def load_robot(path=None):
    path = Path(path) if path else DEFAULT_ROBOT
    try:
        robot = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"机器人描述不是合法 JSON: {exc}") from exc
    if robot.get("model") != MODEL:
        raise ValueError(f"机器人描述版本应为 {MODEL}")
    kin = robot.get("kinematics", {})
    if kin.get("type") != "symmetric_coaxial_five_bar":
        raise ValueError("当前只支持 symmetric_coaxial_five_bar 腿型；其它构型须先提供经验证的映射")
    for key in ("l1", "l2", "l_min", "l_max", "q_fold", "gear"):
        if key not in kin:
            raise ValueError(f"机器人描述缺少 kinematics.{key}")
    l1, l2 = kin["l1"]["value"], kin["l2"]["value"]
    if not (0 < l1 < l2):
        raise ValueError("五连杆需要 0 < l1 < l2，才能保证正根分支对所有角度有定义")
    legs = robot.get("legs", [])
    names = [leg.get("name") for leg in legs]
    if len(legs) != len(LEGS) or any(not isinstance(name, str) for name in names) or set(names) != set(LEGS):
        raise ValueError("五连杆遥测映射要求保留腿部 ID "+"/".join(LEGS)+"，可调整排列和几何参数")
    for leg in legs:
        if len(leg.get("hip", [])) != 3 or len(leg.get("sign", [])) != 2:
            raise ValueError(f"腿 {leg.get('name')} 的 hip/sign 无效")
    if robot.get("joint_order") != ["hip", "knee"]:
        raise ValueError("joint_order 必须是 [hip, knee]")
    robot["_path"] = str(path)
    return robot


def geometry(robot):
    k = robot["kinematics"]
    return dict(l1=k["l1"]["value"], l2=k["l2"]["value"], l_min=k["l_min"]["value"], l_max=k["l_max"]["value"])
