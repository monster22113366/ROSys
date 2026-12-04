"""Real-build acceptance (A30). Run from the repository root:

    .venv/bin/python -m tests.verify_real CONFIG [--out evidence.json]

The production API (pyelftools + rosys MAP parser + accounting) is compared with
an oracle that shares none of that code: GNU binutils readelf/objdump/nm/size for
ELF facts, the linker script's MEMORY block for declarations and byte bitmaps for
accounting. Exit code 0 only when every comparison agrees.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from rosys.adapters.project import load_inputs
from rosys.memory import analyze
from .independent import compare_with_production


def verify(config):
    ctx = load_inputs(config)
    if "ld" not in ctx["paths"]:
        raise ValueError("独立核验需要工程配置中的 ld（链接脚本）")
    report = analyze(config)
    problems, oracle = compare_with_production(report, ctx["paths"]["elf"], ctx["data"]["map"].decode(errors="replace"),
                                               ctx["data"]["ld"].decode(errors="replace"), json.loads(ctx["data"]["chip"]))
    return dict(mode="production API vs independent oracle (binutils + linker script + byte bitmaps)",
                passed=not problems, problems=problems,
                inputs={k: dict(path=v["path"], sha256=v["sha256"]) for k, v in ctx["inputs"].items()},
                complete=report["complete"], identity=report["identity"],
                regions={r["name"]: {k: r[k] for k in ("capacity", "capacity_status", "declared", "allocated",
                                                        "occupied", "reserved", "unallocated")} for r in report["regions"]},
                oracle=oracle, feasible_partitions=report["feasibility"].get("feasible"),
                sections=[{k: s[k] for k in ("name", "vma", "lma", "size")} for s in report["sections"]
                          if s["alloc"] and s["size"]],
                map_counts={k: len(v) for k, v in report["map"].items() if isinstance(v, list)},
                diagnostics=report["diagnostics"],
                report_sha256=hashlib.sha256(json.dumps(report["regions"], sort_keys=True).encode()).hexdigest())


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("config")
    p.add_argument("--out")
    args = p.parse_args()
    result = verify(args.config)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text)
    print(text)
    sys.exit(0 if result["passed"] else 1)
