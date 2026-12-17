"""Build the ROSys V2.2 audit ZIP against the actual Git V2.1 baseline."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import zipfile

from package_v2 import ROOT, add_tree, source_files
from package_v21 import BASE_PREFIX, DEMO_EXTENSIONS, evidence_paths, revisions, sanitize_log, sha

PREFIX = "ROSys_V2.2_Independent_Audit"
V21 = "eff0a1a4d5be7e807a284e8a523cbb0938fd7db3"
EXCLUDED = {".git", "__pycache__", "node_modules", ".venv", ".venv-v2", ".pytest_cache"}


def allowed(name):
    path = Path(name)
    return (not EXCLUDED.intersection(path.parts)
            and path.suffix not in {".pyc", ".pyo", ".pem", ".key"}
            and not any(part == ".env" or part.startswith(".env.") for part in path.parts))


def evidence(base, regression):
    for name in ("baseline-head.txt", "baseline-reproduction.log", "worktree-before.txt",
                 "g5-archive-crc.txt", "reference-readonly.json", "motion-fault-oracle.log",
                 "treemap-oracle.log", "final.log"):
        path = base / name
        if path.is_file():
            yield f"evidence/v22/baseline-and-targeted/{path.name}", path
    for path, name in evidence_paths(base, regression):
        yield name.replace("evidence/v21/", "evidence/v22/", 1), path
    artifacts = regression / "artifacts"
    external = artifacts / "v22-external"
    for path in external.rglob("*"):
        if path.is_file() and not path.is_symlink() and (
            path.name in {"external-arm.json", "compile_commands.json", "CMakeLists.txt"}
            or path.suffix in {".elf", ".map"} or "rosys_generated" in path.parts
        ):
            yield "evidence/v22/external/" + path.relative_to(external).as_posix(), path
    for path in artifacts.glob("*.json"):
        yield f"evidence/v22/oracles/{path.name}", path
    demo = artifacts / "projects/ROSys_Integration_Test"
    for path in demo.iterdir():
        if path.is_file() and (path.suffix in DEMO_EXTENSIONS or path.name == "CMakeLists.txt"):
            yield "demo-data/ROSys_Integration_Test/" + path.name, path


def snapshot_manifests(files):
    result = {}
    for name in sorted(files):
        path = Path(name)
        if path.parts[0] != "snapshots":
            continue
        if path.name == "SHA256SUMS":
            directory = path.parent
        elif path.name.endswith(".SHA256SUMS"):
            directory = path.with_suffix("")
        else:
            continue
        # Reuse the historical scope and checksum only actual archived members.
        lines = []
        for line in files[name].read_text().splitlines():
            _, relative = line.split("  ", 1)
            reference = Path(relative)
            member = reference if reference.is_relative_to(directory) else directory / reference
            if member.as_posix() in files:
                lines.append(f"{sha(files[member.as_posix()].read_bytes())}  {member.relative_to(directory)}")
        if not lines:
            raise ValueError(f"Snapshot manifest has no archived members: {name}")
        result[name] = ("\n".join(lines) + "\n").encode()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v2-vendor", type=Path, default=ROOT / "ROSys_V2_Offline_Delivery.zip")
    parser.add_argument("--evidence", type=Path, default=ROOT / "evidence/v22")
    parser.add_argument("--regression", type=Path, default=ROOT / "evidence/v22/final")
    parser.add_argument("--output", type=Path, default=ROOT / f"{PREFIX}.zip")
    args = parser.parse_args()

    counts = json.loads((args.regression / "summary.json").read_text())["counts"]
    if counts["failed"] or counts["not-run"] or not counts["passed"]:
        raise SystemExit("完整回归通过后才能生成独立审核发布包")
    sources = source_files()
    for directory in ("docs/v22", "packages"):
        add_tree(sources, ROOT / directory, Path(directory))
    for path in (ROOT / "snapshots").glob("*.SHA256SUMS"):
        sources[path.relative_to(ROOT).as_posix()] = path
    sources = {name: path for name, path in sources.items() if allowed(name) and not path.is_symlink()}
    baseline = subprocess.check_output(["git", "archive", "--format=zip", "--prefix=v21/", V21], cwd=ROOT)
    with zipfile.ZipFile(io.BytesIO(baseline)) as archive:
        inventory, patch = revisions(archive, sources, "v21/")
    derived = {
        "evidence/v22/changes-from-v21.patch": patch.encode(),
        "evidence/v22/changed-files.json": json.dumps(inventory, ensure_ascii=False, indent=2).encode(),
    }
    with zipfile.ZipFile(args.v2_vendor) as vendor:
        for member in vendor.namelist():
            name = member.removeprefix(BASE_PREFIX)
            if name.startswith("vendor/cmsis/") or name == "vendor/perfetto/trace_processor_shell":
                derived[name] = vendor.read(member)
    files = sources | {name: path for name, path in evidence(args.evidence, args.regression) if allowed(name)}
    derived.update(snapshot_manifests(files))

    write_archive(args.output, PREFIX, files, derived)


def write_archive(output, prefix, files, derived):
    manifest = []
    with tempfile.NamedTemporaryFile(prefix=".audit-v22-", suffix=".zip", dir=output.parent, delete=False) as file:
        tmp = Path(file.name)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=5) as archive:
            for name in sorted(files.keys() | derived.keys()):
                body = derived[name] if name in derived else files[name].read_bytes()
                if name.endswith(".log"):
                    body = sanitize_log(body)
                manifest.append(f"{sha(body)}  {name}")
                info = zipfile.ZipInfo(f"{prefix}/{name}")
                executable = name == "vendor/perfetto/trace_processor_shell" or name in files and files[name].stat().st_mode & 0o111
                info.external_attr = (0o100755 if executable else 0o100644) << 16
                archive.writestr(info, body, compress_type=zipfile.ZIP_DEFLATED, compresslevel=5)
            archive.writestr(f"{prefix}/SHA256SUMS", "\n".join(manifest) + "\n")
        with zipfile.ZipFile(tmp) as archive:
            if archive.testzip() is not None:
                raise SystemExit("ZIP CRC 验证失败")
        with tmp.open("rb") as built:
            digest = hashlib.file_digest(built, "sha256").hexdigest()
        tmp.replace(output)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"{digest}  {output}")
    print(f"{len(manifest)} files, {output.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
