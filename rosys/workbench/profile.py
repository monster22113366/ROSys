"""Versioned project profile (rosys.profile.project/1) with migration from O02 configs.

Firmware, output and tool paths are project-relative; profile assets resolve beside the profile.
Nothing here is specific to dog_test. Hardware actions are disabled unless
``hardware.enabled`` is true AND the server was started with --allow-hardware;
the default backend is mock.
"""
import copy
import hashlib
import json
import math
import re
from pathlib import Path

from .cmake import TARGET

MODEL = "rosys.project/1"

DEFAULTS = {
    "model": MODEL,
    "name": None,
    "root": ".",
    "chip": None,
    "build": {"command": ["cmake", "--build", "build"], "cwd": ".", "timeout_s": 600,
              "directory": None, "target": None, "configuration": None, "preset": None,
              "toolchain": None, "integration": None},
    "firmware": {"elf": None, "map": None, "ld": None, "compile_commands": None},
    "telemetry": {"tools": None, "schema": None, "transport": "rtt-tcp", "host": "127.0.0.1", "port": 9090,
                  "openocd": {"config": None, "binary": "openocd", "scripts": None, "binary_sha256": None,
                              "swd_khz": 20000, "poll_ms": 10,
                              "heartbeat_timeout_s": 5}},
    "outputs": {"captures": "rosys_data/captures", "memory_reports": "memory_reports",
                "analysis": "rosys_data/analysis"},
    "motion": {"robot": None, "alternate": None},
    "demo": None,
    "profiler": {"zones": None},
    "hardware": {"enabled": False, "backend": "mock", "probe_serial": None, "dap_info_serial": None, "control_swd_khz": 3600},
    "memory": {"confirmed_partition": None, "reserved_sections": ["._user_heap_stack"]},
}
PATH_KEYS = [("root",), ("chip",), ("firmware", "elf"), ("firmware", "map"), ("firmware", "ld"),
             ("firmware", "compile_commands"), ("telemetry", "tools"), ("telemetry", "schema"),
             ("telemetry", "openocd", "config"), ("telemetry", "openocd", "scripts"), ("motion", "robot"), ("motion", "alternate"), ("profiler", "zones"),
             ("outputs", "captures"), ("outputs", "memory_reports"), ("outputs", "analysis"), ("build", "cwd")]
ROOT_RELATIVE = {("firmware", k) for k in ("elf", "map", "ld", "compile_commands")} | {
    ("telemetry", "tools"), ("telemetry", "schema"), ("telemetry", "openocd", "config"), ("telemetry", "openocd", "scripts"), ("profiler", "zones")} | {
    ("outputs", k) for k in ("captures", "memory_reports", "analysis")} | {("build", "cwd")}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def migrate(raw):
    """Return (profile_dict, notes). Accepts rosys.project/1 or a legacy O02 config (no model)."""
    if raw.get("model") == MODEL:
        return raw, []
    if "model" in raw:
        raise ValueError(f"未知的工程配置版本 {raw['model']!r}")
    notes = ["从 O02 工程配置（无版本）迁移为 rosys.project/1"]
    fw = {k: raw.get(k) for k in ("elf", "map", "ld", "compile_commands")}
    return dict(model=MODEL, name=raw.get("name"), root=raw.get("root", "."), chip=raw.get("chip"), firmware=fw,
                memory=dict(confirmed_partition=raw.get("confirmed_partition"),
                            reserved_sections=raw.get("reserved_sections", ["._user_heap_stack"]))), notes


def _get(d, key):
    for k in key:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def _set(d, key, value):
    for k in key[:-1]:
        d = d.setdefault(k, {})
    d[key[-1]] = value


class Profile:
    def __init__(self, path, data, notes):
        self.path = Path(path).resolve()
        self.data = data
        self.notes = notes
        self.sha256 = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    @property
    def base(self):
        return self.path.parent

    @property
    def root(self):
        return (self.base / self.data["root"]).resolve()

    def resolve(self, *key):
        value = _get(self.data, key)
        if value is None:
            return None
        anchor = self.root if key in ROOT_RELATIVE else self.base
        return (anchor / value).resolve()

    def output(self, kind):
        return self.resolve("outputs", kind)

    def o02_config(self):
        """Equivalent O02 config dict with absolute paths."""
        out = dict(root=str(self.root), chip=str(self.resolve("chip")) if self.data.get("chip") else None,
                   confirmed_partition=self.data["memory"]["confirmed_partition"],
                   reserved_sections=self.data["memory"]["reserved_sections"])
        for k in ("elf", "map", "ld", "compile_commands"):
            p = self.resolve("firmware", k)
            if p:
                out[k] = str(p)
        return {k: v for k, v in out.items() if v is not None}

    def check(self):
        """Existence report for every configured path (never raises for missing optional files)."""
        rows = []
        for key in PATH_KEYS:
            p = self.resolve(*key)
            if p is not None:
                directory = key in {("root",), ("build", "cwd"), ("telemetry", "tools"), ("telemetry", "openocd", "scripts")} or key[0] == "outputs"
                valid = p.is_dir() if directory else p.is_file()
                rows.append(dict(key=".".join(key), path=str(p), exists=valid,
                                 status="ready" if valid else "wrong-type" if p.exists() else "missing",
                                 expected="directory" if directory else "file"))
        return rows

    def public(self):
        return dict(path=str(self.path), sha256=self.sha256, notes=self.notes, data=self.data, root=str(self.root),
                    checks=self.check(), hardware_enabled=bool(self.data["hardware"]["enabled"]))


def validate(data):
    for group, default in DEFAULTS.items():
        if isinstance(default, dict) and not isinstance(data.get(group), dict):
            raise ValueError(f"{group} 必须是对象")
    if not isinstance(data["telemetry"].get("openocd"), dict):
        raise ValueError("telemetry.openocd 必须是对象")
    problems = []
    if not isinstance(data.get("root"), str) or not data["root"].strip():
        problems.append("root 必须是非空字符串路径")
    if not isinstance(data.get("name"), (str, type(None))):
        problems.append("name 必须是字符串")
    for key in PATH_KEYS:
        v = _get(data, key)
        if v is not None and not isinstance(v, str):
            problems.append(f"{'.'.join(key)} 必须是字符串路径")
    cmd = data["build"]["command"]
    for field in ("directory","configuration","preset","toolchain","integration","target"):
        value=data["build"].get(field)
        if value is not None and (not isinstance(value,str) or not value.strip() or any(ord(c)<32 for c in value)):
            problems.append(f"build.{field} 必须为非空字符串或 null")
    target=data["build"].get("target")
    if isinstance(target,str) and not TARGET.fullmatch(target):
        problems.append("build.target 必须是有效的 CMake 目标名称")
    if not (isinstance(cmd, list) and cmd and all(isinstance(x, str) for x in cmd)):
        problems.append("build.command 必须是非空字符串数组（不经过 shell）")
    timeout = data["build"].get("timeout_s")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        problems.append("build.timeout_s 必须为有限正数")
    if data["telemetry"]["transport"] not in ("rtt-tcp", "file", "mock"):
        problems.append("telemetry.transport 只能是 rtt-tcp/file/mock")
    port = data["telemetry"]["port"]
    if not isinstance(port, int) or not 0 < port < 65536:
        problems.append("telemetry.port 无效")
    if data["hardware"]["backend"] not in ("mock", "openocd"):
        problems.append("hardware.backend 只能是 mock/openocd")
    if not isinstance(data["hardware"]["enabled"], bool):
        problems.append("hardware.enabled 必须是布尔值")
    for key in ("probe_serial", "dap_info_serial"):
        serial = data["hardware"][key]
        if serial is not None and (not isinstance(serial, str) or not serial.strip() or len(serial) > 128
                                   or any(ord(c) < 32 for c in serial)):
            problems.append(f"hardware.{key} 必须是非空字符串或 null")
    control_swd = data["hardware"]["control_swd_khz"]
    if type(control_swd) is not int or not 1 <= control_swd <= 30000:
        problems.append("hardware.control_swd_khz 需为 1–30000 的整数")
    ocd = data["telemetry"]["openocd"]
    if not isinstance(ocd.get("binary"), str) or not ocd["binary"].strip():
        problems.append("telemetry.openocd.binary 必须为可执行文件名或路径")
    sha = ocd.get("binary_sha256")
    if sha is not None and (not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", sha)):
        problems.append("telemetry.openocd.binary_sha256 必须为 64 位十六进制字符串或 null")
    for field, max_value in (("swd_khz", 30000), ("poll_ms", 1000)):
        if type(ocd.get(field)) is not int or not 1 <= ocd[field] <= max_value:
            problems.append(f"telemetry.openocd.{field} 必须为 1–{max_value} 的整数")
    seconds = ocd.get("heartbeat_timeout_s")
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0.5 <= seconds <= 60:
        problems.append("telemetry.openocd.heartbeat_timeout_s 必须为 0.5–60 秒")
    if data["hardware"]["backend"] == "openocd" and not isinstance(data["telemetry"]["host"], str):
        problems.append("telemetry.host 必须为字符串")
    if problems:
        raise ValueError("工程配置无效: " + "; ".join(problems))


def load_profile(path):
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise
    except json.JSONDecodeError as exc:
        raise ValueError(f"工程配置不是合法 JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError("工程配置必须是 JSON 对象")
    raw, notes = migrate(raw)
    unknown = set(raw) - set(DEFAULTS) - {"$schema", "comment"}
    if unknown:
        notes.append(f"忽略未知字段 {sorted(unknown)}")
    data = _merge(DEFAULTS, {k: v for k, v in raw.items() if k in DEFAULTS})
    validate(data)
    if data["name"] is None:
        data["name"] = Path((path.parent / data["root"]).resolve()).name
    return Profile(path, data, notes)


def save_profile(profile, path=None):
    target = Path(path or profile.path)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(profile.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(target)
