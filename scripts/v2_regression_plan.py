"""Adapt the established S06 plan to fresh artifacts and read-only dependencies."""
import json
import os
from pathlib import Path
import sys

root = Path.cwd()
out = Path(sys.argv[1])
if not out.is_relative_to(root):
    raise ValueError("回归输出应位于开发副本或解压后的交付副本内")
if any(c.isspace() or c in "'\"$\x60;&|\\<>()" for c in str(out)):
    raise ValueError("回归输出目录名请使用不含空格或 shell 元字符的路径")
art = out / "artifacts"
art.mkdir(exist_ok=True)
py = os.environ["ROSYS_V2_PYTHON"]
plan = json.loads(Path("acceptance/regression.json").read_text())
plan["name"] = "ROSys 2.3 本机离线回归"
remove = {"env-npm-ci", "build-reproducible", "o04-cross-arm", "o02-chrome-evil", "isolation-dog-test-untouched"}
steps = plan["steps"] = [x for x in plan["steps"] if x["id"] not in remove]
for step in steps:
    step["cmd"] = [arg.replace(".venv/bin/python", py).replace("evidence/S06", str(art)) for arg in step["cmd"]]
    step["needs"] = [dep for dep in step.get("needs",[]) if dep not in remove]
    if step["id"]=="py-o05":
        step["timeout"]=115
    if step["id"] in ("build-hash-1","build-hash-2"):
        step["cmd"] = ["sh","-c","sha256sum rosys/assets/*.html rosys/workbench/static/index.html rosys/workbench/static/assets/*"]
steps += [
    dict(id="build-reproducible",cmd=[py,"-c",
         "import pathlib,sys; o=pathlib.Path(sys.argv[1]); norm=lambda n:[x for x in (o/n).read_text().splitlines() if len(x.split(' ')[0])==64]; assert norm('build-hash-1.log')==norm('build-hash-2.log')",
         str(out)],needs=["build-hash-1","build-hash-2"]),
    dict(id="golden-o04-1984",cmd=[py,"-m","independent_tests.golden_perfetto",str(art/"golden-perfetto")],needs=["build-2"]),
    dict(id="locked-node-dependencies",cmd=["scripts/node-env","npm","ls","--depth=0","--json"]),
    dict(id="locked-python-dependencies",cmd=[py,"scripts/verify_locked.py"]),
    dict(id="v2-python",cmd=[py,"-m","unittest","-v","tests.test_v2"],timeout=90),
    dict(id="v2-legacy-v1",cmd=[py,"-m","independent_tests.legacy_v1"]),
    dict(id="v2-demo-generate",cmd=[py,"-m","rosys.workbench.demo",str(art/"projects")],needs=["build-2"]),
    dict(id="v2-demo-oracle",cmd=[py,"-m","independent_tests.verify_v2",str(art/"projects/ROSys_Demo")],needs=["v2-demo-generate"]),
    dict(id="v2-motion-parity",cmd=[py,"-m","independent_tests.motion_parity",str(art/"projects/ROSys_Demo")],needs=["v2-demo-generate"]),
    dict(id="v2-sdk-independent",cmd=["bash","-c",f'cc -std=c11 -O2 -Wall -Werror -DROSYS_PROF_ENABLE=1 -DROSYS_PROF_CAPACITY=4 -DROSYS_PROF_MAX_DEPTH=2 -DROSYS_PROF_PORT_HOST -Itests/prof -Ifirmware/rosys_prof independent_tests/profiler_sdk.c firmware/rosys_prof/rosys_prof.c -o "{art}/prof-sdk" && "{art}/prof-sdk"']),
    dict(id="v2-sdk-arm",cmd=["bash","scripts/verify-sdk-arm",str(art/"sdk-arm")]),
    dict(id="v2-snapshot-integrity",cmd=["sha256sum","-c","--quiet","SHA256SUMS"],cwd="snapshots/dog_test_20261203T071335Z"),
    dict(id="v21-api-lifecycle",cmd=[py,"-m","unittest","-v","tests.test_v21"],timeout=45),
    dict(id="v21-perfetto-arm",cmd=[py,"-m","independent_tests.verify_v21",str(art/"projects/ROSys_Demo"),str(art/"v21-proof")],
         needs=["v2-demo-generate"],timeout=150),
    dict(id="v21-offline-reports",cmd=["bash","tests/run_offline_v21.sh",str(art/"v21-proof"),str(art/"projects/ROSys_Demo"),str(art/"v21-offline.png")],
         needs=["v21-perfetto-arm"],timeout=120),
    dict(id="v22-analysis-lifecycle",cmd=[py,"-m","unittest","-v","tests.test_v22"],timeout=45),
    dict(id="v22-external-arm",cmd=[py,"-m","independent_tests.verify_v22",str(art/"v22-external")],timeout=120),
    dict(id="v23-data-quality",cmd=[py,"-m","unittest","-v","tests.test_v23"],timeout=45),
    dict(id="v23-package-upgrade",cmd=[py,"-m","independent_tests.verify_v23",str(art/"v23-upgrade")],timeout=150)
]
print(json.dumps(plan,ensure_ascii=False,indent=2))
