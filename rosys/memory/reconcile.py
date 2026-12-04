"""Check that ELF and MAP describe the same link before joining them (A07).

Matching uses the ELF section index (stable ID) and exact (name, VMA, size);
duplicate names are paired only when the pairing is unique. A nonempty MAP
output row must be consumed by a specific ELF Section, not just a shared name.
Agreement proves
that the *layouts* are consistent. It does not prove both files come from the
same build: two links with identical layout but different contents agree here.
The report therefore states ``identity.proven = False`` unless a shared
cryptographic identity exists (GNU ld MAP files carry none).
"""
from collections import Counter, defaultdict
from pathlib import Path


def reconcile(elf, link, elf_path=None):
    errors = []
    outputs = defaultdict(list)
    for row in link["outputs"]:
        outputs[row["name"]].append(row)
    # Nonallocated sections (e.g. debug info) do not enter memory accounting.
    # Their layout VMA still identifies a MAP row, but size may have changed
    # after MAP generation (e.g. compressed debug data).
    nonallocated = Counter((s["name"], s["vma"]) for s in elf["sections"]
                           if not s["alloc"] and s["size"])
    used = set()
    matched = 0
    for sec in elf["sections"]:
        if not (sec["alloc"] and sec["size"]):
            continue
        rows = [r for r in outputs[sec["name"]] if (r["address"], r["size"]) == (sec["vma"], sec["size"])]
        if len(rows) != 1:
            errors.append(f"{sec['name']}(#{sec['id']}) VMA/size {'歧义' if rows else '不一致'}")
            continue
        row = rows[0]
        if id(row) in used:
            errors.append(f"{sec['name']}(#{sec['id']}) 与另一 Section 共用 MAP 行 {row['line']}")
            continue
        used.add(id(row))
        sec["map_line"] = row["line"]
        map_lma = row["lma"] if row["lma"] is not None else row["address"]
        sec["map_lma"] = map_lma
        if sec["lma"] is not None and map_lma != sec["lma"]:
            errors.append(f"{sec['name']} LMA")
        matched += 1
    for row in link["outputs"]:
        if not row["size"] or id(row) in used:
            continue
        key = (row["name"], row["address"])
        if nonallocated[key]:
            nonallocated[key] -= 1
            continue
        errors.append(f"MAP 独有 {row['name']} (MAP 行 {row['line']}, "
                      f"VMA={row['address']:#x}, size={row['size']:#x})")
    globals_ = defaultdict(set)
    for sym in elf["symbols"]:
        if sym["binding"] != "STB_LOCAL" and sym["section_id"] != "SHN_UNDEF":
            globals_[sym["name"]].update((sym["address"], sym["raw_address"]))
    symbol_matches = 0
    for row in link["symbols"]:
        name = row["expression"].split(" = ", 1)[0].strip()
        if name in globals_:
            if row["address"] not in globals_[name]:
                errors.append(f"{name} 地址 (MAP 行 {row['line']})")
            else:
                symbol_matches += 1
    if errors:
        raise ValueError("ELF/MAP 不匹配，已停止合并: " + ", ".join(errors[:20]))
    output_name = (link.get("output_file") or {}).get("path")
    name_match = None if output_name is None or elf_path is None else Path(output_name).name == Path(elf_path).name
    return dict(status="layout-consistent", proven=False, matched_sections=matched,
                matched_symbols=symbol_matches, map_output=output_name, output_name_match=name_match,
                build_id=elf.get("build_id"),
                note="ELF 与 MAP 的 Section 布局和全局符号地址一致；GNU MAP 不含构建身份，无法证明两者来自同一次链接。")
