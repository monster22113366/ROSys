"""Independent O02 oracle (A30). Shares no parsing or accounting code with production.

- ELF facts: GNU binutils readelf/objdump/nm/size via tests/oracle.check (not pyelftools).
- Linker declarations: the MEMORY block of the linker script (.ld), not the MAP.
- Accounting: per-byte bitmaps (bytearray), not interval arithmetic.
- Attribution totals: an own minimal regex over MAP input rows, counting bytes covered
  by exactly one owner per allocated section.
"""
import json
import re
from collections import defaultdict

from .oracle import check

UNITS = {"": 1, "K": 1024, "M": 1024 * 1024}


def ld_memory(text):
    block = re.search(r"MEMORY\s*\{(.*?)\}", text, re.S)
    out = []
    for m in re.finditer(r"(\w+)\s*(?:\([^)]*\))?\s*:\s*ORIGIN\s*=\s*(0x[\da-fA-F]+|\d+)\s*,\s*LENGTH\s*=\s*(0x[\da-fA-F]+|\d+)([KM]?)",
                         block[1] if block else ""):
        out.append(dict(name=m[1], start=int(m[2], 0), size=int(m[3], 0) * UNITS[m[4]]))
    return out


def chip_windows(chip, partition):
    options = (chip.get("shared") or {}).get("options", [])
    rows = []
    for r in chip["regions"]:
        if "fixed" in r:
            sizes = [o[r["name"]] for o in options]
            guaranteed = partition[r["name"]] if partition else min(sizes)
            rows.append((r["name"], r["start"], max(sizes), guaranteed))
        else:
            rows.append((r["name"], r["start"], r["capacity"], r["capacity"]))
    return rows


def regions(elf_path, ld_text, chip, partition=None):
    binary, _ = check(elf_path)
    alloc = [s for s in binary["sections"] if s["alloc"] and s["size"]]
    decls = ld_memory(ld_text)
    out = {}
    for name, start, window, guaranteed in chip_windows(chip, partition):
        def mark(bitmap, a, n):
            lo, hi = max(a, start), min(a + n, start + window)
            if lo < hi:
                bitmap[lo - start:hi - start] = b"\1" * (hi - lo)
        allocated = bytearray(window)
        for s in alloc:
            mark(allocated, s["vma"], s["size"])
            if s["lma"] is not None:
                mark(allocated, s["lma"], s["size"])
        occupied = bytearray(allocated)
        for seg in binary["segments"]:
            mark(occupied, seg["lma"], seg["filesz"])
            mark(occupied, seg["vma"], seg["memsz"])
        declared = bytearray(window)
        for d in decls:
            mark(declared, d["start"], d["size"])
        free = sum(1 for i in range(min(guaranteed, window)) if declared[i] and not occupied[i])
        out[name] = dict(allocated=allocated.count(1), occupied=occupied.count(1),
                         declared=declared.count(1), unallocated=free)
    return out, binary


ROW = re.compile(r"^ (\S+)\s+(0x[0-9a-f]+)\s+(0x[0-9a-f]+)\s+(\S.*\S)\s*$")


def module_bytes(map_text, binary):
    """Bytes of allocated sections owned by exactly one *object or archive member* row."""
    alloc = [s for s in binary["sections"] if s["alloc"] and s["size"]]
    lines = map_text.splitlines()
    rows = []
    in_layout = False
    for i, line in enumerate(lines):
        if line.startswith("Linker script and memory map"):
            in_layout = True
        if not in_layout:
            continue
        joined = line
        if re.fullmatch(r" \S+", line) and i + 1 < len(lines) and re.match(r"\s+0x", lines[i + 1]):
            joined = line + " " + lines[i + 1].strip()
        m = ROW.match(joined)
        if m and m[1] != "*fill*" and re.search(r"\.(o|obj)\)?$", m[4]):
            rows.append((int(m[2], 16), int(m[3], 16), m[4]))
    total = 0
    per_owner = defaultdict(int)
    for s in alloc:
        owners = [set() for _ in range(s["size"])]
        for a, n, owner in rows:
            for addr in range(max(a, s["vma"]), min(a + n, s["vma"] + s["size"])):
                owners[addr - s["vma"]].add(owner)
        for o in owners:
            if len(o) == 1:
                total += 1
                per_owner[next(iter(o))] += 1
    return total, dict(per_owner)


def compare_with_production(report, elf_path, map_text, ld_text, chip):
    """Return a list of mismatches between production report and this oracle."""
    expected, binary = regions(elf_path, ld_text, chip, report.get("confirmed_partition"))
    problems = []
    for r in report["regions"]:
        exp = expected[r["name"]]
        for key in ("allocated", "occupied", "declared", "unallocated"):
            if r[key] != exp[key]:
                problems.append(f"{r['name']}.{key}: production {r[key]} != oracle {exp[key]}")
    total, _ = module_bytes(map_text, binary)
    prod = sum(m["size"] for m in report["modules"] if m["kind"] == "input")
    if prod != total:
        problems.append(f"module bytes: production {prod} != oracle {total}")
    prod_secs = {(s["name"], s["vma"], s["size"], s["lma"]) for s in report["sections"] if s["alloc"] and s["size"]}
    oracle_secs = {(s["name"], s["vma"], s["size"], s["lma"]) for s in binary["sections"] if s["alloc"] and s["size"]}
    if prod_secs != oracle_secs:
        problems.append(f"sections differ: {sorted(prod_secs ^ oracle_secs)}")
    prod_segs = [(s["vma"], s["lma"], s["filesz"], s["memsz"]) for s in report["segments"]]
    oracle_segs = [(s["vma"], s["lma"], s["filesz"], s["memsz"]) for s in binary["segments"]]
    if prod_segs != oracle_segs:
        problems.append("PT_LOAD differ")
    nm = {(s["name"], s["address"], s["size"]) for s in binary["symbols"]
          if s["section_id"] != "SHN_UNDEF" and not s["name"].startswith("$")}
    prod_syms = {(s["name"], s["address"], s["size"]) for s in report["symbols"]
                 if s["section_id"] != "SHN_UNDEF" and s["kind"] != "mapping"}
    if nm != prod_syms:
        problems.append(f"symbols differ: {len(nm ^ prod_syms)}")
    return problems, dict(regions=expected, module_bytes=total)


if __name__ == "__main__":
    import sys
    print(json.dumps(regions(sys.argv[1], open(sys.argv[2]).read(), json.load(open(sys.argv[3])))[0], indent=2))
