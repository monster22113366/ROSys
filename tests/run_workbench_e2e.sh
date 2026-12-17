#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d)
mkdir "$work/External_MCU"
cp -r tests/fixtures/cmake-external/. "$work/External_MCU/"
export ROSYS_BROWSER_EXTERNAL="$work/External_MCU"
python=${ROSYS_V2_PYTHON:-.venv/bin/python}
export PYTHONDONTWRITEBYTECODE=1
port=$($python -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
SHELL=/bin/sh ROSYS_V2_PORT="$port" ROSYS_V2_PROJECTS="$work/projects" ROSYS_V2_PYTHON="$python" \
  bash scripts/start-v23 > "$work/server.log" 2>&1 &
pid=$!
cleanup() {
  kill "$pid" 2>/dev/null || true
  wait "$pid" 2>/dev/null || true
  sed 's/token=[^ ]*/token=<redacted>/; s/令牌.*: .*/令牌: <redacted>/' "$work/server.log" | tail -28
  rm -rf "$work"
}
trap cleanup EXIT
for i in $(seq 1 240); do
  if grep -q '工作台: http://' "$work/server.log"; then break; fi
  if ! kill -0 "$pid" 2>/dev/null; then exit 1; fi
  sleep 0.1
done
url=$(grep -o 'http://[^ ]*#token=[^ ]*' "$work/server.log")
"$python" - "$work/projects/ROSys_Demo/rosys_data/analysis" <<'PY'
import json
from pathlib import Path
import sys
from rosys.profiler.bundle import build_execution_bundle
root=Path(sys.argv[1])
source=json.loads((root/"Fault/execution.json").read_bytes())
source["experiment"]="PreemptionUnknown"
for row in source["calls"]:
    if row["id"]=="qp-1":
        row.pop("preempted_us",None)
build_execution_bundle(json.dumps(source).encode(),root/"PreemptionUnknown")
PY
export ROSYS_BROWSER_GAP=1
"$python" -m tests.test_v23 --gap-fixture "$work/projects/ROSys_Demo/rosys_data/captures/Gap50"
scripts/node-env node tests/browser_workbench.mjs "$url" "$@"
"$python" -m independent_tests.mcp_stdio "$work/server.log"
