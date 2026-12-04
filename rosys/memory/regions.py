"""Physical capacity, linker declarations and occupancy per chip window.

Vocabulary used in the model (A11/A12):
- capacity: physical bytes of a region. ``capacity_status`` says whether it is
  'fixed' (datasheet), 'confirmed' (shared-pool split confirmed by the project)
  or 'unknown' (shared-pool split not confirmed; only [min, max] is known).
- declared: union of GNU ld MEMORY declarations attached to the region.
- allocated: union of section VMA and LMA ranges.
- occupied: allocated plus PT_LOAD file/memory ranges (alignment holes a loader
  touches). ``reserved`` and ``fill`` are subsets of occupied.
- unallocated: static bytes inside declarations and inside the *guaranteed*
  capacity that nothing occupies. It is not runtime free memory: heap and stack
  usage at run time are not observable from ELF/MAP.
"""
from .intervals import clipped, length, merge, metrics, subtract


def validate_chip(chip):
    """Check a chip description for internal consistency (A13). Returns physical bytes."""
    problems = []
    if not isinstance(chip.get("name"), str):
        problems.append("name 缺失")
    regions = chip.get("regions")
    if not isinstance(regions, list) or not regions:
        raise ValueError("芯片配置缺少 regions")
    shared = chip.get("shared")
    names = set()
    fixed_total = 0
    for r in regions:
        name = r.get("name")
        if not isinstance(name, str) or name in names:
            problems.append(f"区域名无效或重复: {name!r}")
        names.add(name)
        if not isinstance(r.get("start"), int) or r["start"] < 0:
            problems.append(f"{name}: start 必须是非负整数（B 地址）")
        has_cap, has_fixed = "capacity" in r, "fixed" in r
        if has_cap == has_fixed:
            problems.append(f"{name}: capacity 与 fixed 必须且只能出现一个")
        value = r.get("capacity", r.get("fixed"))
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            problems.append(f"{name}: 容量必须是正整数（B）")
        if has_fixed:
            fixed_total += value if isinstance(value, int) else 0
    shared_names = {r["name"] for r in regions if "fixed" in r}
    if shared_names and not shared:
        problems.append("存在 fixed 区域但缺少 shared 池描述")
    if shared:
        pool, options = shared.get("pool"), shared.get("options")
        if not isinstance(pool, int) or pool < 0:
            problems.append("shared.pool 必须是非负整数")
        if not isinstance(options, list) or not options:
            problems.append("shared.options 不能为空")
            options = []
        fixed = {r["name"]: r["fixed"] for r in regions if "fixed" in r and isinstance(r["fixed"], int)}
        for i, option in enumerate(options):
            if not isinstance(option, dict) or set(option) != shared_names:
                problems.append(f"shared.options[{i}] 必须恰好给出 {sorted(shared_names)}")
                continue
            if any(not isinstance(v, int) or v <= 0 for v in option.values()):
                problems.append(f"shared.options[{i}] 容量必须是正整数")
                continue
            if isinstance(pool, int) and sum(option.values()) != fixed_total + pool:
                problems.append(f"shared.options[{i}] 合计 {sum(option.values())} ≠ 固定量 {fixed_total} + 共享池 {pool}")
            for name, value in option.items():
                if value < fixed.get(name, 0):
                    problems.append(f"shared.options[{i}].{name} 小于固定量")
    if problems:
        raise ValueError("芯片配置不一致: " + "; ".join(problems))
    windows = []
    for r in regions:
        sizes = [o[r["name"]] for o in (shared or {}).get("options", [])] if "fixed" in r else [r["capacity"]]
        windows.append((r["start"], r["start"] + max(sizes)))
    if metrics(windows)["overlap"]:
        raise ValueError("芯片配置包含重叠的物理地址窗口")
    return sum(r.get("capacity", 0) for r in regions) + fixed_total + ((shared or {}).get("pool") or 0)


def _ranges(rows, addr, size):
    return [(r[addr], r[addr] + r[size]) for r in rows if r.get(addr) is not None and r[size]]


def physical_regions(chip, partition, declarations, sections, segments, parts, diag):
    shared = chip.get("shared") or {}
    options = shared.get("options", [])
    if partition is not None and partition not in options:
        raise ValueError("非法的已确认 ITCM/AXI 划分（单位为字节）；必须与 shared.options 之一完全一致")
    spaces = []
    for r in chip["regions"]:
        if "fixed" in r:
            sizes = [o[r["name"]] for o in options]
            status = "confirmed" if partition else "unknown"
            capacity = partition[r["name"]] if partition else None
        else:
            sizes, status, capacity = [r["capacity"]], "fixed", r["capacity"]
        spaces.append(dict(name=r["name"], start=r["start"], capacity=capacity, capacity_status=status,
                           min=min(sizes), max=max(sizes), shared="fixed" in r, declarations=[]))

    # Declarations are matched by overlap, not by start address (A11).
    for d in declarations:
        span = (d["start"], d["start"] + d["size"])
        hits = [r for r in spaces if clipped([span], r["start"], r["start"] + r["max"])]
        if not hits:
            diag.add("warning", "declaration-unmatched", f"链接区域 {d['name']} [{span[0]:#x}, {span[1]:#x}) 不在任何芯片窗口内")
            continue
        covered = sum(length(clipped([span], r["start"], r["start"] + r["max"])) for r in hits)
        crossing = len(hits) > 1 or covered != d["size"]
        if crossing:
            diag.add("warning", "declaration-crosses-region",
                     f"链接区域 {d['name']} 跨越芯片窗口或超出窗口 {d['size'] - covered} B；仅按与各窗口的交集计入")
        for r in hits:
            (a, b), = clipped([span], r["start"], r["start"] + r["max"])
            r["declarations"].append(dict(name=d["name"], start=a, size=b - a, crossing=crossing))

    allocated = [s for s in sections if s["alloc"] and s["size"]]
    runtime, image = _ranges(allocated, "vma", "size"), _ranges(allocated, "lma", "size")
    load_file, load_mem = _ranges(segments, "lma", "filesz"), _ranges(segments, "vma", "memsz")
    reserve = _ranges([p for p in parts if p["kind"] == "reserved"], "address", "size")
    fill = _ranges([p for p in parts if p["kind"] == "fill"], "address", "size")
    everything = runtime + image + load_file + load_mem
    for r in spaces:
        start, end = r["start"], r["start"] + r["max"]

        def local(items):
            return metrics(clipped(items, start, end))
        occupied = local(everything)
        r.update(runtime=local(runtime), image=local(image), segment_file=local(load_file),
                 segment_memory=local(load_mem), reserved=local(reserve)["union"], fill=local(fill)["union"],
                 allocated=local(runtime + image)["union"], occupied=occupied["union"])
        decl = merge((d["start"], d["start"] + d["size"]) for d in r["declarations"])
        r["declared"] = length(decl)
        guaranteed = r["capacity"] if r["capacity"] is not None else r["min"]
        safe = clipped(decl, start, start + guaranteed)
        r["unallocated"] = length(subtract(safe, occupied["intervals"]))
        r["occupied_end"] = occupied["intervals"][-1][1] - start if occupied["intervals"] else 0
        outside_decl = length(subtract(occupied["intervals"], decl))
        r["outside_declarations"] = outside_decl
        if outside_decl:
            diag.add("warning", "occupied-outside-declaration", f"{r['name']}: {outside_decl} B 占用不在链接器声明内")
        beyond = length(clipped(occupied["intervals"], start + guaranteed, end))
        r["over_capacity"] = beyond if r["capacity_status"] != "unknown" else 0
        if beyond and r["capacity_status"] != "unknown":
            diag.add("error", "over-capacity",
                     f"{r['name']}: {beyond} B 占用超出{'已确认' if r['capacity_status'] == 'confirmed' else '物理'}容量 {guaranteed} B")
        decl_beyond = length(clipped(decl, start + guaranteed, end))
        if decl_beyond:
            diag.add("warning", "declaration-beyond-capacity",
                     f"{r['name']}: 链接声明有 {decl_beyond} B 超出{'已知' if r['capacity'] is not None else '所有合法划分均保证的'}容量")
    for a, b in metrics(everything)["intervals"]:
        inside = sum(length(clipped([(a, b)], r["start"], r["start"] + r["max"])) for r in spaces)
        if inside != b - a:
            diag.add("error", "outside-chip", f"地址区间 {a:#x}..{b:#x} 有 {b - a - inside} B 超出芯片窗口")
    return spaces, feasibility(spaces, options, partition, diag)


def feasibility(spaces, options, partition, diag):
    """Joint check of the shared pool (A10): one option must satisfy every shared region at once.

    Taking each region's maximum separately would accept an impossible split
    (for example ITCM at its maximum while AXI also uses its maximum).
    """
    shared = [r for r in spaces if r["shared"]]
    if not shared:
        return dict(applicable=False, options=[], feasible=[])
    rows = []
    for i, option in enumerate(options):
        reasons = [f"{r['name']} 占用到 +{r['occupied_end']} B，超过该划分的 {option[r['name']]} B"
                   for r in shared if r["occupied_end"] > option[r["name"]]]
        rows.append(dict(index=i, option=option, feasible=not reasons, reasons=reasons))
    feasible = [row["index"] for row in rows if row["feasible"]]
    if not feasible:
        diag.add("error", "no-feasible-partition", "没有任何一个合法共享划分能同时容纳 " +
                 "、".join(r["name"] for r in shared) + " 的现有占用")
    if partition is not None and options.index(partition) not in feasible:
        diag.add("error", "confirmed-partition-infeasible", "已确认的共享划分无法容纳现有占用")
    return dict(applicable=True, confirmed=partition, options=rows, feasible=feasible)
