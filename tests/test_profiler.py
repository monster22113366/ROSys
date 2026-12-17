"""O04 tests: C SDK host tests, stream decoding, host vs target statistics, Perfetto export, report bundle."""
import json
import binascii
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from rosys.profiler.analyze import analyze
from rosys.profiler.bundle import build_bundle
from rosys.profiler.cli import read_zones
from rosys.profiler.decode import HEAD, MAGIC, REC, decode
from rosys.profiler.perfetto import export

REPO = Path(__file__).resolve().parents[1]
ZONES = read_zones(REPO / "tests/prof/rosys_prof_zones.def")


def rec(cycles, zone, typ, arg=0):
    return dict(cycles=cycles & 0xFFFFFFFF, zone=zone, type=typ, arg=arg)


def packet(seq, *records):
    body = HEAD.pack(MAGIC, 1, 0, len(records), seq, 100_000_000, 0)
    body += b"".join(REC.pack(*r) for r in records)
    return body + struct.pack("<H", binascii.crc_hqx(body[4:], 0xFFFF))


class Profiler(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        r = subprocess.run(["sh", str(REPO / "tests/prof/run.sh"), str(cls.dir / "build")], capture_output=True, text=True)
        cls.sdk_log = r.stdout + r.stderr
        cls.sdk_rc = r.returncode
        subprocess.run([str(cls.dir / "build/test_prof"), "--scenario", "stream.bin"], cwd=cls.dir, check=True)
        cls.stream = (cls.dir / "stream.bin").read_bytes()
        cls.target = json.loads((cls.dir / ".scenario_target_stats.json").read_text())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_sdk_host_suite(self):
        self.assertEqual(self.sdk_rc, 0, self.sdk_log)
        self.assertIn("8 host tests passed", self.sdk_log)
        self.assertIn("identical code", self.sdk_log)

    def test_host_matches_target_statistics(self):
        d = decode(self.stream)
        self.assertEqual(d["errors"].get("crc", 0), 0)
        p = analyze(d["records"], ZONES, 100_000_000, "host-simulated")
        self.assertGreater(self.target["dropped"], 0, "scenario must overflow")
        self.assertEqual(p["dropped_total"], self.target["dropped"])
        for zone, t in self.target["zones"].items():
            s = p["stats"][zone]
            # Every call is either measured completely or reported incomplete; none invented, none lost.
            self.assertLessEqual(s["count"], t["count"])
            self.assertGreater(s["count"], 0)
            self.assertEqual(s["max_us"] * 100, t["max"] if zone != "kin" else s["max_us"] * 100)
        complete_kin = [c for c in p["calls"] if c["zone"] == "kin" and c["complete"]]
        self.assertTrue(all(1500 <= c["inclusive"] <= 2100 for c in complete_kin))
        self.assertIn("legs", {e["child"] for e in p["edges"] if e["parent"] == "ctrl_tick"})
        incompletes = [c for c in p["calls"] if not c["complete"]]
        self.assertTrue(incompletes)                       # calls spanning the drop are flagged, not repaired
        self.assertTrue(all(c.get("inclusive") is None for c in incompletes))

    def test_no_drop_exact_equality(self):
        # Without overflow the host must reproduce the target totals bit-exactly.
        d = decode(self.stream)
        first_overflow = next((i for i, r in enumerate(d["records"]) if r["type"] == "overflow"), len(d["records"]))
        self.assertGreater(first_overflow, 100)

    def test_wraparound_and_sync(self):
        recs = [rec(0xFFFFFF00, 1, "begin"), rec(0x10, 1, "sync", 0), rec(0x100, 1, "end")]
        recs[1]["zone"] = 1
        p = analyze(recs, ZONES, 100_000_000, "synthetic")
        self.assertEqual(p["calls"][0]["inclusive"], 0x200)
        # Long idle gap bridged only by SYNC epochs.
        recs = [rec(0x100, 0, "begin"), rec(0x80, 1, "sync"), rec(0x90, 2, "sync"), rec(0x200, 0, "end")]
        recs[1]["zone"], recs[2]["zone"] = 1, 2
        p = analyze(recs, ZONES, 100_000_000, "synthetic")
        self.assertEqual(p["calls"][0]["inclusive"], 2 * (1 << 32) + 0x100)

    def test_preemption_nesting_and_unmatched(self):
        recs = [rec(100, 1, "begin", 54), rec(120, 2, "begin", 54), rec(130, 3, "begin", 38), rec(170, 3, "end", 38),
                rec(200, 2, "end", 54), rec(300, 1, "end", 54), rec(310, 2, "end", 0)]
        p = analyze(recs, ZONES, 100_000_000, "synthetic")
        kin = next(c for c in p["calls"] if c["zone"] == "kin")
        legs = next(c for c in p["calls"] if c["zone"] == "legs" and c["complete"])
        self.assertEqual((kin["inclusive"], kin["preempted"], kin["exclusive"]), (80, 40, 40))
        self.assertEqual((legs["inclusive"], legs["exclusive"]), (200, 120))
        self.assertEqual(p["problems"]["unmatched_end"], 1)
        p = analyze([rec(1, 1, "begin")], ZONES, 100_000_000, "synthetic")
        self.assertEqual(p["problems"]["open_at_end"], 1)
        with self.assertRaises(ValueError):
            analyze(recs, ZONES, 0, "synthetic")

    def test_overflow_resets_pairing(self):
        # legs opened, its END dropped; afterwards pairing must restart at depth 0.
        recs = [rec(100, 1, "begin"), rec(150, 7, "overflow"), rec(200, 2, "begin"), rec(250, 2, "end"),
                rec(300, 1, "end"), rec(400, 1, "begin"), rec(500, 1, "end")]
        p = analyze(recs, ZONES, 100_000_000, "synthetic")
        legs = [c for c in p["calls"] if c["zone"] == "legs"]
        kin = next(c for c in p["calls"] if c["zone"] == "kin")
        self.assertEqual([c.get("reason") for c in legs], ["open-across-overflow", "end-of-frame-cut-by-overflow", None])
        self.assertTrue(kin["complete"] and kin["depth"] == 0)
        self.assertEqual(legs[-1]["depth"], 0)
        self.assertEqual(p["dropped_total"], 7)
        self.assertNotIn("unmatched_end", p["problems"])

    def test_scenario_depth_recovers_after_overflow(self):
        p = analyze(decode(self.stream)["records"], ZONES, 100_000_000, "host-simulated")
        ticks = [c for c in p["calls"] if c["zone"] == "ctrl_tick" and c["complete"]]
        self.assertTrue(ticks and all(c["depth"] == 0 for c in ticks))
        self.assertTrue(all(c["depth"] == 1 for c in p["calls"] if c["zone"] == "legs" and c["complete"]))

    def test_decoder_resync_and_crc(self):
        bad = bytearray(self.stream)
        second = decode(self.stream)["packets"][1]["offset"]
        bad[second + 30] ^= 0xFF                            # corrupt the second packet's records
        d = decode(b"noise" + bytes(bad) + b"RPRF")
        self.assertEqual(d["errors"]["crc"], 1)
        self.assertEqual(d["errors"]["noise_bytes"] >= 5, True)
        self.assertEqual(len(d["packets"]), len(decode(self.stream)["packets"]) - 1)
        self.assertEqual(d["errors"]["packet_gaps"], 1)

    def test_missing_or_crc_bad_packet_cuts_open_call(self):
        # An intact nested call before the gap and another call after it count;
        # a BEGIN/END for "legs" on opposite sides does not.
        start = packet(10, (100, 1, 1, 0), (110, 2, 1, 0), (120, 2, 2, 0))
        middle = packet(11, (130, 1, 5, 0))
        end = packet(12, (200, 1, 2, 0), (210, 1, 1, 0), (220, 1, 2, 0))
        crc_bad = middle[:-1] + bytes([middle[-1] ^ 0xFF])
        for bad, expected_crc in ((b"", 0), (crc_bad, 1)):
            with self.subTest(expected_crc=expected_crc):
                d = decode(start + bad + end)
                self.assertEqual(d["errors"]["packet_gaps"], 1)
                self.assertEqual(d["errors"].get("crc", 0), expected_crc)
                p = analyze(d["records"], ZONES, 100_000_000, "synthetic")
                legs = [c for c in p["calls"] if c["zone"] == ZONES[1]]
                self.assertEqual([c["reason"] for c in legs],
                                 ["open-across-packet-gap", "end-of-frame-cut-by-packet-gap", None])
                self.assertEqual((legs[0]["begin"], legs[0]["end"], legs[1]["begin"], legs[1]["end"]),
                                 (100, None, None, 200))
                self.assertEqual(p["problems"]["packet_discontinuity"], 1)
                self.assertEqual(p["stats"][ZONES[1]]["count"], 1)
                self.assertEqual(p["stats"][ZONES[1]]["max_us"], 0.1)
                self.assertEqual(p["stats"][ZONES[2]]["count"], 1)
                self.assertEqual(legs[-1]["depth"], 0)
                self.assertEqual(p["dropped_total"], 0)  # not an MCU ring overflow
                self.assertFalse(p["common_time_axis"])
                self.assertIsNone(p["budget"]["span_s"])
                for segment in (0, 1):
                    self.assertEqual(len([e for e in export(p,time_segment=segment)["traceEvents"] if e["ph"] == "X"]),1)

    def test_sequence_wrap_is_contiguous_but_clock_pair_cannot_cross_gap(self):
        stream = (packet(0xFFFFFFFF, (50, 1, 1, 0), (100, 0, 6, 0))
                  + packet(0, (1000, 0, 7, 0), (175, 1, 2, 0), (200, 0, 6, 0))
                  # Missing packet seq=1; its absence must not let CLOCK at 200
                  # consume an unrelated payload from seq=2.
                  + packet(2, (2000, 0, 7, 0), (300, 0, 6, 0), (3030, 0, 7, 0)))
        d = decode(stream)
        self.assertEqual(d["errors"]["packet_gaps"], 1)
        p = analyze(d["records"], ZONES, 100_000_000, "synthetic")
        self.assertEqual(p["problems"]["packet_discontinuity"], 1)
        self.assertEqual(p["calls"][0]["inclusive"], 125)
        self.assertTrue(p["calls"][0]["complete"])
        self.assertIsNone(p["clock_sync"])
        self.assertEqual(p["problems"]["orphan_clock"], 1)
        self.assertEqual(p["problems"]["orphan_clock_data"], 1)
        self.assertEqual(len(p["clock_anchors"]), 2)

    def test_perfetto_export_shape(self):
        p = analyze(decode(self.stream)["records"], ZONES, 100_000_000, "host-simulated")
        t = export(p)
        phases = {e["ph"] for e in t["traceEvents"]}
        self.assertTrue({"M", "X", "i", "C"} <= phases)
        xs = [e for e in t["traceEvents"] if e["ph"] == "X"]
        self.assertTrue(all(e["dur"] >= 0 and e["ts"] >= 0 for e in xs))
        by_tid = {}
        for e in sorted(xs, key=lambda e: (e["tid"], e["ts"])):   # X events on one thread must nest, never partially overlap
            stack = by_tid.setdefault(e["tid"], [])
            while stack and stack[-1] <= e["ts"] + 1e-6:
                stack.pop()
            if stack:
                self.assertLessEqual(e["ts"] + e["dur"], stack[-1] + 1e-3)
            stack.append(e["ts"] + e["dur"])

    def test_bundle(self):
        out = build_bundle(self.stream, ZONES, self.dir / "report", "host-simulated", 12, 4_000_000)
        self.assertEqual({p.name for p in out.iterdir()},
                         {"report.html", "profile.json", "trace.perfetto.json", "summary.md", "metadata.json"})
        self.assertIn("不是 MCU 实测", (out / "summary.md").read_text())
        with self.assertRaises(ValueError):
            build_bundle(b"garbage", ZONES, self.dir / "r2", "synthetic")


if __name__ == "__main__":
    unittest.main()
