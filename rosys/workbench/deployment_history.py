"""Verify installed ownership independently of the active package release."""
import base64
import binascii
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import tempfile

from .cmake import TARGET, inside

OWNER = "tools/rosys/deployment.json"
TOOL = "tools/rosys/"
MODEL = "rosys.cmake-observation/3"
LEGACY_MODELS = {"rosys.cmake-observation/1": "v21", "rosys.cmake-observation/2": "v22"}
KIT = Path(__file__).resolve().parents[2] / "integration/toolkit"
AUTHORITY = KIT.parents[1] / "workbench_data/v23/.deployment-authority"
SHA = re.compile(r"[0-9a-f]{64}")
RELATIVE = re.compile(r"[-A-Za-z0-9_./+ ]+")


def relative(name):
    return (isinstance(name, str) and RELATIVE.fullmatch(name) is not None
            and not name.startswith("/") and all(part not in {"", ".", ".."} for part in name.split("/")))


def tool_file(name):
    return relative(name) and name.startswith(TOOL) and name != OWNER


def cmake_entry(name):
    return relative(name) and not name.startswith(TOOL) and (
        Path(name).name == "CMakeLists.txt" or Path(name).suffix == ".cmake")


def integration_bytes(root, point, target, original, legacy=False):
    location = os.path.relpath(root / TOOL / "observe.cmake", (root / point).parent).replace(os.sep, "/")
    if not TARGET.fullmatch(target) or not RELATIVE.fullmatch(location):
        raise ValueError("部署 CMake 目标或集成路径无效")
    if legacy:
        return original.rstrip(b"\n") + (f'\nset(ROSYS_TARGET {target})\n'
                                         'include("${CMAKE_CURRENT_SOURCE_DIR}/tools/rosys/observe.cmake")\n').encode()
    newline = b"\r\n" if b"\r\n" in original else b"\n"
    block = [b"# ROSys package integration", f'set(ROSYS_TARGET "{target}")'.encode(),
             f'include("${{CMAKE_CURRENT_LIST_DIR}}/{location}")'.encode()]
    return original.rstrip(b"\r\n") + newline + newline.join(block) + newline


def _key(create):
    path = AUTHORITY
    if path.resolve()!=path:
        raise ValueError("部署校验密钥路径不得包含符号链接")
    if create and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".ownership-") as temp:
            temp.write(secrets.token_bytes(32))
            temp.flush()
            try:
                os.link(temp.name, path)
            except FileExistsError:
                pass
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("缺少可信部署校验密钥或权限不正确，需恢复原工作台的部署校验密钥")
    key = path.read_bytes()
    if len(key) != 32:
        raise ValueError("部署校验密钥无效")
    return key


def _seal(root, record, key):
    st = root.stat()
    body = json.dumps([str(root), st.st_dev, st.st_ino, {k:v for k,v in record.items() if k != "receipt"}],
                      sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(key, body, hashlib.sha256).hexdigest()


def seal(root, record):
    return {**record, "receipt": _seal(root, record, _key(create=True))}


def _historical(root, record):
    revision = LEGACY_MODELS[record["model"]]
    reference = json.loads((KIT / "legacy_ownership.json").read_bytes())[revision]
    if revision == "v21":
        original = record["original_cmake"].encode()
        if hashlib.sha256(original).hexdigest() != record["original_sha256"]:
            raise ValueError("部署原始 CMake 校验失败")
        names = re.findall(rb"^# ROSYS_OBSERVATION_TARGET ([A-Za-z0-9_.+-]+)$", original, re.M)
        if len(names) != 1:
            raise ValueError("无法验证旧部署的 CMake 目标")
        record.update(integration="CMakeLists.txt", directory_log=[],
                      originals={"CMakeLists.txt": base64.b64encode(original).decode()}, target=names[0].decode())
    point = record["integration"]
    if not cmake_entry(point) or set(record["originals"]) != {point}:
        raise ValueError("无法验证旧部署的 CMake 集成记录")
    original = base64.b64decode(record["originals"][point], validate=True)
    expected = {
        TOOL + "observe.cmake": reference["observe"],
        point: hashlib.sha256(integration_bytes(root, point, record["target"], original, revision=="v21")).hexdigest(),
    }
    files = record["files"]
    versions, configs = {}, {}
    owners = {name: ["shared"] for name in expected}
    for mode, package in reference["packages"].items():
        config = TOOL + package["config"]
        if config not in files:
            continue
        versions[mode] = package["version"]
        configs[mode] = config
        for name, digest in package["files"].items():
            expected[TOOL + name] = digest
            owners[TOOL + name] = [mode]
    if not versions or files != expected:
        raise ValueError("旧部署的文件集合或历史哈希无法验证。请恢复可信 V2.1/V2.2 部署记录，或在原发行中完成回滚")
    parents={p.as_posix() for file in expected if tool_file(file) for p in Path(file).parents}
    if any(name not in parents for name in record["directory_log"]):
        raise ValueError("历史部署创建目录无对应发行文件")
    record.update(packages=versions, configs=configs, owners=owners)
    return record


def read(root, authenticate=True):
    path = inside(root, OWNER)
    if not path.is_file():
        if path.exists():
            raise ValueError("部署归属记录路径已被占用")
        return None
    try:
        record = json.loads(path.read_bytes())
        if record["model"] in LEGACY_MODELS:
            record = _historical(root, record)
        elif record["model"] != MODEL:
            raise ValueError("部署归属记录版本无效")
        elif authenticate and not hmac.compare_digest(record["receipt"], _seal(root, record, _key(create=False))):
            raise ValueError("部署归属记录未通过校验，保留工程文件")
        point, files, originals = record["integration"], record["files"], record["originals"]
        if not cmake_entry(point) or set(originals) != {point} or point not in files:
            raise ValueError("部署集成记录无效")
        if any((name != point and not tool_file(name)) or SHA.fullmatch(digest) is None
               for name, digest in files.items()):
            raise ValueError("部署归属记录包含非法文件路径或哈希")
        if any(d != "tools" and d != TOOL.rstrip("/") and not tool_file(d) for d in record["directory_log"]):
            raise ValueError("部署归属目录超出工具范围")
        for name in [*files, *record["directory_log"]]:
            inside(root, name)
        return record
    except (binascii.Error, KeyError, TypeError, AttributeError) as error:
        raise ValueError("部署归属记录格式无效") from error
