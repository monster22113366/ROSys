"""Publish full link logs and artifacts from a disposable fixture."""
import json
import shutil
import sys
from pathlib import Path

from rosys.workbench.deployment import TEMPLATE, apply, build, plan, rollback

out=Path(sys.argv[1]).resolve()
shutil.copytree(TEMPLATE,out)
original=(out/"CMakeLists.txt").read_bytes()
preview,_=plan(out)
first=apply(out,preview["id"])
second,_=plan(out)
repeat=apply(out,second["id"])
enabled=build(out)
disabled=build(out,"build/disabled",False)
restored=rollback(out)
assert first["changed"] and not repeat["changed"] and enabled["ok"] and disabled["ok"] and restored["changed"]
assert (out/"CMakeLists.txt").read_bytes()==original
payload=dict(preview=preview,first=first,repeat=repeat,enabled=enabled,disabled=disabled,rollback=restored)
(out/"verification.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2))
print(json.dumps(payload,ensure_ascii=False,indent=2))
