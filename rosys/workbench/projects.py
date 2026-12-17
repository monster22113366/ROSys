"""A local registry of explicitly scoped, versioned project profiles."""
import hashlib
import json
import tempfile
import re
import shutil
from pathlib import Path

from .deployment import TEMPLATE, safe, scan
from .profile import load_profile

PROJECT_FILE = "rosys.project.json"


class Projects:
    def __init__(self, root, primary):
        self.root = Path(root).resolve() if root else None
        self.primary = primary
        self.registry = None if self.root is None else self.root / ".rosys-projects.json"
        self.disabled = set()
        if self.registry and self.registry.is_file():
            self.disabled = set(json.loads(self.registry.read_text()).get("removed", []))

    def browse(self,value=None):
        folder=self.directory(value or str(self.root or Path.home()))
        entries=[]
        for path in sorted(folder.iterdir(),key=lambda p:p.name.casefold()):
            if not path.name.startswith(".") and not path.is_symlink() and path.is_dir():
                entries.append(dict(name=path.name,path=str(path)))
                if len(entries)>=300:
                    break
        return dict(path=str(folder),parent=str(folder.parent) if self.allowed(folder.parent) else None,
                    home=str(Path.home()),entries=entries)

    def allowed(self,path):
        roots=(Path.home().resolve(),self.root, self.root.parent if self.root else None)
        return any(root is not None and path.is_relative_to(root) for root in roots)

    def directory(self,value):
        if not isinstance(value,str) or not value.strip():
            raise ValueError("请选择本地工程目录")
        path=Path(value).expanduser()
        if not path.is_absolute():
            raise ValueError("工程路径必须是绝对路径或 ~/ 开头")
        folder=path.resolve(strict=True)
        if not self.allowed(folder):
            raise PermissionError("目录必须位于用户主目录或工作台数据目录所在范围")
        if not folder.is_dir():
            raise ValueError("所选路径不是目录")
        return folder

    def external(self,key=None):
        if not self.root:
            raise PermissionError("启动时未设置工程注册目录")
        directory=safe(self.root,".project-profiles")
        return directory if key is None else safe(directory,key+".json")

    def register(self,value,label):
        folder=self.directory(value)
        if any(row.get("root")==str(folder) for row in self.list()):
            raise FileExistsError("此目录已注册")
        key="ext-"+hashlib.sha256(str(folder).encode()).hexdigest()[:16]
        path=self.external(key)
        found=scan(folder)
        output=safe(self.root,".external-data/"+key)
        data=dict(model="rosys.project/1",name=label or folder.name,root=str(folder),hardware=dict(enabled=False,backend="mock"),
                  firmware={name:found[name][0] for name in ("elf","map","ld","compile_commands") if len(found[name])==1},
                  telemetry=dict(transport="mock",tools=found["telemetry"]),
                  outputs={kind:str(output/kind) for kind in ("captures","analysis","memory_reports")})
        self._write_profile(path,data)
        self.disabled.discard(key)
        self.persist()
        return dict(id=key,project=load_profile(path).public())

    @staticmethod
    def _write_profile(path,data):
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent,mode="w",encoding="utf-8",delete=False) as tmp:
            stage=Path(tmp.name)
            try:
                json.dump(data,tmp,ensure_ascii=False,allow_nan=False,indent=2)
                tmp.flush()
                load_profile(stage)
                stage.replace(path)
            finally:
                stage.unlink(missing_ok=True)

    def path(self, name):
        if not self.root or not isinstance(name, str) or not re.fullmatch(r"[\w-]{1,64}", name):
            raise ValueError("工程名须为 1–64 个字母、数字、下划线或连字符")
        return safe(self.root, name)

    def list(self):
        found = {}
        if self.root:
            for folder in sorted(self.root.iterdir()):
                if folder.is_dir() and not folder.is_symlink() and re.fullmatch(r"[\w-]{1,64}", folder.name):
                    file = safe(folder, PROJECT_FILE)
                    if file.is_file() and folder.name not in self.disabled:
                        found[folder.name] = file
        external=self.external() if self.root else None
        if external and external.is_dir():
            for file in sorted(external.glob("ext-*.json")):
                if file.is_file() and not file.is_symlink() and file.stem not in self.disabled:
                    found[file.stem]=file
        primary_key = self.primary.root.name if self.primary.root.parent == self.root else "default"
        found[primary_key] = self.primary.path
        rows = []
        for key, file in found.items():
            try:
                profile = load_profile(file)
                if external and file.parent==external:
                    self.directory(str(profile.root))
                elif key != primary_key:
                    self._scoped(profile, self.path(key))
                rows.append(dict(id=key, name=profile.data["name"], root=str(profile.root), path=str(file)))
            except (OSError, ValueError, PermissionError) as exc:
                rows.append(dict(id=key, name=key, error=str(exc)))
        return rows

    def load(self, key):
        row = next((row for row in self.list() if row["id"] == key), None)
        if row is None or "error" in row:
            raise ValueError(row.get("error", "找不到工程") if row else "找不到工程")
        return load_profile(row["path"])

    def _scoped(self, profile, folder):
        if profile.root != folder or profile.data["hardware"]["enabled"] or profile.data["hardware"]["backend"] != "mock":
            raise PermissionError("目录注册只允许项目根目录与 Mock 后端")
        for name in ("captures", "analysis", "memory_reports"):
            target = profile.output(name)
            if target == folder or not target.is_relative_to(folder):
                raise PermissionError("项目输出须位于该目录内")
        return profile

    def save(self, key, settings, operation):
        if operation=="edit" and re.fullmatch(r"ext-[0-9a-f]{16}",key):
            path=self.external(key)
            current=self.load(key)
            if not isinstance(settings,dict):
                raise ValueError("配置须为对象")
            allowed={k:settings[k] for k in ("name","firmware","chip","telemetry","motion") if k in settings}
            if "build" in settings:
                if not isinstance(settings["build"],dict):
                    raise ValueError("build 必须是对象")
                allowed["build"]=current.data["build"] | {k:v for k,v in settings["build"].items()
                    if k in ("directory","target","configuration","preset","toolchain","integration")}
            self._write_profile(path,current.data|allowed)
            return load_profile(path).public()
        folder = self.path(key)
        if not isinstance(settings, dict):
            raise ValueError("配置须为对象")
        if operation == "fixture":
            shutil.copytree(TEMPLATE, folder)
        if not folder.is_dir():
            raise FileNotFoundError(f"工程目录不存在: {folder}")
        target = safe(folder, PROJECT_FILE)
        if operation in ("create", "fixture") and target.exists() or operation == "edit" and not target.is_file():
            raise ValueError("配置文件状态与操作不符")
        if operation == "import" and not settings and target.is_file():
            profile = self._scoped(load_profile(target), folder)
        else:
            current = load_profile(target).data if operation == "edit" else {}
            tmp = safe(folder, ".rosys-profile.pending")
            data = current | settings | dict(model="rosys.project/1", root=".",
                                             hardware=dict(backend="mock", enabled=False))
            if operation in ("create", "fixture") and "firmware" not in settings:
                found = scan(folder)
                data["firmware"] = {k: found[k][0] for k in ("elf","map","ld","compile_commands") if len(found[k]) == 1}
                if found["telemetry"]:
                    data.setdefault("telemetry", {}).update(tools=found["telemetry"])
            data.setdefault("name", key)
            with tmp.open("x") as file:
                json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
            try:
                self._scoped(load_profile(tmp), folder)
                tmp.replace(target)
            finally:
                tmp.unlink(missing_ok=True)
            profile = load_profile(target)
        if key in self.disabled:
            self.disabled.remove(key)
            self.persist()
        return profile.public()

    def persist(self):
        target = safe(self.root, self.registry.name)
        tmp = safe(self.root, ".rosys-projects.pending")
        with tmp.open("x") as file:
            json.dump(dict(removed=sorted(self.disabled)), file)
        tmp.replace(target)

    def remove(self, key):
        if self.load(key).path == self.primary.path:
            raise ValueError("启动工程不能移除")
        self.disabled.add(key)
        self.persist()
