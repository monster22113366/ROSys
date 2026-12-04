"""Experiment history and data lifecycle under the project's output directories.

Layout (all inside profile.outputs.*): captures/<name>/, memory_reports/<name>/, analysis/<name>/.
Export: one ZIP per experiment with a manifest of SHA-256 hashes.
Import: ZIP members are validated (no absolute paths, no '..', no symlinks, size limits,
manifest hashes) before anything is extracted into a fresh directory. Importing never
triggers an action: imported files are data only.
"""
import hashlib
import json
import shutil
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

KINDS = ("captures", "memory_reports", "analysis")
MAX_IMPORT_BYTES = 2 * 1024 ** 3
MAX_MEMBERS = 10000


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class Store:
    def __init__(self, profile):
        self.profile = profile
        self.roots = {k: profile.output(k) for k in KINDS}

    def _dir(self, kind, name):
        if kind not in KINDS:
            raise ValueError(f"未知类别 {kind}")
        if not name or "/" in name or "\\" in name or name in (".", "..") or name.startswith("."):
            raise ValueError("实验名无效")
        path = (self.roots[kind] / name).resolve()
        if path.parent != self.roots[kind].resolve():
            raise PermissionError("路径越界")
        return path

    def list(self):
        out = []
        for kind, root in self.roots.items():
            if not root.is_dir():
                continue
            for d in sorted(root.iterdir()):
                if not d.is_dir() or d.name.startswith("."):
                    continue
                meta = {}
                for name in ("metadata.json",):
                    if (d / name).is_file():
                        try:
                            meta = json.loads((d / name).read_text())
                        except json.JSONDecodeError:
                            meta = {"error": "metadata.json 无法解析"}
                files = sorted(p.name for p in d.iterdir() if p.is_file())
                out.append(dict(kind=kind, name=d.name, files=files, bytes=sum((d / f).stat().st_size for f in files),
                                synthetic=bool(meta.get("synthetic") or meta.get("source") in ("mock", "synthetic", "host-simulated")),
                                metadata={k: meta.get(k) for k in ("start_utc", "end_utc", "end_reason", "schema_fingerprint",
                                                                   "bytes_received", "source", "model", "generated_at")}))
        return out

    def path(self, kind, name):
        p = self._dir(kind, name)
        if not p.is_dir():
            raise FileNotFoundError(f"{kind}/{name} 不存在")
        return p

    def export(self, kind, name, out_dir=None):
        src = self.path(kind, name)
        out_dir = Path(out_dir or tempfile.mkdtemp(prefix="rosys-export-"))
        target = out_dir / f"{kind}__{name}.zip"
        manifest = dict(model="rosys.export/1", kind=kind, name=name, exported=datetime.now(timezone.utc).isoformat(),
                        profile_sha256=self.profile.sha256, files={})
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(src.rglob("*")):
                if p.is_symlink():
                    continue
                if p.is_file():
                    rel = p.relative_to(src).as_posix()
                    manifest["files"][rel] = _sha(p)
                    z.write(p, f"{name}/{rel}")
            z.writestr("MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        return target

    def import_zip(self, zip_path, kind=None):
        zip_path = Path(zip_path)
        with zipfile.ZipFile(zip_path) as z:
            infos = z.infolist()
            if len(infos) > MAX_MEMBERS:
                raise ValueError("ZIP 成员过多")
            if sum(i.file_size for i in infos) > MAX_IMPORT_BYTES:
                raise ValueError("ZIP 解压后过大")
            try:
                manifest = json.loads(z.read("MANIFEST.json"))
            except KeyError:
                raise ValueError("缺少 MANIFEST.json；只接受 ROSys 导出的 ZIP") from None
            if manifest.get("model") != "rosys.export/1":
                raise ValueError("不支持的导出格式")
            kind = kind or manifest["kind"]
            name = manifest["name"]
            target = self._dir(kind, name)
            if target.exists():
                raise FileExistsError(f"{kind}/{name} 已存在")
            members = {}
            for info in infos:
                if info.filename == "MANIFEST.json":
                    continue
                pp = PurePosixPath(info.filename)
                mode = info.external_attr >> 16
                if pp.is_absolute() or ".." in pp.parts or "\\" in info.filename or stat.S_ISLNK(mode):
                    raise PermissionError(f"拒绝不安全的 ZIP 成员 {info.filename!r}")
                if not pp.parts or pp.parts[0] != name:
                    raise ValueError(f"成员 {info.filename!r} 不在 {name}/ 之下")
                if info.is_dir():
                    continue
                members["/".join(pp.parts[1:])] = info
            if set(members) != set(manifest["files"]):
                raise ValueError("ZIP 内容与 MANIFEST 不一致")
            self.roots[kind].mkdir(parents=True, exist_ok=True)
            stage = Path(tempfile.mkdtemp(prefix=".import-", dir=self.roots[kind]))
            try:
                for rel, info in members.items():
                    dest = stage / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(info) as src, open(dest, "wb") as out:
                        shutil.copyfileobj(src, out)
                    if _sha(dest) != manifest["files"][rel]:
                        raise ValueError(f"{rel} 的 SHA-256 与 MANIFEST 不符")
                stage.rename(target)
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
        return dict(kind=kind, name=name, files=len(members), path=str(target))
