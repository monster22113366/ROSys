#!/usr/bin/env python3
"""Run acceptance steps and keep evidence: command, exit code, duration, output, input fingerprints.

Usage: .venv/bin/python scripts/evidence.py PLAN.json OUTDIR
PLAN: {"name": "...", "steps": [{"id": "...", "cmd": [...], "cwd": ".", "timeout": 600,
        "expect": 0, "fingerprint": ["path", ...], "env": {...}}]}
A step whose dependency failed is recorded as "not-run" (never as passed).
"""
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sha256(path):
    p = ROOT / path
    if p.is_file():
        return hashlib.sha256(p.read_bytes()).hexdigest()
    return None


def main(plan_path, outdir):
    plan = json.loads(Path(plan_path).read_text())
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    results, status = [], {}
    for step in plan["steps"]:
        sid = step["id"]
        deps = step.get("needs", [])
        if any(status.get(d) != "passed" for d in deps):
            status[sid] = "not-run"
            results.append(dict(id=sid, status="not-run", reason=f"依赖未通过: {deps}", cmd=step["cmd"]))
            print(f"[not-run] {sid}")
            continue
        env = dict(os.environ, **step.get("env", {}))
        started = time.monotonic()
        try:
            p = subprocess.run(step["cmd"], cwd=ROOT / step.get("cwd", "."), capture_output=True, text=True,
                               timeout=step.get("timeout", 900), env=env)
            code, stdout, stderr = p.returncode, p.stdout, p.stderr
        except subprocess.TimeoutExpired as exc:
            code, stdout, stderr = "timeout", exc.stdout or "", exc.stderr or ""
            stdout = stdout.decode() if isinstance(stdout, bytes) else stdout
            stderr = stderr.decode() if isinstance(stderr, bytes) else stderr
        elapsed = round(time.monotonic() - started, 2)
        ok = code == step.get("expect", 0)
        status[sid] = "passed" if ok else "failed"
        log = out / f"{sid}.log"
        log.write_text(f"$ {' '.join(step['cmd'])}\n# cwd={step.get('cwd', '.')} exit={code} seconds={elapsed}\n"
                       f"--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}")
        results.append(dict(id=sid, status=status[sid], exit=code, seconds=elapsed, cmd=step["cmd"],
                            log=str(log.relative_to(ROOT)) if log.is_relative_to(ROOT) else str(log),
                            fingerprints={f: sha256(f) for f in step.get("fingerprint", [])},
                            tail=(stdout.strip().splitlines() or [""])[-1][:300]))
        print(f"[{status[sid]}] {sid} exit={code} {elapsed}s")
    summary = dict(name=plan["name"], finished=datetime.now(timezone.utc).isoformat(),
                   host=dict(python=sys.version.split()[0], platform=sys.platform),
                   counts={k: sum(1 for r in results if r["status"] == k) for k in ("passed", "failed", "not-run")},
                   steps=results)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps(summary["counts"], ensure_ascii=False))
    return 0 if summary["counts"]["failed"] == 0 and summary["counts"]["not-run"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
