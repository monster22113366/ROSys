"""Build a relocatable V2 ZIP with source, templates, pinned dependencies and evidence."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

ROOT = Path.cwd().resolve()
PREFIX = "ROSys_V2_Offline_Delivery"
EXCLUDED_DIRS = {"__pycache__", ".git", "node_modules", ".npm-v2-cache"}


def add_tree(files, base, dest):
    for path in sorted(base.rglob("*")):
        rel = path.relative_to(base)
        if path.is_file() and not path.is_symlink() and not EXCLUDED_DIRS.intersection(rel.parts):
            files[(dest / rel).as_posix()] = path


def source_files():
    tracked = subprocess.check_output(["git","ls-files","-z"]).decode().split("\0")
    files = {name: ROOT / name for name in tracked if name and (ROOT / name).is_file()}
    for name in ("frontend/src", "frontend/tests", "rosys", "firmware", "integration", "tests",
                 "independent_tests", "scripts", "docs/v2"):
        add_tree(files, ROOT / name, Path(name))
    for name in sorted((ROOT/"snapshots").iterdir()):
        if name.is_dir():
            add_tree(files,name,Path("snapshots")/name.name)
    return files


def evidence(files, suite):
    target = Path("evidence/v2")
    base = ROOT / target
    reserved = ("baseline.txt", "baseline-isolated.log", "demo-oracle.json", "sdk-arm.log", "motion-parity.log",
                "npm-ci-offline.log", "wheels.log", "deployment.log", "startup-check.log", "ROSys.before",
                "ROSys.after", "dog_test.before", "dog_test.after", "acceptance-final-run.log", "delivery-smoke.log")
    for name in reserved:
        if (base/name).is_file():
            files[(target/name).as_posix()] = base/name
    for path in sorted(suite.iterdir()):
        if path.is_file() and path.suffix in {".json",".log"}:
            files[(target/"regression"/path.name).as_posix()] = path
    for pattern in ("*.png","verify_real.json","o03_verify.json"):
        for path in sorted((suite/"artifacts").glob(pattern)):
            if path.is_file():
                files[(target/"screens-and-oracles"/path.name).as_posix()] = path
    proof = base / "deployment-proof"
    for path in sorted(proof.rglob("*")):
        if path.is_file() and (path.name=="verification.json" or path.suffix in (".elf",".map") or "rosys_generated" in path.parts):
            files[(target/"deployment"/path.relative_to(proof)).as_posix()] = path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite",type=Path,required=True)
    parser.add_argument("--wheels",type=Path,required=True)
    parser.add_argument("--npm-cache",type=Path,required=True)
    parser.add_argument("--cmsis",type=Path,required=True)
    parser.add_argument("--cmsis-license",type=Path,required=True)
    parser.add_argument("--perfetto",type=Path,required=True)
    parser.add_argument("--output",type=Path,default=ROOT / (PREFIX + ".zip"))
    args=parser.parse_args()
    files=source_files()
    evidence(files,args.suite)
    add_tree(files,args.wheels,Path("vendor/wheels"))
    add_tree(files,args.npm_cache / "_cacache/content-v2",Path("vendor/npm-cache/_cacache/content-v2"))
    add_tree(files,args.cmsis,Path("vendor/cmsis"))
    files["vendor/cmsis/LICENSE.txt"]=args.cmsis_license
    files["vendor/perfetto/trace_processor_shell"]=args.perfetto
    manifest=[]
    fd,tmp=tempfile.mkstemp(prefix=".rosys-delivery-",suffix=".zip",dir=args.output.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=5) as archive:
            for name,path in sorted(files.items()):
                with path.open("rb") as file:
                    digest=hashlib.file_digest(file,"sha256").hexdigest()
                manifest.append(f"{digest}  {name}")
                archive.write(path, f"{PREFIX}/{name}")
            archive.writestr(f"{PREFIX}/SHA256SUMS","\n".join(manifest)+"\n")
        Path(tmp).replace(args.output)
    finally:
        Path(tmp).unlink(missing_ok=True)
    with args.output.open("rb") as file:
        print(f"{hashlib.file_digest(file,'sha256').hexdigest()}  {args.output.name}")
    print(f"{len(files)} files, {args.output.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
