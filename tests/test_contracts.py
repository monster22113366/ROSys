"""S06 cross-module data-contract tests: each module's output is consumable by the next."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from rosys.contract import load_contract, validate
from rosys.memory import analyze, read_report
from rosys.motion.capture import read_capture
from rosys.motion.trace import build_trace
from rosys.profiler.bundle import build_bundle
from rosys.profiler.cli import read_zones
from rosys.workbench.profile import load_profile
from rosys.workbench.server import _o02_config_file

REPO = Path(__file__).resolve().parents[1]
SNAP = REPO / "snapshots/dog_test_20261203T071335Z"


class Contracts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_o05_profile_drives_o02_identically_to_cli_config(self):
        from tests.test_workbench import make_profile
        prof = load_profile(make_profile(self.dir))
        with _o02_config_file(prof) as config:
            via_profile = analyze(config)
        via_config = analyze(REPO / "configs/dog_test.snapshot.json")
        for key in ("regions", "sections", "modules", "identity"):
            self.assertEqual(via_profile[key], via_config[key], key)
        self.assertEqual(validate(load_contract("memory"), json.loads(json.dumps(via_profile))), [])

    def test_o01_archives_feed_o03_for_every_snapshot_capture(self):
        caps = sorted(p.parent for p in (SNAP / "captures").glob("*/schema.json"))
        self.assertGreaterEqual(len(caps), 4)
        for cap in caps:
            data = read_capture(cap)
            self.assertIn("legs", data["groups"])
            doc = build_trace(cap, max_frames=500)
            self.assertEqual(doc["capture"]["schema_fingerprint"], data["schema"]["fingerprint"])
            self.assertEqual(doc["counts"]["measured_q"], 0, cap.name)      # all historical captures are unzeroed

    def test_o04_clock_sync_maps_to_o01_time_axis(self):
        stream = (REPO / "tests/golden/profile_stream.bin").read_bytes()
        out = build_bundle(stream, read_zones(REPO / "tests/prof/rosys_prof_zones.def"), self.dir / "p", "host-simulated")
        p = json.loads((out / "profile.json").read_text())
        sync = p["clock_sync"]
        self.assertGreaterEqual(sync["points"], 2)
        self.assertAlmostEqual(sync["rate_ratio"], 1.0, places=6)      # scenario: 2000 µs per 200000 cycles @ 100 MHz

    def test_motion_and_profile_reports_open_in_workbench_store(self):
        from tests.test_workbench import make_profile
        from rosys.workbench.store import Store
        prof = load_profile(make_profile(self.dir))
        shutil.copytree(REPO / "tests/golden/profile_report", prof.output("analysis") / "prof1")
        names = {(e["kind"], e["name"]) for e in Store(prof).list()}
        self.assertIn(("analysis", "prof1"), names)


if __name__ == "__main__":
    unittest.main()
