"""Tiny interpreter for the shared JSON data contracts in rosys/assets/contracts (A18).

The same contract file is interpreted by frontend/src/shared/contract.ts so the
Python CLI and the offline HTML reject the same malformed inputs.
"""
import json
from functools import lru_cache
from pathlib import Path

CONTRACTS = Path(__file__).resolve().parent / "assets" / "contracts"


@lru_cache(maxsize=None)
def load_contract(name):
    return json.loads((CONTRACTS / f"{name}.contract.json").read_text())


def _scalar(kind, value):
    return {"string": lambda v: isinstance(v, str),
            "int": lambda v: isinstance(v, int) and not isinstance(v, bool),
            "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
            "bool": lambda v: isinstance(v, bool),
            "object": lambda v: isinstance(v, dict),
            "array": lambda v: isinstance(v, list),
            "any": lambda v: True}[kind](value)


def validate(contract, value, limit=20):
    """Return a list of 'path: problem' strings, at most ``limit`` long."""
    problems = []
    objects = contract["objects"]

    def check(spec, v, path):
        if len(problems) >= limit:
            return
        nullable = spec.endswith("|null")
        base = spec[:-5] if nullable else spec
        if v is None:
            if not nullable:
                problems.append(f"{path}: 不能为 null")
            return
        if base.startswith("array<"):
            if not isinstance(v, list):
                problems.append(f"{path}: 应为数组")
                return
            inner = base[6:-1]
            for i, item in enumerate(v):
                check(inner, item, f"{path}[{i}]")
                if len(problems) >= limit:
                    return
            return
        if base in objects:
            if not isinstance(v, dict):
                problems.append(f"{path}: 应为对象")
                return
            for key, sub in objects[base].items():
                if key not in v:
                    problems.append(f"{path}.{key}: 缺少必需字段")
                else:
                    check(sub, v[key], f"{path}.{key}")
            return
        if not _scalar(base, v):
            problems.append(f"{path}: 类型应为 {base}")

    check(contract["root"], value, "$")
    return problems


def require(name, value):
    contract = load_contract(name)
    if not isinstance(value, dict) or value.get("model") != contract["model"]:
        got = value.get("model") if isinstance(value, dict) else type(value).__name__
        raise ValueError(f"不兼容的数据模型: 需要 {contract['model']}，得到 {got!r}")
    problems = validate(contract, value)
    if problems:
        raise ValueError("数据不符合 " + contract["model"] + " 契约: " + "; ".join(problems))
    return value
