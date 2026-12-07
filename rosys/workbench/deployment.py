"""Preview, apply, verify and roll back the supported CMake observation hook."""
import difflib
import hashlib
import json
import re
import subprocess
from pathlib import Path

from rosys.adapters.elf import read_elf
from .store import _sha

REPO = Path(__file__).resolve().parents[2]
SNAP = REPO / "snapshots/dog_test_20261203T071335Z"
TEMPLATE = REPO / "integration/template"
KIT = REPO / "integration/toolkit"
OWNER = "tools/rosys/deployment.json"
VERSION = "rosys.cmake-observation/1"
MARKER = re.compile(r"^# ROSYS_OBSERVATION_TARGET ([A-Za-z_][\w.-]*)$", re.M)


def safe(root, relative):
    target = root / relative
    if not target.is_relative_to(root) or target.resolve() != target:
        raise PermissionError(f"路径越界或为符号链接: {relative}")
    return target


def scan(root):
    def files(base, patterns):
        return sorted({p.relative_to(root).as_posix() for pattern in patterns for p in base.glob(pattern)
                       if p.is_file() and p.resolve() == p})
    build = safe(root, "build")
    tool = safe(root, "tools/telemetry")
    cmake=files(root, ["CMakeLists.txt", "CMakePresets.json"])
    targets=[]
    if "CMakeLists.txt" in cmake:
        source=(root/"CMakeLists.txt").read_text(errors="replace")[:512_000]
        targets=sorted(set(MARKER.findall(source)+re.findall(r"add_executable\s*\(\s*([A-Za-z_][\w.-]*)",source)))
    chips=[]
    for name in files(root,["*.ioc"])[:20]:
        source=(root/name).read_text(errors="replace")[:256_000]
        chips.extend(re.findall(r"^Mcu\.(?:Name|CPN)=(.+)$",source,re.M))
    owned=_record(root) if safe(root,OWNER).is_file() else None
    return dict(cmake=cmake, targets=targets, chips=sorted(set(chips)), modules=installed_modules(owned),
                ld=files(root, ["*.ld"]),
                ioc=files(root, ["*.ioc"]),
                elf=files(build, ["*.elf", "*/*.elf"]), map=files(build, ["*.map", "*/*.map"]),
                compile_commands=files(build, ["compile_commands.json", "*/compile_commands.json"]),
                telemetry="tools/telemetry" if tool.is_dir() else None,
                observations=[rel for rel in ("captures", "memory_reports", "rosys_data", "experiments")
                              if safe(root, rel).is_dir()])


def payload():
    base = SNAP / "tools/telemetry"
    app = SNAP / "USER_FILE/App"
    tool = {"observe.cmake": KIT / "observe.cmake", "generate_execution.py": KIT / "generate_execution.py",
            "execution_config.json": KIT / "execution_config.json"}
    tool.update({f"telemetry/{n}": base / n for n in ("generate.py", "protocol.py", "session.py", "analyze.py")})
    tool.update({f"telemetry/{n}": app / n for n in ("telemetry_wire.h", "telemetry_system.h")})
    tool["telemetry/telemetry.h"] = KIT / "telemetry.h"
    body = {"tools/rosys/" + name: path.read_bytes() for name, path in tool.items()}
    config = json.loads((base / "telemetry_config.json").read_text())
    system = next(g for g in config["groups"] if g["name"] == "system")
    config.update(control_hz=500, tasks=[dict(name="tick", div=1, when=None)], axes={}, groups=[system])
    config["enums"] = {k:v for k,v in config["enums"].items() if any(f.get("enum") == k for f in system["fields"])}
    body["tools/rosys/telemetry/telemetry_config.json"] = (json.dumps(config, indent=2) + "\n").encode()
    return body


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _record(root):
    path = safe(root, OWNER)
    if not path.exists():
        return None
    doc = json.loads(path.read_text())
    if doc.get("model") != VERSION or set(doc.get("files", {})) - {"CMakeLists.txt", *payload()}:
        raise ValueError("部署归属记录无效")
    return doc


def installed_modules(record):
    files=record["files"] if record else {}
    return [mode for mode,path in (("o01","telemetry/telemetry_config.json"),("o04","execution_config.json"))
            if "tools/rosys/"+path in files]


def requested_modules(value):
    if not isinstance(value,(list,tuple)) or not value or not all(x in ("o01","o04") for x in value):
        raise ValueError("请选择 O01 或 O04")
    return sorted(set(value))


def plan(root,modules=("o01","o04")):
    modules=requested_modules(modules)
    cmake = safe(root, "CMakeLists.txt")
    original = cmake.read_text() if cmake.is_file() else ""
    matches = MARKER.findall(original)
    existing = _record(root)
    conflicts = []
    if len(matches) != 1 or not safe(root, "app_config.h").is_file() or not safe(root, "app_ctrl.c").is_file():
        conflicts.append("需要显式 ROSYS_OBSERVATION_TARGET 标记和 app_ctrl.c / app_config.h 接入点")
    installed=installed_modules(existing)
    modules=sorted(set(modules+installed))
    if "o01" in modules and safe(root, "tools/telemetry").exists():
        conflicts.append("已有 tools/telemetry，保留其配置与生成入口。该工程可通过 Profile 只读接入。")
    files = {name:data for name,data in payload().items() if name.endswith("/observe.cmake") or
             ("o01" in modules and "/telemetry/" in name) or
             ("o04" in modules and name.endswith(("/generate_execution.py","/execution_config.json")))}
    if len(matches) == 1:
        include = f'set(ROSYS_TARGET {matches[0]})\ninclude("${{CMAKE_CURRENT_SOURCE_DIR}}/tools/rosys/observe.cmake")\n'
        updated = original if existing else original.rstrip("\n") + "\n" + include
        files["CMakeLists.txt"] = updated.encode()
    else:
        updated = original
    edits = []
    for name, content in sorted(files.items()):
        path = safe(root, name)
        before = _sha(path) if path.is_file() else None
        owned = existing and name in existing["files"] and existing["files"][name] == before
        if owned:
            content=path.read_bytes()
        after = _digest(content)
        if path.exists() and (not path.is_file() or name != "CMakeLists.txt" and not owned):
            conflicts.append(f"目标已有非本部署内容: {name}")
        if existing and name in existing["files"] and not owned:
            conflicts.append(f"已部署路径被修改: {name}")
        previous=path.read_text(errors="replace") if path.is_file() else ""
        delta="".join(difflib.unified_diff(previous.splitlines(keepends=True), content.decode().splitlines(keepends=True),
                                          name+" (现有)",name+" (计划)"))
        edits.append(dict(path=name, before=before, after=after, change=before != after, diff=delta,
                          rollback="restore" if name=="CMakeLists.txt" else "remove"))
    diff = "".join(difflib.unified_diff(original.splitlines(keepends=True), updated.splitlines(keepends=True),
                                        "CMakeLists.txt", "CMakeLists.txt (ROSys)"))
    key = _digest(json.dumps([str(root), VERSION, edits, conflicts], sort_keys=True).encode())
    return dict(model=VERSION, id=key, root=str(root), files=edits, conflicts=conflicts, diff=diff,
                note="CMake 生成到构建目录。O01 使用 V1 生成器，O04 为编译链接探针。", installed=bool(existing), modules=modules, installed_modules=installed), files


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".rosys-tmp")
    with tmp.open("xb") as file:
        file.write(data)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def apply(root, plan_id, modules=("o01","o04")):
    preview, files = plan(root,modules)
    if preview["id"] != plan_id or preview["conflicts"]:
        raise ValueError("部署计划过期或存在冲突: " + "；".join(preview["conflicts"]))
    record_previous=_record(root)
    if preview["installed"] and not any(edit["change"] for edit in preview["files"]):
        return dict(changed=False, installed=True,modules=preview["installed_modules"])
    cmake = safe(root, "CMakeLists.txt")
    original = cmake.read_bytes()
    written = []
    try:
        for name, data in files.items():
            if record_previous and name in record_previous["files"]:
                continue
            if name == "CMakeLists.txt":
                _write(cmake, data)
            else:
                path = safe(root, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as file:
                    file.write(data)
            written.append(name)
        original_cmake=record_previous["original_cmake"].encode() if record_previous else original
        record = dict(model=VERSION, files={
            name: record_previous["files"][name] if record_previous and name in record_previous["files"] else _digest(data)
            for name,data in files.items()}, original_cmake=original_cmake.decode(), original_sha256=_digest(original_cmake))
        _write(safe(root, OWNER), json.dumps(record, indent=2).encode())
    except Exception:
        for name in reversed(written):
            if name == "CMakeLists.txt":
                _write(cmake, original)
            else:
                safe(root, name).unlink()
        raise
    return dict(changed=True, installed=True,modules=preview["modules"])


def rollback(root):
    record = _record(root)
    if not record:
        return dict(changed=False)
    for name, fingerprint in record["files"].items():
        path = safe(root, name)
        if not path.is_file() or _sha(path) != fingerprint:
            raise ValueError(f"已部署文件被修改，保留用户修改: {name}")
    original = record["original_cmake"].encode()
    if _digest(original) != record["original_sha256"]:
        raise ValueError("原始 CMake 校验失败")
    _write(safe(root, "CMakeLists.txt"), original)
    for name in record["files"].keys() - {"CMakeLists.txt"}:
        safe(root, name).unlink()
    safe(root, OWNER).unlink()
    for rel in ("tools/rosys/telemetry", "tools/rosys", "tools"):
        path = safe(root, rel)
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    return dict(changed=True)


def build(root, relative="build/observed", enabled=True, stress=False, *, o01=None, o04=None):
    out = safe(root, relative)
    o01=enabled if o01 is None else o01
    o04=enabled if o04 is None else o04
    switches=lambda value:"ON" if value else "OFF"
    commands = [
        ["cmake", "-S", str(root), "-B", str(out), "-DCMAKE_SYSTEM_NAME=Generic",
         "-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY", "-DCMAKE_C_COMPILER=arm-none-eabi-gcc",
         "-DCMAKE_CXX_COMPILER=arm-none-eabi-g++", f"-DROSYS_O01={switches(o01)}", f"-DROSYS_O04={switches(o04)}",
         "-DROSYS_STRESS_BUILD=" + ("ON" if stress else "OFF")],
        ["cmake", "--build", str(out)],
    ]
    logs = []
    for cmd in commands:
        result = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=90)
        logs.append(dict(command=cmd, exit_code=result.returncode, output=(result.stdout+result.stderr)[-14000:]))
        if result.returncode:
            return dict(ok=False, logs=logs)
    elf = out / "controller.elf"
    symbols = subprocess.check_output(["arm-none-eabi-nm", str(elf)], text=True)
    size = subprocess.check_output(["arm-none-eabi-size", str(elf)], text=True)
    binary = read_elf(elf.read_bytes())
    required = {"telemetry_encode":o01, "rosys_execution_probe":o04}
    symbol_names={line.split()[-1] for line in symbols.splitlines() if line.split()}
    ok = binary["machine"] == "EM_ARM" and all((name in symbol_names)==expected for name,expected in required.items())
    text,data,bss=map(int,size.splitlines()[1].split()[:3])
    return dict(ok=ok, logs=logs, elf=str(elf), map=str(out / "controller.map"), machine=binary["machine"],
                sha256=_sha(elf), size=size, resources=dict(text=text,data=data,bss=bss), o01=o01,o04=o04,
                symbols={name:name in symbol_names for name in required})


def combinations(root):
    modules=installed_modules(_record(root))
    if not modules:
        raise ValueError("先确认部署")
    builds={}
    for o01,o04 in ((False,False),(True,False),(False,True),(True,True)):
        if o01 and "o01" not in modules or o04 and "o04" not in modules:
            continue
        name=f"O01={int(o01)} / O04={int(o04)}"
        builds[name]=build(root,f"build/rosys-{int(o01)}{int(o04)}",o01=o01,o04=o04)
    baseline=next(iter(builds.values())).get("resources")
    for result in builds.values():
        if baseline and "resources" in result:
            result["delta"]={key:value-baseline[key] for key,value in result["resources"].items()}
    return dict(ok=all(result["ok"] for result in builds.values()),builds=builds)
