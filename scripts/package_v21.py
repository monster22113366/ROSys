"""Build the ROSys V2.1 independent audit ZIP from reviewed source and evidence."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import re
import tempfile
import zipfile

from package_v2 import ROOT, source_files

PREFIX="ROSys_V2.1_Independent_Audit"
BASE_PREFIX="ROSys_V2_Offline_Delivery/"
GENERATED=("rosys/assets/motion.html","rosys/assets/trace.html","rosys/assets/report.html",
           "rosys/assets/telemetry.html","rosys/workbench/static/")
DEMO_EXTENSIONS={".bin",".csv",".elf",".h",".c",".cpp",".html",".json",".ld",".map",".md",".perfto",".txt"}


def sha(body):
    return hashlib.sha256(body).hexdigest()


def revisions(base,sources,base_prefix=BASE_PREFIX):
    before={name[len(base_prefix):] for name in base.namelist() if name.startswith(base_prefix) and name[len(base_prefix):].split("/")[0] not in
            {"evidence","vendor","snapshots","SHA256SUMS","demo-data"} and not name.endswith("/")}
    after={name for name in sources if not name.startswith("snapshots/")}
    inventory=[]
    patch=[]
    for name in sorted(before|after):
        old=base.read(base_prefix+name) if name in before else b""
        new=sources[name].read_bytes() if name in after else b""
        if old==new and ((name in before)==(name in after)):
            continue
        status="modified" if name in before and name in after else "added" if name in after else "deleted"
        generated=name.startswith(GENERATED)
        inventory.append(dict(path=name,status=status,kind="built" if generated else "source/document",
                              baseline_sha256=sha(old) if name in before else None,
                              delivery_sha256=sha(new) if name in after else None))
        if generated or any(b"\0" in body for body in (old,new)):
            continue
        try:
            old_lines=old.decode().splitlines(keepends=True)
            new_lines=new.decode().splitlines(keepends=True)
        except UnicodeDecodeError:
            continue
        edits=list(difflib.unified_diff(old_lines,new_lines,"a/"+name if name in before else "/dev/null",
                                       "b/"+name if name in after else "/dev/null"))
        patch.extend(line if line.endswith("\n") else line+"\n\\ No newline at end of file\n" for line in edits)
    return inventory,"".join(patch)


def evidence_paths(base,suite):
    baseline_files=("baseline-sha256.txt","status-before.txt","status-current.txt","existing-data.txt",
                    "dog-test-before.txt","dog-test-now.txt","repro-before.log","repro-iframe.log","baseline-memory.png",
                    "release-current.log","delivery-smoke.log")
    for name in baseline_files:
        path=base/name
        if path.is_file():
            yield path,"evidence/v21/"+path.name
    for path in suite.glob("*"):
        if path.is_file() and path.suffix in {".json",".log"}:
            yield path,"evidence/v21/regression/"+path.name
    artifacts=suite/"artifacts"
    for path in artifacts.glob("*.png"):
        yield path,"evidence/v21/regression/screens/"+path.name
    proof=artifacts/"v21-proof"
    for path in proof.iterdir():
        if path.is_file():
            yield path,"evidence/v21/verification/"+path.name
    for path in (proof/"ARM_Isolated"/"build").rglob("*"):
        if path.is_file() and (path.suffix in {".elf",".map"} or "rosys_generated" in path.parts):
            yield path,"evidence/v21/verification/ARM/"+path.relative_to(proof/"ARM_Isolated"/"build").as_posix()
    demo=artifacts/"projects/ROSys_Demo"
    for path in demo.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        rel=path.relative_to(demo)
        if rel.parts[0]=="build" and path.suffix not in {".elf",".map"} and path.name!="compile_commands.json":
            continue
        if path.suffix not in DEMO_EXTENSIONS and path.name!="CMakeLists.txt":
            continue
        yield path,"demo-data/ROSys_Demo/"+rel.as_posix()


def sanitize_log(blob):
    data=blob.decode(encoding="utf-8")
    data=re.sub(r"(#token=)[A-Za-z0-9_-]{24,}",r"\1<redacted>",data)
    data=re.sub(r"(?m)(^AI/MCP[^\n]*?:\s*)[A-Za-z0-9_-]{24,}",r"\1<redacted>",data)
    return data.encode()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline",type=Path,default=ROOT/"ROSys_V2_Offline_Delivery.zip")
    parser.add_argument("--evidence",type=Path,default=ROOT/"evidence/v21")
    parser.add_argument("--regression",type=Path,default=ROOT/"evidence/v21/release-current")
    parser.add_argument("--output",type=Path,default=ROOT/(PREFIX+".zip"))
    args=parser.parse_args()
    sources=source_files()
    for path in (ROOT/"docs/v21").glob("*.md"):
        sources[path.relative_to(ROOT).as_posix()]=path
    summary=args.regression/"summary.json"
    if not summary.is_file():
        raise SystemExit("缺少完整回归结果")
    counts=json.loads(summary.read_text())["counts"]
    if counts["failed"] or counts["not-run"]:
        raise SystemExit("独立审核发布包要求完整回归通过")
    files=sources|dict((name,path) for path,name in evidence_paths(args.evidence,args.regression))
    manifest=[]
    with zipfile.ZipFile(args.baseline) as base:
        inventory,patch=revisions(base,sources)
        derived={"evidence/v21/changes-from-v2.patch":patch.encode(),
                 "evidence/v21/changed-files.json":json.dumps(inventory,ensure_ascii=False,indent=2).encode()}
        for name in base.namelist():
            rel=name.removeprefix(BASE_PREFIX)
            if rel.startswith("vendor/cmsis/") or rel=="vendor/perfetto/trace_processor_shell":
                derived[rel]=base.read(name)
        with tempfile.NamedTemporaryFile(prefix=".audit-",suffix=".zip",dir=args.output.parent,delete=False) as tmp:
            with zipfile.ZipFile(tmp.name,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=5) as archive:
                for name in sorted(files.keys()|derived.keys()):
                    if name in derived:
                        body=derived[name]
                    else:
                        body=files[name].read_bytes()
                        if name.endswith(".log"):
                            body=sanitize_log(body)
                    manifest.append(sha(body)+"  "+name)
                    info=zipfile.ZipInfo(PREFIX+"/"+name)
                    executable=name=="vendor/perfetto/trace_processor_shell" or (name in files and files[name].stat().st_mode&0o111)
                    info.external_attr=(0o100755 if executable else 0o100644)<<16
                    archive.writestr(info,body,compress_type=zipfile.ZIP_DEFLATED,compresslevel=5)
                archive.writestr(PREFIX+"/SHA256SUMS","\n".join(manifest)+"\n")
            Path(tmp.name).replace(args.output)
    with args.output.open("rb") as file:
        print(hashlib.file_digest(file,"sha256").hexdigest(),args.output)
    print(len(manifest),"files",args.output.stat().st_size,"bytes")


if __name__=="__main__":
    main()
