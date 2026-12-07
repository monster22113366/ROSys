"""Replay the frozen V1 input through the production post-processor and compare all six CSVs."""
import json
import shutil
import tempfile
from pathlib import Path

from rosys.workbench.deployment import SNAP
from rosys.workbench.pipeline import load_o01_session
from rosys.workbench.telemetry import finalize


def main():
    original = SNAP / "captures/20261202_162435_905452_static_swd3600"
    fixture = load_o01_session(SNAP / "tools/telemetry")
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / original.name
        stage.mkdir()
        for name in ("raw.bin", "schema.json", "metadata.json"):
            shutil.copyfile(original / name, stage / name)
        schema, meta = (json.loads((stage / n).read_text()) for n in ("schema.json","metadata.json"))
        meta.update(source="Measured", mode="Replay")
        finalize(stage,meta,lambda:fixture(schema,meta))
        expected = sorted((original / "data").glob("*.csv"))
        assert len(expected) == 6
        for path in expected:
            assert path.read_bytes() == (stage / "data" / path.name).read_bytes(), path.name
            print("PASS",path.name,path.stat().st_size)
        assert (stage / "report.html").is_file() and (stage.parent / (stage.name + ".zip")).is_file()


if __name__ == "__main__":
    main()
