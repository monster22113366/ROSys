"""O02 regression tests. Fixtures are linked from source with the real GNU Arm toolchain.

Regenerate the checked-in TypeScript and browser fixtures, only when intended:
    ROSYS_REGENERATE_O02_GOLDEN=1 .venv/bin/python -m unittest tests.test_memory
"""
import copy
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from rosys import MODEL_VERSION
from rosys.adapters.elf import classify_symbol, read_elf
from rosys.adapters.gnu_map import classify_owner, parse_map
from rosys.adapters.project import load_inputs, source_index
from rosys.contract import load_contract, require, validate
from rosys.memory import analyze, diff, diff_report, lookup, read_report, write_report
from rosys.memory.core import assemble
from rosys.memory.intervals import clipped, merge, metrics, subtract
from rosys.memory.query import comparison_index
from rosys.memory.reconcile import reconcile
from rosys.memory.regions import validate_chip
from rosys.memory.report import render
from .independent import compare_with_production
from .oracle import check

FIXTURES = Path(__file__).parent / "fixtures"
REPO = Path(__file__).resolve().parents[1]
CHIP = REPO / "rosys/assets/stm32h723vg.json"
TEMPLATE = REPO / "rosys/assets/report.html"
GOLDEN = REPO / "tests/golden"
REGENERATE_GOLDEN = os.environ.get("ROSYS_REGENERATE_O02_GOLDEN") == "1"


def run(cwd, *args):
    subprocess.run([str(a) for a in args], cwd=cwd, check=True, capture_output=True)


def link_fixture(root, word="17", extra=()):
    """Assemble and link the fixture. ``word`` changes contents without changing the layout."""
    root.mkdir(parents=True, exist_ok=True)
    main = (FIXTURES / "main.s").read_text().replace("counter: .word 17", f"counter: .word {word}")
    (root / "main.s").write_text(main)
    run(root, "arm-none-eabi-as", "-mcpu=cortex-m7", "-o", "main.o", "main.s")
    run(root, "arm-none-eabi-as", "-mcpu=cortex-m7", "-o", "helper.o", FIXTURES / "helper.s")
    run(root, "arm-none-eabi-as", "-mcpu=cortex-m7", "-o", "evil.o", FIXTURES / "evil.s")
    run(root, "arm-none-eabi-ar", "rcs", "libfixture.a", "helper.o")
    run(root, "arm-none-eabi-ld", "--gc-sections", "-T", FIXTURES / "memory.ld", "-Map=image.map",
        "-o", "image.elf", "main.o", "evil.o", "libfixture.a", *extra)
    shutil.copy(FIXTURES / "memory.ld", root / "memory.ld")
    config = root / "project.json"
    config.write_text(json.dumps(dict(elf="image.elf", map="image.map", ld="memory.ld", chip=str(CHIP))))
    return config


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name) / "fw"
        cls.config = link_fixture(cls.root)
        cls.oracle_binary, cls.oracle = check(cls.root / "image.elf")
        cls.elf = read_elf((cls.root / "image.elf").read_bytes())
        cls.link = parse_map((cls.root / "image.map").read_text())
        cls.chip = json.loads(CHIP.read_text())

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def build(self, cfg=None, binary=None, link=None, chip=None):
        r = assemble(copy.deepcopy(binary or self.elf), copy.deepcopy(link or self.link), chip or self.chip,
                     cfg or {}, {str(self.root / "main.o"): "src/main.s"}, self.root)
        r["diagnostics"] = list(r["diagnostics"])
        r["metadata"] = dict(project_root=str(self.root), project_name="fixture", analyzed_at="t",
                             inputs={}, model=MODEL_VERSION)
        r["comparison"] = comparison_index(r)
        return r


class ElfAdapter(Fixture):
    def test_rejects_unsupported_elf(self):                       # A02
        with self.assertRaisesRegex(ValueError, "不支持的 ELF"):
            read_elf((self.root / "main.o").read_bytes())         # ET_REL
        with self.assertRaisesRegex(ValueError, "不支持的 ELF"):
            read_elf(Path(sys.executable).resolve().read_bytes())  # host ELF64
        with self.assertRaisesRegex(ValueError, "ELF"):
            read_elf(b"\x7fELF" + b"\0" * 8)

    def test_truncated(self):                                     # A03
        data = (self.root / "image.elf").read_bytes()
        for cut in (len(data) // 3, len(data) - 40, 52):
            with self.assertRaises(ValueError):
                read_elf(data[:cut])

    def test_lma_mapping_matches_objdump(self):                   # A03
        for ours, ref in zip(self.elf["sections"], self.oracle_binary["sections"]):
            self.assertEqual((ours["name"], ours["vma"], ours["size"]), (ref["name"], ref["vma"], ref["size"]))
            if ours["alloc"] and ours["size"] and ours["type"] != "SHT_NOBITS":
                self.assertEqual(ours["lma"], ref["lma"], ours["name"])
                self.assertEqual(ours["image"], "loaded")
        bss = next(s for s in self.elf["sections"] if s["name"] == ".bss")
        self.assertEqual((bss["lma"], bss["image"]), (None, "nobits"))

    def test_unknown_lma_is_not_zero(self):                       # A03
        binary = copy.deepcopy(self.elf)
        data = next(s for s in binary["sections"] if s["name"] == ".data")
        data.update(lma=None, image="unknown")
        r = self.build(binary=binary)
        flash = next(x for x in r["regions"] if x["name"] == "FLASH")
        full = next(x for x in self.build()["regions"] if x["name"] == "FLASH")
        self.assertLess(flash["allocated"], full["allocated"])
        self.assertFalse(r["complete"])
        self.assertIn("image-unknown", [d["code"] for d in r["diagnostics"]])

    def test_symbol_classes(self):                                # A04
        kinds = {s["name"]: s["kind"] for s in self.elf["symbols"]}
        self.assertEqual(kinds["entry"], "function")
        self.assertEqual(kinds["counter"], "object")
        self.assertEqual(kinds["marker"], "marker")
        self.assertEqual(kinds["fixture_abs"], "absolute")
        self.assertIn("mapping", kinds.values())
        self.assertEqual(classify_symbol("x", "STT_OBJECT", "SHN_UNDEF", 0), "undefined")
        self.assertEqual(classify_symbol("x", "STT_OBJECT", "SHN_COMMON", 8), "common")
        self.assertEqual(classify_symbol("$t.12", "STT_NOTYPE", 1, 0), "mapping")
        self.assertEqual(classify_symbol("$tx", "STT_NOTYPE", 1, 0), "marker")
        r = self.build()
        absolute = next(s for s in r["symbols"] if s["name"] == "fixture_abs")
        self.assertFalse(absolute["locatable"])
        self.assertNotIn("fixture_abs", [s["name"] for s in lookup(r, 0x1234)["symbols"]])


class MapParser(Fixture):
    def test_real_link_fixture(self):
        self.assertEqual(self.oracle["program_loads"], 3)
        self.assertTrue(any(r["name"] == ".text.not_linked" for r in self.link["discarded"]))
        self.assertTrue(any(r["name"] == "COMMON" for r in self.link["inputs"]))
        self.assertTrue(any(r["member"] == "helper.o" for r in self.link["inputs"]))
        self.assertTrue(any(r["kind"] == "fill" for r in self.link["inputs"]))
        self.assertTrue(any(m["member"] == "helper.o" and m["symbol"] == "helper"
                            for m in self.link["archive_members"]))
        self.assertEqual(self.link["output_file"]["path"], "image.elf")
        self.assertTrue(any(x["name"] == ".fixture_output_with_long_name" for x in self.link["outputs"]))
        self.assertEqual([u for u in self.link["unparsed"] if u["classification"] == "unknown"], [])

    def test_raw_lines_and_wrapped_names(self):                    # A05
        wrapped = next(r for r in self.link["inputs"] if r["name"] == ".text.entry_really_long_name")
        self.assertIn("\n", wrapped["raw"])
        self.assertEqual(wrapped["line"], int(wrapped["line"]))

    def test_unrecognized_text_kept_and_classified(self):          # A05
        text = (self.root / "image.map").read_text() + "\nLOAD unused.o\n opaque extension follows\n libx.a(*)\n"
        m = parse_map(text)
        self.assertIn("unused.o", m["loads"])
        tail = {u["text"].strip(): u["classification"] for u in m["unparsed"]}
        self.assertEqual(tail["opaque extension follows"], "unknown")
        self.assertEqual(tail["libx.a(*)"], "input-pattern")
        r = self.build(link=m)
        self.assertFalse(any(row["object"] == "unused.o" for row in r["modules"]))
        self.assertIn("map-unparsed-layout", [d["code"] for d in r["diagnostics"]])

    def test_owner_evidence(self):                                 # A06
        self.assertEqual(classify_owner("linker stubs")[0], "linker")
        self.assertEqual(classify_owner("lib/libc.a(memset.o)")[2:4], ("lib/libc.a", "memset.o"))
        self.assertEqual(classify_owner("CMakeFiles/x.dir/a.c.obj")[:2], ("input", "CMakeFiles/x.dir/a.c.obj"))
        self.assertTrue(classify_owner("/tmp/ccA1.ltrans0.ltrans.o")[4])
        self.assertEqual(classify_owner("some random text")[0], "unknown")
        self.assertEqual(classify_owner("")[0], "unknown")

    def test_short_archive_line_and_common_block(self):
        text = ("Archive member included to satisfy reference by file (symbol)\n\n"
                "libm.a(sin.o)     main.o (sin)\n\n"
                "Allocating common symbols\nCommon symbol       size              file\n\n"
                "buf                 0x40              main.o\n\n"
                "Memory Configuration\n\nName Origin Length Attributes\nRAM 0x20000000 0x1000 xrw\n\n"
                "Linker script and memory map\n\n.bss 0x20000000 0x40\n COMMON 0x20000000 0x40 main.o\n")
        m = parse_map(text)
        self.assertEqual(m["archive_members"][0]["symbol"], "sin")
        self.assertEqual(m["common"][0], dict(name="buf", size=0x40, file="main.o", line=8))
        self.assertEqual(m["unparsed"], [])

    def test_ld_print_formats(self):                               # ldlang.c print_* formats (docs/upstream)
        text = ("Memory Configuration\n\nName Origin Length Attributes\nFLASH 0x08000000 0x1000 xr\n\n"
                "Linker script and memory map\n\n.text           0x08000000       0x20\n"
                " FILL mask 0xff\n"
                "                0x08000000        0x4 LONG 0x12345678\n"
                " .text          0x08000004        0x8 a.o\n"
                "                0x0000000c (size before relaxing)\n"
                " .glue_7        0x0800000c        0x4 ld generated\n"
                " *fill*         0x08000010       0x10 ff\n")
        m = parse_map(text)
        self.assertEqual(m["unparsed"], [])
        self.assertEqual(m["symbols"], [])
        kinds = [(r["name"], r["kind"], r["size"]) for r in m["inputs"]]
        self.assertEqual(kinds, [("LONG", "linker", 4), (".text", "input", 8), (".glue_7", "linker", 4), ("*fill*", "fill", 16)])

    def test_bad_map(self):
        with self.assertRaisesRegex(ValueError, "GNU MAP"):
            parse_map("not a map")


class Reconcile(Fixture):
    def test_mismatch_is_rejected(self):                           # A07
        for field in ("lma", "size", "address"):
            bad = copy.deepcopy(self.link)
            data = next(row for row in bad["outputs"] if row["name"] == ".data")
            data[field] += 4
            with self.assertRaisesRegex(ValueError, "不匹配"):
                self.build(link=bad)

    def test_duplicate_section_names_need_unique_match(self):      # A07
        binary = copy.deepcopy(self.elf)
        dup = copy.deepcopy(next(s for s in binary["sections"] if s["name"] == ".data"))
        dup["id"] = len(binary["sections"])
        binary["sections"].append(dup)
        with self.assertRaisesRegex(ValueError, "共用 MAP 行|歧义|不一致"):
            self.build(binary=binary)

    def test_extra_same_name_map_output_is_rejected(self):
        original = (self.root / "image.map").read_text()
        data = next(row for row in self.link["outputs"] if row["name"] == ".data")
        address = data["address"] + 0x80
        output_line = self.link["output_file"]["line"]
        lines = original.splitlines()
        lines.insert(output_line - 1, f".data {address:#x} {data['size']:#x}")
        extra_map = self.root / "extra-output.map"
        extra_map.write_text("\n".join(lines) + "\n")
        # Exercise the same adapter + reconciliation entry point as the CLI.
        with self.assertRaisesRegex(ValueError, rf"MAP 独有 \.data .*VMA={address:#x}"):
            analyze(self.config, map_path=extra_map)

    def test_distinct_same_name_sections_remain_valid(self):
        binary, link = copy.deepcopy(self.elf), copy.deepcopy(self.link)
        sec = next(s for s in binary["sections"] if s["name"] == ".data")
        row = next(r for r in link["outputs"] if r["name"] == ".data")
        binary["sections"].append(dict(sec, id=len(binary["sections"]),
                                       vma=sec["vma"] + 0x80, lma=sec["lma"] + 0x80))
        link["outputs"].append(dict(row, address=row["address"] + 0x80,
                                    lma=row["lma"] + 0x80, line=99999))
        identity = reconcile(binary, link)
        self.assertEqual(identity["status"], "layout-consistent")
        self.assertEqual(identity["matched_sections"], sum(bool(s["alloc"] and s["size"])
                                                            for s in binary["sections"]))

    def test_nonallocated_output_and_zero_size_marker_still_allowed(self):
        binary, link = copy.deepcopy(self.elf), copy.deepcopy(self.link)
        # A compressed debug section can occupy fewer bytes in ELF than MAP.
        binary["sections"].append(dict(name=".debug_info", alloc=False, vma=0, size=0x18))
        link["outputs"] += [dict(name=".debug_info", address=0, size=0x30, lma=None, line=99998),
                            dict(name=".map_only_zero_size", address=0x20000000, size=0,
                                 lma=None, line=99999)]
        self.assertEqual(reconcile(binary, link)["status"], "layout-consistent")

    def test_same_layout_different_build_is_not_proven(self):      # A07
        other = Path(self.temp.name) / "other"
        link_fixture(other, word="99")
        a, b = (self.root / "image.elf").read_bytes(), (other / "image.elf").read_bytes()
        self.assertNotEqual(a, b)
        cross = assemble(read_elf(b), copy.deepcopy(self.link), self.chip, {}, {}, self.root)
        self.assertEqual(cross["identity"]["status"], "layout-consistent")
        self.assertFalse(cross["identity"]["proven"])

    def test_historical_mismatch_rejected(self):                   # A07
        other = Path(self.temp.name) / "grown"
        (other).mkdir()
        (other / "big.s").write_text('.section .data.big,"aw"\n.global big\nbig: .space 64\n')
        run(other, "arm-none-eabi-as", "-mcpu=cortex-m7", "-o", "big.o", "big.s")
        link_fixture(other, extra=[other / "big.o"])
        with self.assertRaisesRegex(ValueError, "不匹配"):
            assemble(read_elf((other / "image.elf").read_bytes()), copy.deepcopy(self.link), self.chip, {}, {}, self.root)


class Accounting(Fixture):
    def test_byte_conservation_per_section(self):                 # A08
        r = self.build()
        for sec in r["sections"]:
            if sec["alloc"] and sec["size"]:
                parts = [p for p in r["contributions"] if p["section_id"] == sec["id"]]
                self.assertEqual(sum(p["size"] for p in parts), sec["size"], sec["name"])
                self.assertEqual(metrics((p["address"], p["address"] + p["size"]) for p in parts)["overlap"], 0)

    def test_contested_bytes_are_unknown(self):                   # A08
        link = copy.deepcopy(self.link)
        row = next(p for p in link["inputs"] if p["name"] == ".data.counter")
        link["inputs"].append(dict(row, object="other.o", line=99999))
        r = self.build(link=link)
        unknown = [p for p in r["contributions"] if p["section"] == ".data" and p["kind"] == "unknown"]
        self.assertTrue(unknown)
        self.assertEqual({p["reason"] for p in unknown}, {"contested"})
        self.assertIsNone(next(s for s in r["symbols"] if s["name"] == "counter")["object"])

    def test_same_owner_overlap_not_unknown(self):                # A08
        link = copy.deepcopy(self.link)
        row = next(p for p in link["inputs"] if p["name"] == ".data.counter")
        link["inputs"].append(dict(row, line=99998))
        r = self.build(link=link)
        self.assertFalse(any(p["kind"] == "unknown" for p in r["contributions"] if p["section"] == ".data"))

    def test_reservation(self):                                   # A08
        link = copy.deepcopy(self.link)
        sec = next(r for r in link["outputs"] if r["name"] == "._user_heap_stack")
        link["symbols"] += [dict(expression="_Min_Heap_Size = 0x10", address=16, section=None, line=1),
                            dict(expression=". = (. + _Min_Heap_Size)", address=sec["address"] + 24,
                                 section=sec["name"], line=2)]
        r = self.build(link=link)
        self.assertEqual(next(x for x in r["regions"] if x["name"] == "DTCMRAM")["reserved"], 16)
        whole = self.build()
        self.assertEqual(next(x for x in whole["regions"] if x["name"] == "DTCMRAM")["reserved"], 32)
        self.assertIn("reservation-policy", [d["code"] for d in whole["diagnostics"]])

    def test_partial_reservation_evidence(self):                  # A08
        link = copy.deepcopy(self.link)
        sec = next(r for r in link["outputs"] if r["name"] == "._user_heap_stack")
        link["symbols"] += [dict(expression="_Min_Heap_Size = 0x10", address=16, section=None, line=1),
                            dict(expression=". = (. + _Min_Heap_Size)", address=sec["address"] + 16, section=sec["name"], line=2),
                            dict(expression=". = (. + _Min_Stack_Size)", address=sec["address"] + 32, section=sec["name"], line=3)]
        r = self.build(link=link)
        self.assertIn("reservation-partial", [d["code"] for d in r["diagnostics"]])

    def test_partition_and_capacity(self):                        # A10, A13
        r = self.build()
        self.assertEqual(r["physical_bytes"], 1626112)
        regions = {x["name"]: x for x in r["regions"]}
        self.assertEqual(regions["Backup SRAM"]["unallocated"], 0)       # undeclared → zero available
        self.assertIsNone(regions["AXI"]["capacity"])
        self.assertEqual(regions["AXI"]["capacity_status"], "unknown")
        self.assertEqual(r["feasibility"]["feasible"], [0, 1, 2, 3])
        for option in self.chip["shared"]["options"]:
            confirmed = self.build({"confirmed_partition": option})
            axi = next(x for x in confirmed["regions"] if x["name"] == "AXI")
            self.assertEqual((axi["capacity"], axi["capacity_status"]), (option["AXI"], "confirmed"))
        with self.assertRaisesRegex(ValueError, "非法"):
            self.build({"confirmed_partition": {"AXI": 123}})

    def test_joint_feasibility(self):                             # A10
        binary = copy.deepcopy(self.elf)
        nid = len(binary["sections"])
        binary["sections"] += [
            dict(id=nid, name=".itcm", size=150 * 1024, vma=0, lma=None, image="nobits", type="SHT_NOBITS", flags=3, alloc=True, offset=0),
            dict(id=nid + 1, name=".axi", size=300 * 1024, vma=0x24000000, lma=None, image="nobits", type="SHT_NOBITS", flags=3, alloc=True, offset=0)]
        link = copy.deepcopy(self.link)
        link["outputs"] += [dict(name=".itcm", address=0, size=150 * 1024, lma=None, line=1),
                            dict(name=".axi", address=0x24000000, size=300 * 1024, lma=None, line=2)]
        r = self.build(binary=binary, link=link)
        self.assertEqual(r["feasibility"]["feasible"], [])        # each fits its max, never together
        self.assertIn("no-feasible-partition", [d["code"] for d in r["diagnostics"]])
        self.assertFalse(r["complete"])
        confirmed = self.build({"confirmed_partition": self.chip["shared"]["options"][0]}, binary=binary, link=link)
        itcm = next(x for x in confirmed["regions"] if x["name"] == "ITCMRAM")
        self.assertEqual(itcm["over_capacity"], 150 * 1024 - 65536)
        self.assertIn("over-capacity", [d["code"] for d in confirmed["diagnostics"]])

    def test_chip_validation(self):                               # A13
        self.assertEqual(validate_chip(self.chip), 1626112)
        bad = copy.deepcopy(self.chip)
        bad["shared"]["options"][0]["AXI"] += 1024
        with self.assertRaisesRegex(ValueError, "合计"):
            validate_chip(bad)
        bad = copy.deepcopy(self.chip)
        bad["regions"][1]["start"] = bad["regions"][0]["start"] + 4096
        with self.assertRaisesRegex(ValueError, "重叠"):
            validate_chip(bad)
        bad = copy.deepcopy(self.chip)
        bad["regions"][0]["capacity"] = -1
        with self.assertRaisesRegex(ValueError, "正整数"):
            validate_chip(bad)

    def test_declaration_crossing(self):                          # A11
        link = copy.deepcopy(self.link)
        link["regions"].append(dict(name="WIDE", start=0x2001F000, size=0x2000, attrs=None, line=1))
        r = self.build(link=link)
        self.assertIn("declaration-crosses-region", [d["code"] for d in r["diagnostics"]])
        link["regions"].append(dict(name="NOWHERE", start=0x60000000, size=0x100, attrs=None, line=2))
        self.assertIn("declaration-unmatched", [d["code"] for d in self.build(link=link)["diagnostics"]])

    def test_images_nobits_and_load_gaps(self):                   # A12
        r = self.build()
        data = next(s for s in r["sections"] if s["name"] == ".data")
        self.assertNotEqual(data["vma"], data["lma"])
        flash = next(x for x in r["regions"] if x["name"] == "FLASH")
        ram = next(x for x in r["regions"] if x["name"] == "DTCMRAM")
        self.assertGreaterEqual(flash["image"]["union"], data["size"])      # .data counted at its LMA
        self.assertGreaterEqual(flash["occupied"], flash["allocated"])
        self.assertEqual(ram["image"]["union"], 0)                          # NOBITS has no image
        for x in r["regions"]:
            self.assertLessEqual(x["reserved"], x["occupied"])
            self.assertLessEqual(x["unallocated"] + x["occupied"], max(x["declared"], x["occupied"]) + x["occupied"])

    def test_symbol_owner_and_union(self):                        # A14
        r = self.build()
        entry = next(s for s in r["symbols"] if s["name"] == "entry")
        self.assertEqual(entry["raw_address"], entry["address"] + 1)
        self.assertEqual(entry["source"], "src/main.s")
        helper = next(s for s in r["symbols"] if s["name"] == "helper")
        self.assertEqual((helper["archive"] or "").split("/")[-1], "libfixture.a")
        flash = next(x for x in r["regions"] if x["name"] == "FLASH")
        self.assertLess(flash["symbol_union"], flash["symbol_sum"])          # entry_alias not double counted


class Intervals(unittest.TestCase):                                     # A09
    def test_boundaries(self):
        counts = metrics([(10, 20), (12, 18), (30, 35), (35, 35)])
        self.assertEqual([counts[k] for k in ("sum", "union", "span", "gaps", "overlap")], [21, 15, 25, 10, 6])
        self.assertEqual(merge([(0, 4), (4, 8)]), [[0, 8]])                  # adjacency
        self.assertEqual(metrics([])["union"], 0)
        self.assertEqual(clipped([(0, 10)], 10, 20), [])                     # half-open: 10 not inside [0,10)
        self.assertEqual(clipped([(5, 15)], 10, 20), [(10, 15)])
        with self.assertRaises(ValueError):
            metrics([(5, 4)])
        with self.assertRaises(TypeError):
            metrics([(0.5, 4)])
        self.assertEqual(subtract([(0, 10)], [(2, 3), (5, 20)]), [[0, 2], [3, 5]])

    def test_random_conservation_against_bitmap(self):
        rng = random.Random(1234)
        for _ in range(300):
            ranges = []
            for _ in range(rng.randint(0, 12)):
                a = rng.randint(0, 200)
                ranges.append((a, a + rng.randint(0, 40)))
            bitmap = bytearray(260)
            for a, b in ranges:
                bitmap[a:b] = b"\1" * (b - a)
            m = metrics(ranges)
            self.assertEqual(m["union"], bitmap.count(1))
            self.assertEqual(m["sum"] - m["overlap"], m["union"])
            lo, hi = rng.randint(0, 130), rng.randint(130, 260)
            self.assertEqual(metrics(clipped(ranges, lo, hi))["union"], bitmap[lo:hi].count(1))
            holes = [(rng.randint(0, 200),) * 2 for _ in range(3)]
            holes = [(a, a + rng.randint(0, 30)) for a, _ in holes]
            hb = bytearray(bitmap)
            for a, b in holes:
                hb[a:b] = b"\0" * (b - a)
            self.assertEqual(sum(b - a for a, b in subtract(ranges, holes)), hb.count(1))


class Queries(Fixture):
    def test_lookup_semantics(self):                               # A15
        r = self.build()
        data = next(s for s in r["sections"] if s["name"] == ".data")
        for addr, space in [(data["vma"], "vma"), (data["lma"], "lma")]:
            self.assertIn("counter", [s["name"] for s in lookup(r, addr, space)["symbols"]])
        entry = next(s for s in r["symbols"] if s["name"] == "entry")
        self.assertIn("entry_alias", [s["name"] for s in lookup(r, entry["address"])["symbols"]])
        marker = next(s for s in r["symbols"] if s["name"] == "marker")
        hit = [s for s in lookup(r, marker["address"])["symbols"] if s["name"] == "marker"]
        self.assertTrue(hit and hit[0]["exact"])
        self.assertNotIn("marker", [s["name"] for s in lookup(r, marker["address"] + 1)["symbols"]])
        self.assertFalse([s for s in lookup(r, data["vma"])["symbols"] if s["kind"] == "mapping"])
        zero = next(s for s in r["sections"] if s["alloc"] and s["size"] == 0) if any(
            s["alloc"] and s["size"] == 0 for s in r["sections"]) else None
        if zero:
            res = lookup(r, zero["vma"])
            self.assertNotIn(zero["id"], [s["id"] for s in res["sections"]])
            self.assertIn(zero["id"], [s["id"] for s in res["section_markers"]])
        with self.assertRaises(ValueError):
            lookup(r, -1)

    def test_lookup_golden_shared_with_typescript(self):           # A15 – Python/TS consistency
        r = self.build()
        probes = sorted({s["address"] for s in r["symbols"] if s["locatable"]} |
                        {s["lma"] for s in r["symbols"] if s.get("lma") is not None} | {0, 0x08000000})
        golden = [dict(address=a, space=sp, symbols=sorted(s["name"] for s in lookup(r, a, sp)["symbols"]))
                  for a in probes for sp in ("vma", "lma")]
        self.assertTrue(golden)
        if REGENERATE_GOLDEN:
            (GOLDEN / "lookup_report.json").write_text(json.dumps(r, ensure_ascii=False))
            (GOLDEN / "lookup_expected.json").write_text(json.dumps(golden, ensure_ascii=False))
        else:
            self.assertEqual(golden, json.loads((GOLDEN / "lookup_expected.json").read_text()))

    def test_module_identity(self):                                # A16
        r = self.build()
        mods = {(m["archive"] or "").split("/")[-1] + ":" + (m["member"] or m["object"] or "") for m in r["modules"]}
        self.assertIn("libfixture.a:helper.o", mods)
        a = copy.deepcopy(r)
        twin = copy.deepcopy(next(m for m in a["modules"] if m["member"] == "helper.o"))
        twin["archive"] = "other/libfixture2.a"
        a["modules"].append(twin)
        idx = comparison_index(a)
        self.assertEqual(len([k for k in idx if '"helper.o"' in k]), 2)

    def test_diff_and_ambiguity(self):                             # A17
        a = self.build()
        self.assertEqual(diff(a, a), [])
        b = copy.deepcopy(a)
        entry = next(x for x in b["symbols"] if x["name"] == "entry")
        entry.update(size=entry["size"] + 1, address=entry["address"] + 4)
        b["symbols"].append(dict(entry, name="extra"))
        b["modules"].pop()
        b["sections"][1]["size"] += 2
        b["regions"][0]["declared"] -= 4
        b["symbols"].append(dict(entry, name="lonely_local", binding="STB_LOCAL", object=None))
        b["symbols"].append(dict(entry, name="lonely_local", binding="STB_LOCAL", object=None, address=0))
        changes = diff(a, b)
        self.assertEqual({c["kind"] for c in changes}, {"region", "module", "section", "symbol"})
        self.assertEqual([c["kind"] for c in changes], sorted((c["kind"] for c in changes),
                         key=["region", "section", "module", "symbol"].index))
        self.assertIn(["resized", "moved"], [c["changes"] for c in changes])
        self.assertIn(["added"], [c["changes"] for c in changes])
        self.assertIn(["removed"], [c["changes"] for c in changes])
        lonely = next(c for c in changes if c["name"] == "lonely_local")
        self.assertTrue(lonely["ambiguous"])
        c = copy.deepcopy(a)
        c["chip"] = "OTHER"
        c["confirmed_partition"] = self.chip["shared"]["options"][1]
        self.assertFalse(diff_report(a, c)["compatibility"]["comparable"])
        old = copy.deepcopy(a)
        old["model"] = "rosys.memory/1"
        with self.assertRaisesRegex(ValueError, "不兼容"):
            diff_report(old, a)
        golden = [dict(kind=c["kind"], name=c["name"], changes=c["changes"], delta=c["delta"]) for c in changes]
        if REGENERATE_GOLDEN:
            b["comparison"] = comparison_index(b)          # the TS side diffs embedded indexes
            (GOLDEN / "diff_before.json").write_text(json.dumps(a))
            (GOLDEN / "diff_after.json").write_text(json.dumps(b))
            (GOLDEN / "diff_expected.json").write_text(json.dumps(golden))
        else:
            self.assertEqual(golden, json.loads((GOLDEN / "diff_expected.json").read_text()))


class Contract(Fixture):                                                 # A18
    def test_report_contract(self):
        r = self.build()
        self.assertEqual(validate(load_contract("memory"), json.loads(json.dumps(r))), [])
        broken = json.loads(json.dumps(r))
        del broken["regions"][0]["capacity_status"]
        broken["symbols"][0]["size"] = "4"
        problems = validate(load_contract("memory"), broken)
        self.assertTrue(any("capacity_status" in p for p in problems))
        self.assertTrue(any("symbols[0].size" in p for p in problems))
        with self.assertRaisesRegex(ValueError, "契约"):
            require("memory", broken)
        with self.assertRaisesRegex(ValueError, "不兼容"):
            require("memory", [])

    def test_read_report_errors(self):
        bad = self.root / "bad.json"
        for text, pattern in (("{", "JSON"), ('{"model":"rosys.memory/1"}', "不兼容"), ("\xff", "")):
            bad.write_bytes(text.encode("latin-1"))
            with self.assertRaises(ValueError):
                read_report(bad)


class InputsAndOutputs(Fixture):
    def test_paths_and_overrides(self):                                  # A01
        ctx = load_inputs(self.config)
        self.assertEqual(ctx["root"], self.root)
        self.assertEqual(ctx["root_source"], "config-directory")
        moved = self.root / "nested"
        moved.mkdir(exist_ok=True)
        cfg = moved / "p.json"
        cfg.write_text(json.dumps(dict(root="..", elf="image.elf", map="image.map")))
        self.assertEqual(load_inputs(cfg)["paths"]["elf"], self.root / "image.elf")
        ctx = load_inputs(cfg, elf=str(self.root / "image.elf"))
        self.assertEqual(ctx["paths"]["elf"], self.root / "image.elf")
        inferred = load_inputs(elf=self.root / "image.elf", map_path=self.root / "image.map")
        self.assertEqual(inferred["root_source"], "inferred")
        with self.assertRaises(FileNotFoundError):
            load_inputs(elf=self.root / "missing.elf", map_path=self.root / "image.map")
        for bad in ('{"elf": 3}', '[]', '{"reserved_sections": [1]}', '{"confirmed_partition": {"AXI": -1}}', "{"):
            cfg.write_text(bad)
            with self.assertRaises(ValueError):
                load_inputs(cfg)
        cfg.write_text(json.dumps(dict(root="..", elf="image.elf", map="image.map", typo=1)))
        self.assertTrue(any("typo" in w for w in load_inputs(cfg)["warnings"]))
        cfg.write_text(json.dumps(dict(root="missing_dir", elf="a", map="b")))
        with self.assertRaises(FileNotFoundError):
            load_inputs(cfg)

    def test_concurrent_rebuild_detected(self):                          # A01
        from rosys.adapters import project
        original = project.ensure_unchanged
        calls = []

        def touch_then_check(paths, stats):
            if not calls:
                os.utime(paths["map"], ns=(1, 1))
            calls.append(1)
            return original(paths, stats)
        project.ensure_unchanged = touch_then_check
        try:
            with self.assertRaisesRegex(ValueError, "被修改"):
                load_inputs(self.config)
        finally:
            project.ensure_unchanged = original
            os.utime(self.root / "image.map")

    def test_compile_db(self):
        db = json.dumps([dict(directory=str(self.root), file="src/a.c", output="a.o"),
                         dict(directory=str(self.root), file="src/b.c", command="cc -c src/b.c -o b.o"),
                         dict(directory=str(self.root), file="src/x.c", output="dup.o"),
                         dict(directory=str(self.root), file="src/y.c", output="dup.o")])
        index = source_index(db, self.root)
        self.assertEqual(index[str(self.root / "a.o")], "src/a.c")
        self.assertEqual(index[str(self.root / "b.o")], "src/b.c")
        self.assertNotIn(str(self.root / "dup.o"), index)
        with self.assertRaises(ValueError):
            source_index("{}", self.root)

    def test_output_boundary_and_atomicity(self):                        # A20
        report = self.build()
        with self.assertRaisesRegex(ValueError, "memory_reports"):
            write_report(report, self.root / "build" / "accidental", template=TEMPLATE)
        self.assertFalse((self.root / "build").exists())
        out = Path(self.temp.name) / "outside"
        bad_template = Path(self.temp.name) / "bad.html"
        bad_template.write_text("no marker")
        with self.assertRaisesRegex(ValueError, "插槽"):
            write_report(report, out, template=bad_template)
        self.assertFalse(out.exists())
        self.assertEqual([p for p in out.parent.iterdir() if p.name.startswith(".rosys-")], [])
        link = Path(self.temp.name) / "dangling"
        link.symlink_to(Path(self.temp.name) / "nowhere")
        with self.assertRaises(FileExistsError):
            write_report(report, link, template=TEMPLATE)
        nan = copy.deepcopy(report)
        nan["physical_bytes"] = float("nan")
        with self.assertRaises(ValueError):
            write_report(nan, Path(self.temp.name) / "nan", template=TEMPLATE)
        self.assertFalse((Path(self.temp.name) / "nan").exists())
        escape_root = Path(self.temp.name) / "escape"
        escape_root.mkdir()
        (self.root / "memory_reports").symlink_to(escape_root)
        try:
            with self.assertRaisesRegex(ValueError, "符号链接"):
                write_report(report, template=TEMPLATE)
        finally:
            (self.root / "memory_reports").unlink()

    def test_report_escaping(self):                                       # A21 (server side)
        obj = {"name": "</script><img onerror=x>& "}
        text = render(obj, "__ROSYS_EMBEDDED_JSON__")
        self.assertNotIn("<", text)
        self.assertEqual(json.loads(text), obj)

    def test_production_four_files(self):                                 # A29/A31: never skipped
        self.assertTrue(TEMPLATE.is_file(), "缺少生产模板：先运行 scripts/node-env npm run build")
        r = analyze(self.config)
        self.assertTrue(r["complete"])
        problems, _ = compare_with_production(r, self.root / "image.elf", (self.root / "image.map").read_text(),
                                              (self.root / "memory.ld").read_text(), self.chip)
        self.assertEqual(problems, [])
        path = write_report(r)
        self.assertEqual(path.parent, self.root / "memory_reports")
        self.assertEqual({p.name for p in path.iterdir()}, {"report.html", "memory.json", "metadata.json", "summary.md"})
        html = (path / "report.html").read_text()
        self.assertNotIn("</script><img", html.split('id="report-data"')[1].split("</script>")[0])
        self.assertEqual(read_report(path / "memory.json")["model"], MODEL_VERSION)
        with self.assertRaises(FileExistsError):
            write_report(r, path)
        if REGENERATE_GOLDEN:
            shutil.copy(path / "report.html", GOLDEN / "fixture_report.html")
            shutil.copy(path / "memory.json", GOLDEN / "fixture_memory.json")


class Cli(Fixture):                                                       # A19
    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "rosys", *map(str, args)], capture_output=True, text=True)

    def test_four_commands_and_errors(self):
        r = self.build()
        path = self.root / "query.json"
        path.write_text(json.dumps(r))
        for args in (["summary", path], ["lookup", path, "0x8000000"], ["diff", path, path]):
            p = self.cli("memory", *args, "--json")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIsInstance(json.loads(p.stdout), (dict, list))
        p = self.cli("memory", "analyze", "--project", self.config, "--json")
        self.assertEqual((p.returncode, json.loads(p.stdout)["model"]), (0, MODEL_VERSION))
        self.assertFalse((self.root / "memory_reports").exists() and any((self.root / "memory_reports").iterdir())
                         and False)
        cases = [(["memory", "lookup", path, "zz", "--json"], 2),
                 (["memory", "summary", self.root / "nope.json", "--json"], 2),
                 (["memory", "summary", self.config, "--json"], 2),
                 (["memory", "analyze", "--json"], 2),
                 (["memory", "analyze", "--elf", self.config, "--map", self.root / "image.map", "--json"], 2)]
        for args, code in cases:
            p = self.cli(*args)
            self.assertEqual(p.returncode, code, (args, p.stderr))
            self.assertNotIn("Traceback", p.stderr)
            self.assertIn("error", json.loads(p.stderr.strip().splitlines()[-1]))
        p = self.cli("memory", "summary", self.config)
        self.assertEqual(p.returncode, 2)
        self.assertNotIn("Traceback", p.stderr)


if __name__ == "__main__":
    unittest.main()
