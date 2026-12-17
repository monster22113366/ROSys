#!/usr/bin/env bash
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
zip=$(realpath "$1")
python="${ROSYS_V2_PYTHON:-$repo/.venv-v2/bin/python}"
if [[ "$python" != /* ]]; then
  python="$PWD/$python"
fi
work=$(mktemp -d)
service=''
cleanup(){
  if [[ -n "$service" ]]; then
    kill "$service" 2>/dev/null || true
    wait "$service" 2>/dev/null || true
  fi
  rm -r "$work"
}
trap cleanup EXIT
unzip -tq "$zip"
unzip -q "$zip" -d "$work"
cd "$work/ROSys_V2.3_Independent_Audit"
sha256sum --quiet -c SHA256SUMS
"$python" - <<'PY_CHECK'
from pathlib import Path
entries=[line.split("  ",1)[1] for line in Path("SHA256SUMS").read_text().splitlines()]
actual={p.as_posix() for p in Path(".").rglob("*") if p.is_file()}-{"SHA256SUMS"}
assert len(entries)==len(set(entries)) and set(entries)==actual
print(f"Outer SHA-256 covers all {len(entries)} files")
PY_CHECK
while IFS= read -r checksum; do
  case "${checksum##*/}" in
    SHA256SUMS) base="${checksum%/*}" ;;
    *.SHA256SUMS) base="${checksum%.SHA256SUMS}" ;;
  esac
  (cd "$base" && sha256sum --quiet -c "$work/ROSys_V2.3_Independent_Audit/$checksum")
  printf 'Snapshot manifest verified %s\n' "$checksum"
done < <(find snapshots -name SHA256SUMS -o -name '*.SHA256SUMS' | sort)
if find . -name __pycache__ -o -name '*.pyc' | grep -q .; then
  printf 'Unexpected Python cache in archive\n' >&2
  exit 1
fi
export PYTHONDONTWRITEBYTECODE=1
"$python" -m unittest tests.test_v23
test -x vendor/perfetto/trace_processor_shell
umask 077
port=$("$python" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
ROSYS_V2_PORT="$port" ROSYS_V2_PROJECTS="$work/mock" ROSYS_V2_PYTHON="$python" bash scripts/start-v23 --new > "$work/startup.log" 2>&1 &
service=$!
"$python" - "$work/startup.log" <<'PY'
import json
from pathlib import Path
import re
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

path=Path(sys.argv[1])
for _ in range(450):
    time.sleep(.1)
    launch=re.search(r"(http://127\.0\.0\.1:[0-9]+/)#token=([A-Za-z0-9_-]+)", path.read_text())
    if not launch:
        continue
    url,token=launch.groups()
    try:
        with urlopen(url+"api/v1/health",timeout=1) as response:
            assert json.load(response)=={"ok":True,"version":"2.3.0"}
        break
    except URLError:
        continue
else:
    raise SystemExit("解压工作台未在时限内启动")

def get(path):
    with urlopen(Request(url+"api/v1/"+path,headers={"Authorization":"Bearer "+token}),timeout=5) as response:
        return json.load(response)
assert {p["name"] for p in get("projects")["projects"]}=={"ROSys_Demo","ROSys_Integration_Test"}
assert get("status")["backend"]=="mock"
assert get("analysis/Fault/profile")["cpu"]["unknown"]==14651
assert len(get("telemetry/Fault/report")["groups"])==6
print("Manifest, extracted startup, Mock registry and real APIs verified",url)
PY
