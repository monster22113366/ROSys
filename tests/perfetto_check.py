"""Validate a Chrome JSON trace with Perfetto's own trace_processor (pinned v59.1 binary in .tools).

Usage: .venv/bin/python -m tests.perfetto_check trace.perfetto.json profile.json
Fails if any import/parse error stat is non-zero or the slice count differs from the complete calls.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = Path(os.environ.get("ROSYS_V2_PERFETTO", str(ROOT / "vendor/perfetto/trace_processor_shell")))
if not BIN.is_file() and "ROSYS_V2_PERFETTO" not in os.environ:
    BIN = ROOT / ".tools/perfetto/trace_processor_shell"


def check(trace_path, profile_path):
    from perfetto.trace_processor import TraceProcessor, TraceProcessorConfig
    if not BIN.is_file():
        raise FileNotFoundError(f"缺少 {BIN}（见 docs/OPERATIONS.md 的获取与校验步骤）")
    profile = json.loads(Path(profile_path).read_text())
    tp = TraceProcessor(trace=str(trace_path), config=TraceProcessorConfig(bin_path=str(BIN), load_timeout=30))
    try:
        errors = [dict(name=r.name, idx=r.idx, value=r.value) for r in tp.query(
            "select name, idx, value from stats where (severity = 'error' or severity = 'data_loss') and value > 0")]
        n = next(iter(tp.query("select count(*) as n from slice where dur > 0"))).n
        names = sorted({r.name for r in tp.query("select distinct name from slice where dur > 0")})
        threads = sorted({r.name for r in tp.query("select name from thread where name is not null")})
    finally:
        tp.close()
    expected = sum(1 for c in profile["calls"] if c["complete"] and c["inclusive"] > 0)
    result = dict(passed=not errors and n == expected, error_stats=errors, slices=n, expected_complete_calls=expected,
                  zones=names, threads=threads, trace_processor=str(BIN))
    return result


if __name__ == "__main__":
    r = check(sys.argv[1], sys.argv[2])
    print(json.dumps(r, ensure_ascii=False, indent=2))
    sys.exit(0 if r["passed"] else 1)
