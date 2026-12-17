"""Read-only plans, project-local package installation and CMake build verification."""
import base64
import difflib
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path

from rosys.adapters.elf import read_elf
from . import cmake, deployment_history as history
from .store import _sha

REPO = Path(__file__).resolve().parents[2]
SNAP = REPO / "snapshots/dog_test_20261203T071335Z"
TEMPLATE = REPO / "integration/template"
KIT = REPO / "integration/toolkit"
PACKAGES = REPO / "packages"
OWNER = history.OWNER
VERSION = history.MODEL
safe = cmake.inside

def scan(root,settings=None):
    def files(base, patterns):
        return sorted({p.relative_to(root).as_posix() for pattern in patterns for p in base.glob(pattern)
                       if p.is_file() and p.resolve() == p and p.is_relative_to(root)})
    model=cmake.inspections(root,settings)
    directories={root,*(Path(row["path"]) for row in model["dirs"] if Path(row["path"]).is_relative_to(root))}
    build=root/"build"
    if build.resolve()==build:
        directories.add(build)
    def outputs(pattern):
        return sorted({v for path in directories for v in files(path,[pattern,"*/"+pattern,"*/*/"+pattern])})
    ioc=files(root,["*.ioc"])
    chips=[]
    for name in ioc[:20]:
        source=(root/name).read_text(errors="replace")[:256000]
        chips.extend(dict(value=m[2].strip(),source=name,field=m[1])
                     for m in re.finditer(r"^Mcu\.(Name|CPN)=(.+)$",source,re.M))
    try:
        owned=_record(root)
    except (ValueError,OSError) as exc:
        owned=None
        model["diagnostics"].append(str(exc))
    return dict(**model, cmake=files(root,["CMakeLists.txt","CMakePresets.json","CMakeUserPresets.json"]),
                chips=sorted({row["value"] for row in chips}),chip_details=chips,modules=installed_modules(owned),
                ld=files(root,["*.ld","cmake/*.ld"]),ioc=ioc,elf=outputs("*.elf"),map=outputs("*.map"),
                compile_commands=outputs("compile_commands.json"),
                telemetry="tools/telemetry" if (root/"tools/telemetry").is_dir() else None,
                observations=[name for name in ("captures","memory_reports","rosys_data","experiments") if (root/name).is_dir()])


def package_info(modules):
    return {name:json.loads(safe(PACKAGES, name+"/package.json").read_bytes()) for name in modules}


def release(modules):
    packages = package_info(modules)
    files = {history.TOOL+"observe.cmake": (KIT/"observe.cmake").read_bytes()}
    owners = {name: ["shared"] for name in files}
    configs, switches = {}, set()
    manifest = ["# ROSys installed package build entries"]
    for name, package in packages.items():
        paths = package["files"]
        switch, entry, config = (package[k] for k in ("switch", "entry", "config"))
        if (package.get("model") != "rosys.observation-package/2" or package.get("id") != name
                or not isinstance(package.get("version"), str) or not package["version"]
                or not re.fullmatch(r"ROSYS_[A-Z0-9_]+", switch) or switch in switches
                or not isinstance(paths, list) or not all(history.relative(p) for p in paths)
                or len(paths) != len(set(paths)) or entry not in paths or config not in paths
                or Path(entry).suffix != ".cmake" or Path(config).suffix != ".json"):
            raise ValueError("工具包发行描述无效: " + name)
        switches.add(switch)
        configs[name] = history.TOOL + config
        for relative in paths:
            target = history.TOOL + relative
            if not history.tool_file(target) or relative in {"observe.cmake", "installed.cmake"}:
                raise ValueError("工具包文件路径占用公共入口: "+relative)
            data = safe(PACKAGES/name, relative).read_bytes()
            if target in files and files[target] != data:
                raise ValueError("共享文件存在不一致的发行内容: "+relative)
            files[target] = data
            owners.setdefault(target, []).append(name)
        manifest.extend((f'list(APPEND _rosys_package_switches {switch})',
                         f'set(_rosys_entry_{switch} "${{CMAKE_CURRENT_LIST_DIR}}/{entry}")'))
    files[history.TOOL+"installed.cmake"] = ("\n".join(manifest)+"\n").encode()
    owners[history.TOOL+"installed.cmake"] = ["shared"]
    return packages, files, owners, configs


def payload(modules=("o01","o04")):
    return release(modules)[1]


def _digest(data):
    return hashlib.sha256(data).hexdigest()


_record = history.read


def installed_modules(record):
    return sorted(record["packages"]) if record else []


def requested_modules(value):
    if not isinstance(value,(list,tuple)) or not value or not all(x in ("o01","o04") for x in value):
        raise ValueError("请选择 O01 或 O04")
    return sorted(set(value))


def plan(root,modules=("o01","o04"),settings=None,identity=None):
    settings=settings or {}
    requested=requested_modules(modules)
    existing=_record(root)
    installed=installed_modules(existing)
    modules=sorted(set(requested+installed))
    packages,desired,owners,configs=release(modules)
    selected=cmake.inspections(root,settings)["selected"]
    if existing and not settings.get("target") and (not selected or selected["name"]==existing["target"]):
        selected=dict(selected or {},name=existing["target"],integration=existing["integration"],status="installed")
    conflicts=[]
    files={}
    retained=[]
    previous_files=existing["files"] if existing else {}
    previous_versions=existing["packages"] if existing else {}
    name=selected and selected.get("name")
    point=selected and selected.get("integration")
    if not name or not cmake.TARGET.fullmatch(name):
        conflicts.append("未确定固件目标。请在构建配置中选择候选或手动指定。")
    elif not point:
        conflicts.append("没有可确认的集成位置。请指定目标作用域内、在目标创建后执行的 CMake 文件。")
    elif existing and (name,point)!=(existing["target"],existing["integration"]):
        conflicts.append("已部署目标或位置发生变化。请先回滚旧目标。")
    else:
        entry=safe(root,point)
        if not history.cmake_entry(point) or not entry.is_file():
            conflicts.append("集成点必须指向工程内现有的 CMakeLists.txt 或 .cmake 文件。")
        else:
            original=entry.read_bytes()
            if not settings.get("integration") and re.search(rb"^\s*return\s*\(",original,re.M|re.I) and not existing:
                conflicts.append("CMake 文件含提前返回分支。请选择实际执行的集成文件。")
            else:
                files={**desired,point:original if existing else history.integration_bytes(root,point,name,original)}
                owners[point]=["shared"]
                files.update({p:None for p in previous_files.keys()-files.keys()})
                if existing:
                    for mode,config in existing["configs"].items():
                        if configs.get(mode)!=config:
                            conflicts.append(f"{mode.upper()} 工程配置路径变更，需要明确迁移，已保留: {config}")
    if "o01" in requested and not existing and (root/"tools/telemetry").exists():
        conflicts.append("已有 tools/telemetry。O01 接入保留现有配置；请先评估是否适合并存。")
    edits=[]
    for path,data in sorted(files.items()):
        target=safe(root,path)
        previous=target.read_bytes() if target.is_file() else None
        before=_digest(previous) if previous is not None else None
        owned=path in previous_files
        modified=owned and previous_files[path]!=before
        config=path in configs.values()
        if owned and config and previous is not None and data is not None:
            if modified:
                retained.append(path)
            data=files[path]=previous
        elif modified:
            conflicts.append("已部署文件有本地修改或缺失: "+path)
        elif path!=point and target.exists() and not owned:
            conflicts.append("路径包含非本部署文件: "+path)
        before_lines=(previous or b"").decode(errors="replace").splitlines(keepends=True)
        after_lines=(data or b"").decode(errors="replace").splitlines(keepends=True)
        operation="remove" if data is None else "add" if previous is None else "keep" if previous==data else "update"
        edits.append(dict(path=path,before=before,after=_digest(data) if data is not None else None,
                          operation=operation,change=previous!=data,
                          rollback="restore" if path==point else "remove",diff="".join(
                              difflib.unified_diff(before_lines,after_lines,path+" (现有)",path+" (计划)"))))
    inputs={path:_sha(safe(root,path)) for path in (selected or {}).get("inputs",[]) if safe(root,path).is_file()}
    root_stat=root.stat()
    versions={name:p["version"] for name,p in packages.items()}
    record_sha=_sha(root/OWNER) if existing else None
    fingerprint=[str(root),root_stat.st_dev,root_stat.st_ino,identity,VERSION,settings,requested,versions,name,point,
                 inputs,edits,conflicts,owners,configs,record_sha]
    key=_digest(json.dumps(fingerprint,sort_keys=True).encode())
    return dict(model=VERSION,id=key,root=str(root),target=name,integration=point,files=edits,conflicts=conflicts,
                installed=bool(existing),modules=modules,installed_modules=installed,versions=versions,
                installed_versions=previous_versions,preserved_configs=retained,owners=owners,configs=configs,record_sha=record_sha,
                note="生成 C/H 位于构建目录。O01 为 V1 编码接入，O04 为编译链接探针。"),files


def _write(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix=".rosys-",delete=False) as file:
        temp=Path(file.name)
        try:
            file.write(data)
            file.flush()
            if path.exists():
                temp.chmod(stat.S_IMODE(path.stat().st_mode))
            else:
                temp.chmod(0o644)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def _parents(root,path,created):
    if path!=root and not path.exists():
        _parents(root,path.parent,created)
        path.mkdir()
        created.append(str(path.relative_to(root)))


def _clean_dirs(root,created):
    for name in sorted(set(created),key=lambda n:len(Path(n).parts),reverse=True):
        path=safe(root,name)
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()


def _restore_files(root,previous):
    for name,before,mode in reversed(previous):
        path=safe(root,name)
        if before is None:
            path.unlink(missing_ok=True)
        else:
            _write(path,before)
            path.chmod(mode)


def apply(root,plan_id,modules=("o01","o04"),settings=None,identity=None):
    preview,files=plan(root,modules,settings,identity)
    if preview["id"]!=plan_id or preview["conflicts"]:
        raise ValueError("部署计划已变化，请重新预览。"+"；".join(preview["conflicts"]))
    existing=_record(root)
    if (existing and existing["model"]==VERSION and existing["packages"]==preview["versions"]
            and existing["owners"]==preview["owners"] and existing["configs"]==preview["configs"]
            and not any(e["change"] for e in preview["files"])):
        return dict(changed=False,installed=True,modules=preview["installed_modules"])
    point=preview["integration"]
    originals=existing["originals"] if existing else {point:base64.b64encode(safe(root,point).read_bytes()).decode()}
    created,previous=[],[]
    try:
        _parents(root,safe(root,OWNER).parent,created)
        for edit in preview["files"]:
            name=edit["path"]
            path=safe(root,name)
            before=path.read_bytes() if path.is_file() else None
            if (_digest(before) if before is not None else None)!=edit["before"]:
                raise ValueError("文件在应用期间发生变化，请重新预览: "+name)
            data=files[name]
            if before!=data:
                mode=stat.S_IMODE(path.stat().st_mode) if before is not None else None
                if data is None:
                    path.unlink()
                else:
                    _parents(root,path.parent,created)
                    _write(path,data)
                previous.append((name,before,mode))
        fingerprints={e["path"]:e["after"] for e in preview["files"] if e["after"] is not None}
        for name in preview["preserved_configs"]:
            fingerprints[name]=existing["files"][name]
        record=dict(model=VERSION,files=fingerprints,originals=originals,target=preview["target"],
                    integration=point,packages=preview["versions"],owners=preview["owners"],configs=preview["configs"],
                    directory_log=(existing["directory_log"] if existing else [])+created)
        record_path=safe(root,OWNER)
        if (not record_path.exists() if preview["record_sha"] is None else
                record_path.is_file() and _sha(record_path)==preview["record_sha"]):
            _write(record_path,json.dumps(history.seal(root,record),indent=2,ensure_ascii=False).encode())
        else:
            raise ValueError("部署记录已变化，请重新预览")
    except Exception:
        _restore_files(root,previous)
        _clean_dirs(root,created)
        raise
    return dict(changed=True,installed=True,modules=preview["modules"])


def rollback(root):
    record=_record(root)
    if not record:
        return dict(changed=False)
    for name,digest in record["files"].items():
        path=safe(root,name)
        if not path.is_file() or _sha(path)!=digest:
            raise ValueError("已部署文件被修改，保留用户修改: "+name)
    previous=[]
    try:
        for name in [*record["files"],OWNER]:
            path=safe(root,name)
            old=path.read_bytes()
            mode=stat.S_IMODE(path.stat().st_mode)
            if name in record["originals"]:
                _write(path,base64.b64decode(record["originals"][name],validate=True))
            else:
                path.unlink()
            previous.append((name,old,mode))
    except Exception:
        _restore_files(root,previous)
        raise
    _clean_dirs(root,record["directory_log"])
    return dict(changed=True)


def build(root,relative="build/observed",enabled=True,stress=False,*,o01=None,o04=None,settings=None):
    out=safe(root,relative)
    settings=settings or {}
    o01=enabled if o01 is None else o01
    o04=enabled if o04 is None else o04
    record=_record(root,authenticate=False)
    requested=settings.get("target") or (record["target"] if record else None)
    flag=lambda value:"ON" if value else "OFF"
    command=cmake.configure(root,out,settings,arm=True)
    command.extend([f"-DROSYS_O01={flag(o01)}",f"-DROSYS_O04={flag(o04)}",f"-DROSYS_STRESS_BUILD={flag(stress)}"])
    logs=[cmake.run(command,root)]
    if logs[-1]["exit_code"]:
        return dict(ok=False,logs=logs)
    rows,_=cmake.codemodel(root,out,settings.get("configuration"))
    choices={row["name"]:row for row in rows if row["type"]=="EXECUTABLE" and (row["name"]==requested if requested else row["firmware"])}
    if len(choices)!=1:
        return dict(ok=False,logs=logs,error="构建配置没有唯一的可执行固件目标")
    name,target=next(iter(choices.items()))
    command=["cmake","--build",str(out),"--target",name]
    if settings.get("configuration"):
        command.extend(["--config",settings["configuration"]])
    logs.append(cmake.run(command,root))
    if logs[-1]["exit_code"]:
        return dict(ok=False,logs=logs)
    elf=None
    for path in map(Path,target["artifacts"]):
        if path.is_file():
            with path.open("rb") as file:
                if file.read(4)==b"\x7fELF":
                    elf=path
                    break
    if elf is None:
        return dict(ok=False,logs=logs,error="目标构建产物缺少 ELF")
    binary=read_elf(elf.read_bytes())
    nm=subprocess.check_output(["arm-none-eabi-nm",str(elf)],text=True)
    size=subprocess.check_output(["arm-none-eabi-size",str(elf)],text=True)
    required={"telemetry_encode":o01,"rosys_execution_probe":o04}
    names={line.split()[-1] for line in nm.splitlines() if line.split()}
    observed={symbol:symbol in names for symbol in required}
    maps=[p for p in map(Path,target.get("maps",[])) if p.is_file() and p.resolve()==p]
    if not maps:
        maps=[p for p in elf.parent.glob("*.map") if p.is_file() and p.resolve()==p]
    text,data,bss=map(int,size.splitlines()[1].split()[:3])
    return dict(ok=binary["machine"]=="EM_ARM" and required==observed,logs=logs,elf=str(elf),target=name,
                map=str(maps[0]) if len(maps)==1 else None,machine=binary["machine"],sha256=_sha(elf),size=size,
                resources=dict(text=text,data=data,bss=bss),o01=o01,o04=o04,symbols=observed)


def combinations(root,settings=None):
    modules=installed_modules(_record(root))
    if not modules:
        raise ValueError("先确认部署")
    builds={}
    for o01,o04 in ((False,False),(True,False),(False,True),(True,True)):
        if (o01 and "o01" not in modules) or (o04 and "o04" not in modules):
            continue
        builds[f"O01={int(o01)} / O04={int(o04)}"]=build(root,f"build/rosys-{int(o01)}{int(o04)}",
                                                    o01=o01,o04=o04,settings=settings)
    baseline=next(iter(builds.values())).get("resources")
    for result in builds.values():
        if baseline and "resources" in result:
            result["delta"]={key:value-baseline[key] for key,value in result["resources"].items()}
    return dict(ok=all(result["ok"] for result in builds.values()),builds=builds)
