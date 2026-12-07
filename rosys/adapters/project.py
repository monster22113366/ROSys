"""Resolve O02 inputs and CMake compilation database provenance (A01).

Path rules
- Explicit CLI/API paths (elf, map, chip, root) are relative to the current working directory.
- In a config file, ``root`` and ``chip`` are relative to the config file; ``elf``, ``map``,
  ``ld``, ``compile_commands`` and ``link_dir`` are relative to ``root``.
- Explicit arguments override the config. Without a config and without ``root``, the root is
  inferred from the ELF location and recorded as inferred.

Each input is read once into memory; every later step parses those bytes. File
metadata is checked again before returning so a concurrent rebuild is detected.
"""
import hashlib
import json
import os
import shlex
import subprocess
from pathlib import Path

DEFAULT_CHIP = Path(__file__).resolve().parents[1] / "assets" / "stm32h723vg.json"
CONFIG_TYPES = {"root": str, "elf": str, "map": str, "ld": str, "compile_commands": str, "chip": str,
                "link_dir": str, "name": str, "confirmed_partition": (dict, type(None)),
                "reserved_sections": list, "$schema": str, "comment": str}
MTIME_SKEW_WARNING_S = 120


def fingerprint(path, data, stat=None):
    out = dict(path=str(path), sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
    if stat is not None:
        out["mtime_ns"] = stat.st_mtime_ns
    return out


def validate_config(config):
    if not isinstance(config, dict):
        raise ValueError("工程配置必须是 JSON 对象")
    problems, warnings = [], []
    for key, value in config.items():
        if key not in CONFIG_TYPES:
            warnings.append(f"工程配置含未知字段 {key!r}（已忽略）")
        elif not isinstance(value, CONFIG_TYPES[key]):
            problems.append(f"{key} 类型错误")
    reserved = config.get("reserved_sections", [])
    if isinstance(reserved, list) and not all(isinstance(x, str) for x in reserved):
        problems.append("reserved_sections 必须是字符串数组")
    partition = config.get("confirmed_partition")
    if isinstance(partition, dict) and not all(isinstance(v, int) and not isinstance(v, bool) and v > 0
                                               for v in partition.values()):
        problems.append("confirmed_partition 的值必须是正整数（B）")
    if problems:
        raise ValueError("工程配置无效: " + "; ".join(problems))
    return warnings


def _read(path, label):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"{label} 文件不存在: {path}")
    if not path.is_file():
        raise ValueError(f"{label} 不是普通文件: {path}")
    before = path.stat()
    data = path.read_bytes()
    return data, before


def load_inputs(project=None, *, elf=None, map_path=None, chip=None, root=None):
    config_path = Path(project).resolve() if project else None
    if config_path:
        config_bytes, config_stat = _read(config_path, "工程配置")
        try:
            config = json.loads(config_bytes)
        except json.JSONDecodeError as exc:
            raise ValueError(f"工程配置不是合法 JSON: {exc}") from exc
    else:
        config_bytes, config_stat, config = b"{}", None, {}
    warnings = validate_config(config)
    base = config_path.parent if config_path else Path.cwd()
    if root:
        root, root_source = Path(root).resolve(), "argument"
    elif "root" in config:
        root, root_source = (base / config["root"]).resolve(), "config"
    elif config_path:
        root, root_source = base, "config-directory"
    elif elf:
        parent = Path(elf).resolve().parent
        root, root_source = (parent.parent if parent.name == "build" else parent), "inferred"
        warnings.append(f"未指定工程根目录，按 ELF 位置推断为 {root}")
    else:
        raise ValueError("请指定 --project，或同时指定 --elf 与 --map")
    if not root.is_dir():
        raise FileNotFoundError(f"工程根目录不存在: {root}")
    paths = {}
    for key, override in (("elf", elf), ("map", map_path), ("ld", None), ("compile_commands", None)):
        if override:
            paths[key] = Path(override).resolve()
        elif config.get(key):
            paths[key] = (root / config[key]).resolve()
        elif key in ("elf", "map"):
            raise ValueError(f"缺少 {key} 文件路径")
    if chip:
        paths["chip"] = Path(chip).resolve()
    elif "chip" in config:
        paths["chip"] = (base / config["chip"]).resolve()
    else:
        paths["chip"] = DEFAULT_CHIP
    link_dir = (root / config["link_dir"]).resolve() if config.get("link_dir") else paths["map"].parent
    data, inputs, stats = {}, {}, {}
    labels = dict(elf="ELF", map="MAP", ld="链接脚本", compile_commands="编译数据库", chip="芯片描述")
    for key, path in paths.items():
        if key == "compile_commands" and not path.exists():
            warnings.append(f"可选编译数据库缺失: {path}")
            continue
        if key == "compile_commands" and not path.is_file():
            warnings.append(f"可选编译数据库不是普通文件: {path}")
            continue
        data[key], stats[key] = _read(path, labels[key])
        inputs[key] = fingerprint(path, data[key], stats[key])
    if config_path:
        inputs["project"] = fingerprint(config_path, config_bytes, config_stat)
    skew = abs(stats["elf"].st_mtime_ns - stats["map"].st_mtime_ns) / 1e9
    if skew > MTIME_SKEW_WARNING_S:
        warnings.append(f"ELF 与 MAP 修改时间相差 {skew:.0f} s，可能来自不同构建")
    ensure_unchanged(paths, stats)
    return dict(root=root, root_source=root_source, paths=paths, config=config, data=data, inputs=inputs,
                warnings=warnings, stats=stats, link_dir=link_dir)


def ensure_unchanged(paths, stats):
    """Raise if any input changed after it was read (e.g. a concurrent build)."""
    for key, before in stats.items():
        try:
            after = Path(paths[key]).stat()
        except OSError as exc:
            raise ValueError(f"输入 {paths[key]} 在读取后消失: {exc}") from exc
        if (after.st_mtime_ns, after.st_size, after.st_ino) != (before.st_mtime_ns, before.st_size, before.st_ino):
            raise ValueError(f"输入 {paths[key]} 在分析期间被修改（可能正在构建），请在构建完成后重试")


def source_index(data, root):
    """Map resolved object paths to unique source files. Ambiguous objects are left out."""
    index = {}
    entries = json.loads(data)
    if not isinstance(entries, list):
        raise ValueError("compile_commands.json 顶层必须是数组")
    for item in entries:
        if not isinstance(item, dict) or any(not isinstance(item.get(k), str) for k in ("directory", "file")):
            raise ValueError("编译数据库条目缺少有效 directory/file")
        if "arguments" in item and (not isinstance(item["arguments"], list)
                                    or not all(isinstance(arg, str) for arg in item["arguments"])):
            raise ValueError("编译数据库 arguments 必须是字符串数组")
        if any(k in item and not isinstance(item[k], str) for k in ("command", "output")):
            raise ValueError("编译数据库 command/output 必须是字符串")
        output = item.get("output")
        if not output:
            args = item.get("arguments") or shlex.split(item.get("command", ""))
            if "-o" in args and args.index("-o") + 1 < len(args):
                output = args[args.index("-o") + 1]
        if output:
            directory = Path(item["directory"])
            key = (directory / output).resolve()
            index.setdefault(key, set()).add(os.path.relpath((directory / item["file"]).resolve(), root))
    return {str(k): next(iter(v)) for k, v in index.items() if len(v) == 1}


def git_identity(root):
    def read(*args):
        try:
            p = subprocess.run(["git", "--no-optional-locks", "-C", str(root), *args],
                               capture_output=True, text=True, timeout=5)
            return p.stdout.strip() if p.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None
    head = read("rev-parse", "HEAD")
    if not head:
        return None
    return dict(head=head, branch=read("symbolic-ref", "--short", "-q", "HEAD"),
                tracked_changes=read("status", "--porcelain", "-uno"))
