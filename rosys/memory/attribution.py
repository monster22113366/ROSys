"""Split every allocated section into owned parts exactly once (A08) and attach symbols (A14).

A part's owner identity is (kind, object, archive, member). Bytes covered by
several distinct owners are 'unknown' with reason 'contested'; bytes covered by
no MAP row are 'unknown' with reason 'uncovered'. Reservations win over
everything else and fill never doubles as reserved.
"""
import re
from collections import defaultdict
from pathlib import Path

RESERVATION_SYMBOLS = ("_Min_Stack_Size", "_Min_Heap_Size")


def owner_key(row):
    return (row["kind"], row["object"], row["archive"], row["member"])


def reservation_ranges(link, sections, reserve_names, diag):
    constants, ends = {}, defaultdict(list)
    for symbol in link["symbols"]:
        expr = symbol["expression"]
        literal = re.fullmatch(r"(\w+)\s*=\s*(0x[\da-fA-F]+|\d+)", expr)
        if literal and int(literal[2], 0) == symbol["address"]:
            constants[literal[1]] = symbol["address"]
        addition = re.fullmatch(r"\.\s*=\s*\(\.\s*\+\s*(\w+)\)", expr)
        if addition and addition[1] in RESERVATION_SYMBOLS:
            ends[symbol["section"]].append((symbol["address"], addition[1]))
    out = {}
    for sec in sections:
        if sec["name"] not in reserve_names or not (sec["alloc"] and sec["size"]):
            continue
        start, end = sec["vma"], sec["vma"] + sec["size"]
        found, missing = [], []
        for stop, name in ends[sec["name"]]:
            if name in constants and start <= stop - constants[name] <= stop <= end:
                found.append((stop - constants[name], stop))
            else:
                missing.append(name)
        if not found:
            # Project policy designates the whole section as a reservation.
            diag.add("info", "reservation-policy", f"{sec['name']}: 未找到 _Min_*_Size 证据，按配置整段计为预留")
            found = [(start, end)]
        elif missing or len(found) < len(ends[sec["name"]]):
            diag.add("warning", "reservation-partial", f"{sec['name']}: 部分预留证据缺失 {missing}，仅计入已证实的部分")
        out[sec["id"]] = found
    return out


def contributions(sections, link, sources, object_dir, reserve_names, diag):
    reserved_by_id = reservation_ranges(link, sections, reserve_names, diag)
    by_output = defaultdict(list)
    for row in link["inputs"]:
        if row["size"]:
            by_output[row["section"]].append(row)
    used = set()
    parts = []
    for sec in sections:
        if not sec["alloc"] or not sec["size"]:
            continue
        start, end = sec["vma"], sec["vma"] + sec["size"]
        rows = [r for r in by_output[sec["name"]] if r["address"] < end and r["address"] + r["size"] > start]
        events = defaultdict(list, {start: [], end: []})
        for i, row in enumerate(rows):
            used.add(id(row))
            a, b = row["address"], row["address"] + row["size"]
            if not start <= a < b <= end:
                diag.add("warning", "map-row-outside-section", f"MAP 行 {row['line']} 超出 {sec['name']}，仅使用交集")
            events[max(a, start)].append((i, True))
            events[min(b, end)].append((i, False))
        reserved = reserved_by_id.get(sec["id"], [])
        for left, right in reserved:
            events.setdefault(left, [])
            events.setdefault(right, [])
        active = {}
        bounds = sorted(events)
        section_parts = []
        for a, b in zip(bounds, bounds[1:]):
            for i, added in events[a]:
                if added:
                    active[i] = rows[i]
                else:
                    active.pop(i, None)
            if a < start or b > end:
                continue
            owners = {owner_key(r) for r in active.values()}
            reason = None
            if len(owners) == 1:
                kind, obj, archive, member = next(iter(owners))
                if len(active) > 1:
                    diag.add("info", "same-owner-overlap", f"{sec['name']} {a:#x}: 同一归属的 MAP 行重叠 {sorted(r['line'] for r in active.values())}")
            else:
                kind, obj, archive, member = "unknown", None, None, None
                reason = "contested" if owners else "uncovered"
                if owners:
                    diag.add("warning", "contested-bytes", f"{sec['name']} {a:#x}..{b:#x}: 多个 MAP 归属，保持 unknown")
            if any(left <= a and b <= right for left, right in reserved):
                kind, reason = "reserved", None
            source = None
            if kind == "input" and obj and not archive:
                source = sources.get(str((Path(object_dir) / obj).resolve()))
            section_parts.append(dict(section=sec["name"], section_id=sec["id"], address=a, size=b - a,
                                      kind=kind, reason=reason, object=obj, archive=archive, member=member,
                                      source=source, lines=sorted(r["line"] for r in active.values())))
        if sum(p["size"] for p in section_parts) != sec["size"]:
            raise RuntimeError(f"内部错误：{sec['name']} 归属字节不守恒")
        parts.extend(section_parts)
    alloc_names = {s["name"] for s in sections if s["alloc"]}
    for name, rows in by_output.items():
        if name not in alloc_names:
            continue          # non-allocated outputs (.debug_*, .comment) are not memory
        orphans = [r for r in rows if id(r) not in used]
        if orphans:
            diag.add("warning", "map-row-unplaced", f"{name}: {len(orphans)} 条 MAP 输入行不落在任何 ELF Section 内")
    return parts


def modules(parts):
    """Aggregate linked bytes by full identity (A16); fill and reservations are excluded."""
    totals = defaultdict(int)
    for p in parts:
        if p["kind"] in ("input", "unknown", "linker"):
            totals[(p["kind"], p["source"], p["archive"], p["member"], p["object"])] += p["size"]
    return [dict(kind=k, source=s, archive=a, member=m, object=o, size=n)
            for (k, s, a, m, o), n in sorted(totals.items(), key=lambda item: [str(x) for x in item[0]])]


def linker_names(link):
    names = set()
    for row in link["symbols"]:
        if match := re.match(r"(?:PROVIDE(?:_HIDDEN)?\s*\(\s*)?([\w.$]+)\s*=", row["expression"]):
            names.add(match[1])
    return names


def attach_symbols(symbols, sections, parts, link, region_of, diag):
    by_section = defaultdict(list)
    for p in parts:
        by_section[p["section_id"]].append(p)
    defined_by_linker = linker_names(link)
    outside, linker_outside = 0, []
    for sym in symbols:
        idx = sym["section_id"]
        sec = sections[idx] if isinstance(idx, int) and idx < len(sections) else None
        locatable = sym["kind"] in ("function", "object", "marker", "other") and bool(sec and sec["alloc"])
        address, size = sym["address"], sym["size"]
        bounds = None
        owner = {}
        if locatable:
            inside = sec["vma"] <= address and address + size <= sec["vma"] + sec["size"]
            bounds = "inside" if inside else "outside"
            if not inside:
                if sym["name"] in defined_by_linker:
                    linker_outside.append(sym["name"])   # e.g. _estack = ORIGIN+LENGTH, not section memory
                else:
                    outside += 1
                locatable = False
            elif sym["name"] not in defined_by_linker:
                lo, hi = address, address + max(size, 1)
                hits = [p for p in by_section[idx] if p["address"] < hi and p["address"] + p["size"] > lo]
                keys = {owner_key(p) for p in hits}
                if len(keys) == 1 and hits[0]["kind"] == "input":
                    owner = hits[0]
        sym.update(locatable=locatable, bounds=bounds,
                   region=region_of(address) if locatable else None,
                   object=owner.get("object"), archive=owner.get("archive"), member=owner.get("member"),
                   source=owner.get("source"),
                   origin="linker" if sym["name"] in defined_by_linker else "MAP" if owner else "unknown",
                   lma=(sec["lma"] + address - sec["vma"] if locatable and bounds == "inside"
                        and sec["lma"] is not None else None))
    if linker_outside:
        diag.add("info", "linker-symbol-outside-section",
                 f"链接脚本符号 {linker_outside[:8]} 的地址不在其名义 Section 内，作为地址标记保留、不参与反查")
    if outside:
        diag.add("warning", "symbol-outside-section", f"{outside} 个符号的 [地址, 地址+大小) 超出其所属 Section")
