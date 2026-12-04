#!/bin/sh
# Start a throwaway workbench (mock backend, temp outputs), run the Chrome E2E, always stop the server.
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d)
python=.venv/bin/python
$python - "$work" <<'PY'
import json, sys
from pathlib import Path
work = Path(sys.argv[1]); repo = Path.cwd()
d = json.loads((repo / "configs/dog_test.workbench.json").read_text())
d["root"] = str(repo / "snapshots/dog_test_20261203T071335Z")
for k in ("chip",): d[k] = str(repo / "rosys/assets/stm32h723vg.json")
d["motion"]["robot"] = str(repo / "rosys/assets/robots/dog_test_8dof.json")
d["profiler"]["zones"] = str(repo / "tests/prof/rosys_prof_zones.def")
d["outputs"] = {k: str(work / "data" / k) for k in ("captures", "memory_reports", "analysis")}
(work / "project.json").write_text(json.dumps(d))
PY
port=$($python -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
SHELL=/bin/sh $python -m rosys workbench serve --project "$work/project.json" --port "$port" > "$work/server.log" 2>&1 &
pid=$!
rc=1
cleanup() { kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null || true; rm -rf "$work"; exit "$rc"; }
trap cleanup EXIT
for i in $(seq 1 100); do grep -q 'http://' "$work/server.log" && break; sleep 0.1; done
url=$(grep -o 'http://[^ ]*#token=[^ ]*' "$work/server.log")
rc=0
scripts/node-env node tests/browser_workbench.mjs "$url" "$@" || rc=$?
echo "--- server log (tokens redacted) ---"; sed 's/token=[^ ]*/token=<redacted>/; s/令牌.*: .*/令牌: <redacted>/' "$work/server.log" | tail -5
