"""Check the historical RPRF stream through the current analyzer and real trace processor."""
import json
from pathlib import Path
import sys

from rosys.profiler.bundle import build_bundle
from rosys.profiler.cli import read_zones
from tests.perfetto_check import check

out=Path(sys.argv[1])
if out.exists():
    raise FileExistsError(out)
build_bundle(Path("tests/golden/profile_stream.bin").read_bytes(),
             read_zones(Path("tests/prof/rosys_prof_zones.def")),out,"synthetic")
result=check(out/"trace.perfetto.json",out/"profile.json")
print(json.dumps(result,ensure_ascii=False,indent=2))
assert result["passed"] and result["slices"]==1984,result
