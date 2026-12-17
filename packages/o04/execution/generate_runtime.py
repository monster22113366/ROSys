"""Generate the minimal compile/link-only O04 consumer integration probe."""
import json
import re
import sys
from pathlib import Path


def generate(config, out):
    doc = json.loads(config.read_text())
    if doc.get("model") != "rosys.execution.integration/1" or not isinstance(doc.get("zones"), list):
        raise ValueError("Invalid O04 integration configuration")
    zones = doc["zones"]
    if (not zones or len(zones) > 256 or any(not isinstance(x, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", x) for x in zones)
            or len(set(zones)) != len(zones)):
        raise ValueError("Invalid or duplicate O04 zones")
    out.mkdir(parents=True, exist_ok=True)
    enum = ", ".join("ROSYS_EXECUTION_ZONE_" + x.upper() for x in zones)
    (out / "rosys_execution_generated.h").write_text(
        f"#pragma once\n#include <stdint.h>\nenum {{ {enum} }};\nvoid rosys_execution_probe(uint32_t zone);\n")
    (out / "rosys_execution_generated.c").write_text(
        '#include "rosys_execution_generated.h"\n'
        'static volatile uint32_t last_zone;\n'
        'void rosys_execution_probe(uint32_t zone) { last_zone = zone; }\n')


if __name__ == "__main__":
    generate(Path(sys.argv[1]), Path(sys.argv[2]))
