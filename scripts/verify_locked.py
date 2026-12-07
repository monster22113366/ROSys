"""Check the local Python runtime against the already pinned lock."""
import importlib.metadata
import re
from pathlib import Path

rows = re.findall(r"^([a-zA-Z0-9_.-]+)==([^\s]+)",Path("requirements.lock").read_text(),re.M)
for name, expected in rows:
    actual=importlib.metadata.version(name)
    if actual!=expected:
        raise SystemExit(f"{name}: {actual} != {expected}")
print(f"PASS {len(rows)} versions match requirements.lock")
