"""Read existing CMake build metadata without running project code."""
import json
import re
import subprocess
from pathlib import Path

# CMake CMP0037, excluding initial '-' which is parsed as a build CLI option.
TARGET_NAME = r"[A-Za-z0-9_.+][A-Za-z0-9_.+-]*"
TARGET = re.compile(TARGET_NAME)
TARGET_LINE = re.compile(r"^\s*add_executable\s*\(\s*("+TARGET_NAME+r"|\$\{(?:PROJECT_NAME|CMAKE_PROJECT_NAME)\})(?=[\s)])", re.M | re.I)
CACHE_LINE = re.compile(r"^([\w_]+):\w+=(.*)$")


def inside(root, name):
    target = root / name
    if not target.is_relative_to(root) or target.resolve() != target:
        raise PermissionError(f"路径越界或为符号链接: {name}")
    return target


def read_json(path):
    if not path.is_file() or path.stat().st_size > 32 * 1024**2:
        raise ValueError(f"无法读取 CMake 元数据 {path.name}")
    return json.loads(path.read_bytes())


def cache(directory):
    path = directory / "CMakeCache.txt"
    if not path.is_file() or path.is_symlink():
        return {}
    with path.open(errors="replace") as file:
        return dict(match.groups() for line in file if (match := CACHE_LINE.fullmatch(line.rstrip())))


def build_dirs(root, configured=None):
    paths = [root]
    if configured:
        explicit = (root / configured).absolute()
        if explicit.resolve() == explicit and explicit.is_dir():
            paths.insert(0, explicit)
    for pattern in ("build*", "build*/*", "build*/*/*/CMakeCache.txt", "cmake-build*", "out", "out/*"):
        for path in sorted(root.glob(pattern))[:100]:
            folder = path.parent if path.name == "CMakeCache.txt" else path
            if folder.is_dir() and folder.resolve() == folder and folder not in paths:
                paths.append(folder)
    return paths


def _obj(reply, entry):
    name = entry["jsonFile"]
    if Path(name).name != name:
        raise ValueError("File API 回复名非法")
    return read_json(inside(reply, name))


def codemodel(root, directory, config=None):
    reply = directory / ".cmake/api/v1/reply"
    if reply.resolve() != reply or not reply.is_dir():
        return [], []
    indexes = sorted(reply.glob("index-*.json"), reverse=True)
    if not indexes:
        return [], []
    index = inside(reply, indexes[0].name)
    document = read_json(index)
    objects = {o["kind"]: o for o in document.get("objects", [])}
    if "codemodel" not in objects:
        return [], []
    model = _obj(reply, objects["codemodel"])
    if model["version"]["major"] != 2 or Path(model["paths"]["source"]) != root or Path(model["paths"]["build"]) != directory:
        return [], ["File API 源目录或构建目录不匹配: " + str(directory)]
    cfgs = model["configurations"]
    if config is not None:
        cfgs = [c for c in cfgs if c["name"] == config]
        if not cfgs:
            return [], ["File API 不含指定配置: "+config]
    inputs = {root/"CMakeLists.txt"}
    if "cmakeFiles" in objects:
        for entry in _obj(reply, objects["cmakeFiles"]).get("inputs", []):
            if not entry.get("isGenerated"):
                path = root/entry["path"]
                if path.is_relative_to(root) and path.resolve() == path:
                    inputs.add(path)
    rows = []
    for configuration in cfgs:
        for item in configuration["targets"]:
            target = _obj(reply, item)
            directory_row = configuration["directories"][item["directoryIndex"]]
            location = root / directory_row["source"] / "CMakeLists.txt"
            graph = target.get("backtraceGraph", {})
            node = target.get("backtrace")
            definition = None
            while node is not None:
                pos=graph["nodes"][node]
                command=graph["commands"][pos["command"]] if "command" in pos else ""
                if command.lower() in ("add_executable","add_library"):
                    path=root/graph["files"][pos["file"]]
                    if path.is_relative_to(root) and path.resolve()==path:
                        inputs.add(path)
                        definition=dict(file=str(path.relative_to(root)),line=pos.get("line"))
                    break
                node=pos.get("parent")
            if location.is_relative_to(root) and location.resolve()==location:
                inputs.add(location)
                integration=str(location.relative_to(root)) if location.is_file() else None
            else:
                integration=None
            artifacts=[str(path) for v in target.get("artifacts",[]) if
                       (path:=directory/v["path"]).is_relative_to(directory) and path.resolve()==path]
            flags=" ".join(fragment.get("fragment","") for fragment in target.get("link",{}).get("commandFragments",[]))
            maps=[str(path) for path in (
                (directory/target["paths"]["build"]/match.strip('"')).resolve()
                for match in re.findall(r"(?:^|[ ,])-Map(?:=|,|\s+)(\"[^\"]+\"|[^ ,]+)",flags))
                if path.is_relative_to(directory)]
            firmware=target["type"]=="EXECUTABLE" and (any(p.endswith(".elf") for p in artifacts) or
                       bool(re.search(r"(arm-none-eabi|--script|(?:^|\s|,)-T\s*\S+|-mthumb)",flags)))
            if any(x in {"tests","test","examples"} for x in Path(directory_row["source"]).parts):
                firmware=False
            rows.append(dict(name=target["name"],type=target["type"],configuration=configuration["name"],
                             build_dir=str(directory),definition=definition,integration=integration,
                             artifacts=artifacts,maps=maps,source="CMake File API",firmware=firmware,
                             sources=[row["path"] for row in target.get("sources",[])]))
    stale=any(not path.is_file() or path.stat().st_mtime_ns>index.stat().st_mtime_ns for path in inputs)
    for row in rows:
        row["status"]="stale" if stale else "identified"
        row["inputs"]=[str(p.relative_to(root)) for p in sorted(inputs) if p.is_file()]
    return rows, (["File API 早于工程 CMake 输入，需要重新配置或人工确认"] if stale else [])


def inspections(root, settings=None):
    settings=settings or {}
    configured=settings.get("directory")
    dirs=build_dirs(root,configured)
    rows, notices, discovered = [], [], []
    for directory in dirs:
        values=cache(directory)
        if values.get("CMAKE_HOME_DIRECTORY") not in (None,str(root)):
            notices.append("构建缓存属于其他源码目录: "+str(directory))
            continue
        try:
            items,warnings=codemodel(root,directory,settings.get("configuration"))
        except (OSError,ValueError,KeyError,TypeError,IndexError,PermissionError) as exc:
            items,warnings=[],["无法验证 File API: "+str(exc)]
        rows.extend(items)
        notices.extend(warnings)
        if values or (directory/"compile_commands.json").is_file() or items:
            discovered.append(dict(path=str(directory),generator=values.get("CMAKE_GENERATOR"),
                                   configuration=values.get("CMAKE_BUILD_TYPE"),toolchain=values.get("CMAKE_TOOLCHAIN_FILE"),
                                   build_file=next((n for n in ("build.ninja","Makefile") if (directory/n).is_file()),None)))
    main=root/"CMakeLists.txt"
    if main.is_file() and main.resolve()==main:
        source=main.read_text(errors="replace")[:512000]
        project_names=re.findall(r"^\s*project\s*\(\s*([A-Za-z0-9_.+][A-Za-z0-9_.+-]*)(?=[\s)])",source,re.M|re.I)
        fixed_names=re.findall(r"^\s*set\s*\(\s*CMAKE_PROJECT_NAME\s+([A-Za-z0-9_.+][A-Za-z0-9_.+-]*)\s*\)",source,re.M|re.I)
        for match in TARGET_LINE.finditer(source):
            name=match[1]
            variable=name.startswith("${")
            if variable:
                choices=project_names if name=="${PROJECT_NAME}" else fixed_names or project_names
                if len(choices)!=1:
                    continue
                name=choices[0]
            if any(c["name"]==name and c["status"]=="identified" for c in rows):
                continue
            line=source.count("\n",0,match.start())+1
            marked=bool(re.search(r"^# ROSYS_OBSERVATION_TARGET "+re.escape(name)+r"$",source,re.M))
            rows.append(dict(name=name,type="EXECUTABLE",definition=dict(file="CMakeLists.txt",line=line),
                             integration="CMakeLists.txt", source="CMakeLists.txt 常量名称提示" if variable else "CMakeLists.txt 字面声明",firmware=marked,
                             status="candidate",inputs=["CMakeLists.txt"]))
    presets=[]
    for name in ("CMakePresets.json","CMakeUserPresets.json"):
        path=root/name
        if path.is_file() and path.resolve()==path:
            try:
                presets.extend(p["name"] for p in read_json(path).get("configurePresets",[]) if not p.get("hidden"))
            except (OSError,ValueError,KeyError,TypeError):
                notices.append("无法读取 "+name)
    preferred=[c for c in rows if c["status"]=="identified"]
    if configured:
        preferred=[c for c in preferred if c["build_dir"]==str((root/configured).absolute())]
    firmware={c["name"] for c in preferred if c["firmware"]}
    marked={c["name"] for c in rows if c["firmware"] and c["status"]=="candidate"}
    picked=settings.get("target") or (next(iter(firmware)) if len(firmware)==1 else next(iter(marked)) if not firmware and len(marked)==1 else None)
    selected=None
    if picked:
        known=[c for c in preferred if c["name"]==picked]
        if known and all(c["type"]!="EXECUTABLE" for c in known):
            notices.append("所选目标为非可执行 CMake 目标")
        else:
            eligible=[c for c in (known or rows) if c["name"]==picked and c["type"]=="EXECUTABLE"]
            trusted=[c for c in eligible if c["status"]=="identified" or c["status"]=="candidate" and
                     (c["firmware"] or settings.get("target"))]
            selected=dict(trusted[0]) if trusted else (dict(name=picked,type="未验证",inputs=[]) if settings.get("target") else None)
            if selected is not None:
                points={c.get("integration") for c in trusted}
                if len(points)>1:
                    selected["integration"]=None
                selected.update(integration=settings.get("integration") or selected.get("integration"),
                                status="specified" if settings.get("target") else selected["status"])
    return dict(system="cmake" if main.is_file() else None,source_dir=str(root),dirs=discovered,
                target_details=rows,targets=sorted({c["name"] for c in rows if c["type"]=="EXECUTABLE"}),
                selected=selected,presets=sorted(set(presets)),diagnostics=list(dict.fromkeys(notices)))


def request_api(out):
    query=out/".cmake/api/v1/query"
    query.mkdir(parents=True,exist_ok=True)
    for name in ("codemodel-v2","cmakeFiles-v1"):
        (query/name).touch(exist_ok=True)


def configure(root, out, settings, *, arm=False):
    request_api(out)
    command=["cmake"]
    if settings.get("preset"):
        command.extend(["--preset",settings["preset"]])
    command.extend(["-S",str(root),"-B",str(out)])
    if settings.get("toolchain"):
        command.append("-DCMAKE_TOOLCHAIN_FILE="+str(root/settings["toolchain"]))
    elif arm and not settings.get("preset"):
        command.extend(["-DCMAKE_SYSTEM_NAME=Generic","-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY",
                        "-DCMAKE_C_COMPILER=arm-none-eabi-gcc","-DCMAKE_CXX_COMPILER=arm-none-eabi-g++"])
    if settings.get("configuration"):
        command.append("-DCMAKE_BUILD_TYPE="+settings["configuration"])
    return command


def run(command,root):
    result=subprocess.run(command,cwd=root,capture_output=True,text=True,errors="replace",timeout=90)
    raw=(result.stdout+result.stderr)[-14000:]
    output=re.sub(r"(?i)((?:#token=|bearer\s+|(?:[\w_-]*token|secret|password)\s*[:=]\s*))[\w./+=-]+",r"\1<redacted>",raw)
    return dict(command=command,exit_code=result.returncode,output=output)
