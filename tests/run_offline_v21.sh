#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
proof=$(realpath "$1")
demo=$(realpath "$2")
python="${ROSYS_V2_PYTHON:-$PWD/.venv-v2/bin/python}"
work=$(mktemp -d)
trap 'rm -r "$work"' EXIT
"$python" - "$proof" "$work" <<'PY'
import hashlib
import json
from pathlib import Path
import sys
import zipfile

src,dst=map(Path,sys.argv[1:])
for archive,extracted,variant in (("captures__Fault.zip","Fault-telemetry","Fault"),
                                   ("memory_reports__Normal.zip","Normal-memory","Normal"),
                                   ("analysis__Fault.zip","Fault-analysis","Fault")):
    with zipfile.ZipFile(src/archive) as z:
        assert z.testzip() is None
        manifest=json.loads(z.read("MANIFEST.json"))
        assert manifest["name"]==variant
        assert {variant+"/"+p for p in manifest["files"]}|{"MANIFEST.json"}==set(z.namelist())
        target=dst/extracted
        target.mkdir()
        for name,digest in manifest["files"].items():
            assert not Path(name).is_absolute() and ".." not in Path(name).parts
            body=z.read(variant+"/"+name)
            assert hashlib.sha256(body).hexdigest()==digest
            file=target/name
            file.parent.mkdir(parents=True,exist_ok=True)
            file.write_bytes(body)
        print(archive,len(manifest["files"]),"verified")
PY
cp "$demo/rosys_data/analysis/Stress/profile.json" "$work/stress-profile.json"
cp "$demo/rosys_data/analysis/Normal/report.html" "$work/Normal-analysis.html"
cp "$demo/rosys_data/captures/Normal/report.html" "$work/Normal-telemetry.html"
scripts/node-env node tests/browser_offline_v21.mjs "$work" "$work/stress-profile.json" "${3:-}"
