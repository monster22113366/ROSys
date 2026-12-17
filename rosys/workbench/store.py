"""Project-local experiment index and validated, atomic ZIP exchange."""
import hashlib
import json
import os
import shutil
import stat
import tempfile
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

KINDS = ("captures", "memory_reports", "analysis")
MAX_IMPORT_BYTES = 2 * 1024 ** 3
MAX_MEMBERS = 10000
INDEX_LOCK = threading.RLock()
LEGACY_REQUIRED = {"raw.bin", "schema.json", "metadata.json"}


def _sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _files(src):
    for directory, dirs, files in os.walk(src, followlinks=False):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and not (Path(directory) / x).is_symlink())
        for name in sorted(files):
            path = Path(directory) / name
            if not name.startswith(".") and not path.is_symlink() and path.is_file():
                yield path


def export_directory(src, kind, target, profile_sha256=None, *, metadata=None):
    manifest = dict(model="rosys.export/1", kind=kind, name=src.name, profile_sha256=profile_sha256, files={})
    target = Path(target)
    fd, tmp = tempfile.mkstemp(prefix=".export-", dir=target.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in _files(src):
                rel = path.relative_to(src).as_posix()
                if rel=="metadata.json" and metadata is not None:
                    manifest["files"][rel]=hashlib.sha256(metadata).hexdigest()
                    archive.writestr(f"{src.name}/{rel}",metadata)
                else:
                    manifest["files"][rel] = _sha(path)
                    archive.write(path, f"{src.name}/{rel}")
            archive.writestr("MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        Path(tmp).replace(target)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return target


def _members(archive):
    members = {}
    names = set()
    for info in archive.infolist():
        pp = PurePosixPath(info.filename)
        mode = info.external_attr >> 16
        if (pp.is_absolute() or ".." in pp.parts or "\\" in info.filename or not pp.parts
                or stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)):
            raise PermissionError(f"拒绝不安全的 ZIP 成员 {info.filename!r}")
        key = pp.as_posix()
        if key in names:
            raise ValueError(f"重复 ZIP 成员 {key}")
        names.add(key)
        if not info.is_dir():
            members[key] = info
    return members


def _legacy_metadata(stage, name):
    from rosys.motion.capture import schema_fingerprint
    schema = json.loads((stage / "schema.json").read_text())
    meta = json.loads((stage / "metadata.json").read_text())
    if not isinstance(schema, dict) or schema.get("version") != 1 or schema_fingerprint(schema) != schema.get("fingerprint"):
        raise ValueError("旧 O01 ZIP 的 V1 schema 指纹无效")
    if not isinstance(meta, dict) or meta.get("schema_fingerprint", schema["fingerprint"]) != schema["fingerprint"]:
        raise ValueError("旧 O01 ZIP 的元数据与 schema 不一致")
    synthetic = bool(meta.get("synthetic") or "synthetic" in str(meta.get("end_reason","")).lower())
    meta.update(name=name, import_format="dog_test-telemetry-v1", synthetic=synthetic,
                source=meta.get("source", "Synthetic" if synthetic else "Measured" if meta.get("elf_sha256") else "未知"))
    (stage / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, allow_nan=False, indent=2))


class Store:
    def __init__(self, profile):
        self.profile = profile
        self.roots = {k: profile.output(k) for k in KINDS}
        self.index = self.roots["analysis"].parent / ".rosys-experiments.json"

    @staticmethod
    def _key(kind,name):
        return f"{kind}/{name}"

    def _ledger(self):
        if self.index.is_symlink():
            raise PermissionError("实验索引不能是符号链接")
        return json.loads(self.index.read_text()) if self.index.is_file() else {}

    def _publish(self,data):
        self.index.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=self.index.parent,delete=False) as f:
            pending=Path(f.name)
            try:
                json.dump(data,f,ensure_ascii=False,allow_nan=False)
                f.flush()
                pending.replace(self.index)
            finally:
                pending.unlink(missing_ok=True)

    @staticmethod
    def _identity(path):
        stat=path.stat()
        return [stat.st_dev,stat.st_ino]

    def mark_managed(self,kind,name):
        directory=self.path(kind,name)
        with INDEX_LOCK:
            ledger=self._ledger()
            ledger.setdefault(self._key(kind,name),{})["owned"]=self._identity(directory)
            self._publish(ledger)

    def owns(self,kind,name):
        directory=self.path(kind,name)
        with INDEX_LOCK:
            entry=self._ledger().get(self._key(kind,name),{})
            return entry.get("owned")==self._identity(directory)

    def _archive_owned(self,entry,path):
        if not path.is_file() or path.is_symlink():
            return False
        identity=self._identity(path)
        return identity in (entry.get("archive"),entry.get("archive_pending"))

    def archive_current(self, directory):
        with INDEX_LOCK:
            entry=self._ledger().get(self._key("captures",directory.name),{})
            return (entry.get("owned")==self._identity(directory) and
                    self._archive_owned(entry,directory.with_name(directory.name+".zip")))

    def commit_capture_archive(self,directory,metadata,profile_sha256):
        kind,name="captures",directory.name
        target=directory.with_name(name+".zip")
        if self.path(kind,name)!=directory:
            raise PermissionError("采集归档路径与实验不匹配")
        with INDEX_LOCK:
            ledger=self._ledger()
            entry=ledger.get(self._key(kind,name),{})
            if entry.get("owned")!=self._identity(directory):
                raise PermissionError("采集目录缺少归属记录")
            if (target.exists() or target.is_symlink()) and not self._archive_owned(entry,target):
                raise PermissionError("同名归档已有外部文件，已保留")
            if self._archive_owned(entry,target):
                entry["archive"]=self._identity(target)
            with tempfile.TemporaryDirectory(prefix=".rosys-archive-",dir=target.parent) as tmp:
                staged=Path(tmp)/target.name
                export_directory(directory,kind,staged,profile_sha256,metadata=metadata)
                entry["archive_pending"]=self._identity(staged)
                self._publish(ledger)
                staged.replace(target)
                entry["archive"]=entry.pop("archive_pending")
                self._publish(ledger)

    def rename(self,kind,name,label):
        self.path(kind,name)
        if not isinstance(label,str) or not label.strip() or len(label)>180 or any(ord(c)<32 for c in label):
            raise ValueError("实验名称须为 1–180 个可读字符")
        with INDEX_LOCK:
            ledger=self._ledger()
            ledger.setdefault(self._key(kind,name),{})["label"]=label.strip()
            self._publish(ledger)
        return dict(name=name,label=label.strip())

    def remove(self,items,delete=False):
        if not isinstance(items,list) or not items or len(items)>1000:
            raise ValueError("请选择 1–1000 个实验")
        with INDEX_LOCK:
            ledger=self._ledger()
            pending={}
            for item in items:
                if not isinstance(item,dict):
                    raise ValueError("无效实验记录")
                kind,name=item.get("kind"),item.get("name")
                path=self.path(kind,name)
                key=self._key(kind,name)
                entry=ledger.get(key,{})
                if delete and entry.get("owned")!=self._identity(path):
                    raise PermissionError(f"{name} 的文件归属无法证明，只能移除索引")
                if delete and (path/"metadata.json").is_symlink():
                    raise PermissionError("实验包含外链元数据")
                archive=path.with_name(name+".zip")
                safe_archive=archive if self._archive_owned(entry,archive) else None
                pending[key]=(path,safe_archive)
            bytes_total=0
            staged=[]
            try:
                for key,(path,archive) in pending.items():
                    if delete:
                        bytes_total+=sum(p.stat().st_size for p in _files(path))
                        if archive:bytes_total+=archive.stat().st_size
                        for file in (path,archive):
                            if not file:continue
                            temp=Path(tempfile.mkdtemp(prefix=".rosys-delete-",dir=file.parent))
                            try:
                                file.rename(temp/file.name)
                            except OSError:
                                temp.rmdir()
                                raise
                            staged.append((temp,file))
                    ledger.setdefault(key,{})["hidden"]=True
                self._publish(ledger)
            except Exception:
                for temp,file in reversed(staged):
                    (temp/file.name).rename(file)
                    temp.rmdir()
                raise
            for temp,_ in staged:
                shutil.rmtree(temp)
            return dict(removed=len(pending),deleted=delete,bytes_released=bytes_total)

    def _dir(self, kind, name):
        if kind not in KINDS:
            raise ValueError(f"未知类别 {kind}")
        if (not isinstance(name, str) or not name or "/" in name or "\\" in name
                or name.startswith(".") or len(name) > 180 or any(ord(c) < 32 for c in name)):
            raise ValueError("实验名无效")
        path = self.roots[kind] / name
        if path.is_symlink() or path.resolve().parent != self.roots[kind].resolve():
            raise PermissionError("实验路径越界")
        return path

    def list(self):
        with INDEX_LOCK:
            return self._list()

    def _list(self):
        out = []
        ledger = self._ledger()
        for kind, root in self.roots.items():
            if not root.is_dir():
                continue
            for directory in sorted(root.iterdir()):
                if not directory.is_dir() or directory.is_symlink() or directory.name.startswith("."):
                    continue
                entry=ledger.get(self._key(kind,directory.name),{})
                if entry.get("hidden"):
                    continue
                meta = {}
                file = directory / "metadata.json"
                if file.is_file() and not file.is_symlink():
                    try:
                        data = json.loads(file.read_text())
                        meta = data if isinstance(data, dict) else {}
                    except (OSError, ValueError):
                        meta = {"analysis_error": "metadata.json 无法解析"}
                paths = list(_files(directory))
                sizes = {p.relative_to(directory).as_posix(): p.stat().st_size for p in paths}
                archive = root / (directory.name + ".zip")
                total = sum(sizes.values())
                meta_bytes = sizes.get("metadata.json", 0)
                managed=entry.get("owned")==self._identity(directory)
                archive_bytes=archive.stat().st_size if archive.is_file() and not archive.is_symlink() else None
                managed_archive=archive_bytes if self._archive_owned(entry,archive) else 0
                out.append(dict(kind=kind, name=directory.name, label=entry.get("label"),
                                managed=managed, managed_bytes=total+managed_archive if managed else 0,
                                files=sorted(sizes), file_sizes=sizes, bytes=total,
                                payload_bytes=total-meta_bytes, metadata_bytes=meta_bytes,
                                archive_bytes=archive_bytes,
                                synthetic=bool(meta.get("synthetic") or str(meta.get("source", "")).lower()
                                               in ("mock", "synthetic", "simulation", "host-simulated")),
                                metadata={k: meta.get(k) for k in ("start_utc", "end_utc", "end_reason", "schema_fingerprint", "project_name",
                                            "bytes_received", "source", "model", "generated_at", "experiment", "project",
                                            "build", "clock_domain", "mode", "analysis_status", "analysis_error", "elf_sha256",
                                            "analyzed_at", "import_format", "seconds", "duration_us", "offline_export", "quality", "warnings")}))
        return out

    def path(self, kind, name):
        path = self._dir(kind, name)
        if not path.is_dir() or self._ledger().get(self._key(kind,name),{}).get("hidden"):
            raise FileNotFoundError(f"{kind}/{name} 不存在")
        return path

    def artifact(self, kind, name, rel):
        directory = self.path(kind, name)
        pp = PurePosixPath(rel)
        if pp.is_absolute() or not pp.parts or any(x.startswith(".") for x in pp.parts) or "\\" in rel:
            raise PermissionError("产物路径无效")
        path = directory / pp
        if path.resolve() != path or not path.is_file():
            raise FileNotFoundError("未找到普通产物文件")
        return path

    def export(self, kind, name, out_dir=None):
        src = self.path(kind, name)
        target = Path(out_dir or tempfile.mkdtemp(prefix="rosys-export-")) / f"{kind}__{name}.zip"
        return export_directory(src, kind, target, self.profile.sha256)

    def import_zip(self, zip_path, kind=None, prepare_legacy=None):
        try:
            archive = zipfile.ZipFile(zip_path)
        except zipfile.BadZipFile as exc:
            raise ValueError("文件不是有效的 ZIP") from exc
        with archive as z:
            infos = z.infolist()
            if len(infos) > MAX_MEMBERS or sum(i.file_size for i in infos) > MAX_IMPORT_BYTES:
                raise ValueError("ZIP 超出成员或解压大小上限")
            members = _members(z)
            manifest = None
            if "MANIFEST.json" in members:
                info = members.pop("MANIFEST.json")
                if info.file_size > 4 * 1024**2:
                    raise ValueError("MANIFEST.json 过大")
                manifest = json.loads(z.read(info))
                if not isinstance(manifest, dict) or manifest.get("model") != "rosys.export/1":
                    raise ValueError("不支持的导出格式")
                name, kind = manifest.get("name"), kind or manifest.get("kind")
                if not isinstance(manifest.get("files"), dict):
                    raise ValueError("MANIFEST 缺少文件摘要")
                self._dir(kind, name)
                if any(not key.startswith(name + "/") for key in members):
                    raise ValueError("ZIP 内容超出实验目录")
                members = {key[len(name)+1:]: info for key, info in members.items()}
                if set(members) != set(manifest["files"]):
                    raise ValueError("ZIP 内容与 MANIFEST 不一致")
            else:
                kind = kind or "captures"
                parents = {key.split("/", 1)[0] for key in members}
                if LEGACY_REQUIRED <= members.keys():
                    name = Path(zip_path).stem
                elif len(parents) == 1 and all("/" in key for key in members):
                    name = next(iter(parents))
                    members = {key.split("/", 1)[1]: info for key, info in members.items()}
                else:
                    raise ValueError("旧 O01 ZIP 须包含一组 raw.bin、schema.json、metadata.json")
                if kind != "captures" or not LEGACY_REQUIRED <= members.keys():
                    raise ValueError("缺少旧 O01 V1 采集文件")
            target = self._dir(kind, name)
            if target.exists():
                raise FileExistsError(f"{kind}/{name} 已存在")
            target.parent.mkdir(parents=True, exist_ok=True)
            stage = Path(tempfile.mkdtemp(prefix=".import-", dir=target.parent))
            try:
                for rel, info in members.items():
                    dest = stage / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(info) as src, dest.open("xb") as out:
                        shutil.copyfileobj(src, out)
                    if manifest is not None and _sha(dest) != manifest["files"][rel]:
                        raise ValueError(f"{rel} 的 SHA-256 与 MANIFEST 不符")
                if manifest is None:
                    _legacy_metadata(stage, name)
                    if prepare_legacy:
                        prepare_legacy(stage)
                stage.rename(target)
                with INDEX_LOCK:
                    ledger=self._ledger()
                    # Ownership inherits only from copying into the registry, never from archive metadata.
                    ledger[self._key(kind,name)]={"owned":self._identity(target)}
                    self._publish(ledger)
            except (zipfile.BadZipFile, UnicodeError) as exc:
                raise ValueError("ZIP 内容损坏") from exc
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
        return dict(kind=kind, name=name, files=len(members), path=str(target))
