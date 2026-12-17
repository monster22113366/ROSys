"""Generate the installed system-only V1 contract using the existing encoder generator."""
import argparse
import json
from pathlib import Path
from generate import FLAGS, generate, unique, validate

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--config", type=Path, required=True)
parser.add_argument("--out", type=Path, required=True)
args = parser.parse_args()
config = json.loads(args.config.read_text(), object_pairs_hook=unique)
if any(g.get("name")!="system" for g in config.get("groups",[])):
    raise ValueError("This integration package supports the existing V1 system group")
generate(validate(config, {key: int(key=="APP_TELEMETRY_ENABLE") for key in FLAGS}), args.out)
