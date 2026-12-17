"""Package actual V2.3 source, V2.2-relative changes and independently checked evidence."""
import argparse
import json
from pathlib import Path
import zipfile

from package_v2 import ROOT, add_tree, source_files
from package_v21 import revisions
from package_v22 import allowed, evidence as previous_evidence, snapshot_manifests, write_archive

PREFIX="ROSys_V2.3_Independent_Audit"
V22_PREFIX="ROSys_V2.2_Independent_Audit/"


def evidence(root,suite):
    for name, path in previous_evidence(root,suite):
        yield name.replace("evidence/v22/", "evidence/v23/", 1), path
    for name in ("baseline-status.txt","g6-integrity.log","g6-deploy-before.json","g6-package-before.log",
                 "g6-profiler-before.log","g6-preemption-after.md","g6-cmake-before.json","g6-cmake-before.log","g6-gap-before.log","g6-browser-before.log","g6-stale-before.png"):
        path=root/name
        if path.is_file():
            yield "evidence/v23/g6-original/"+name,path
    upgrade=suite/"artifacts/v23-upgrade"
    for path in upgrade.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        rel=path.relative_to(upgrade)
        if (path.name in {"upgrade.json","compile_commands.json","CMakeLists.txt"} or path.suffix in {".elf",".map"}
                or "rosys_generated" in rel.parts or rel.parts[0] in {"same-set","added","removed","renamed","combined"}):
            yield "evidence/v23/upgrade/"+rel.as_posix(),path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline",type=Path,default=ROOT/"ROSys_V2.2_Independent_Audit.zip")
    parser.add_argument("--regression",type=Path,default=ROOT/"evidence/v23/release")
    parser.add_argument("--output",type=Path,default=ROOT/(PREFIX+".zip"))
    args=parser.parse_args()
    counts=json.loads((args.regression/"summary.json").read_text())["counts"]
    if counts["failed"] or counts["not-run"] or not counts["passed"]:
        raise SystemExit("完整回归通过后才能生成 V2.3 独立审核包")
    files=source_files()
    for directory in ("docs/v22","docs/v23","packages"):
        add_tree(files,ROOT/directory,Path(directory))
    for path in (ROOT/"snapshots").glob("*.SHA256SUMS"):
        files[path.relative_to(ROOT).as_posix()]=path
    sources={name:path for name,path in files.items() if allowed(name) and not path.is_symlink()}
    with zipfile.ZipFile(args.baseline) as baseline:
        inventory,diff=revisions(baseline,sources,V22_PREFIX)
        derived={"evidence/v23/changed-files.json":json.dumps(inventory,ensure_ascii=False,indent=2).encode(),
                 "evidence/v23/changes-from-v22.patch":diff.encode()}
        for member in baseline.namelist():
            name=member.removeprefix(V22_PREFIX)
            if name.startswith("vendor/cmsis/") or name=="vendor/perfetto/trace_processor_shell":
                derived[name]=baseline.read(member)
    files=sources | {name:path for name,path in evidence(ROOT/"evidence/v23",args.regression) if allowed(name)}
    derived.update(snapshot_manifests(files))
    write_archive(args.output,PREFIX,files,derived)


if __name__=="__main__":
    main()
