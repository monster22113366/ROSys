"""O02 orchestration: read inputs once, reconcile ELF/MAP, attribute bytes, account capacity."""
import json
import re
import shutil
import subprocess
from datetime import datetime, timezone

from rosys import MODEL_VERSION, __version__
from rosys.adapters.elf import read_elf
from rosys.adapters.gnu_map import parse_map
from rosys.adapters.project import ensure_unchanged, git_identity, load_inputs, source_index
from .intervals import clipped, length
from .attribution import attach_symbols, contributions, modules
from .query import comparison_index
from .reconcile import reconcile
from .regions import physical_regions, validate_chip


class Diagnostics(list):
    """Structured diagnostics; ``messages()`` keeps the legacy flat warning strings."""

    def add(self, level, code, message):
        self.append(dict(level=level, code=code, message=message))

    def messages(self):
        return [d["message"] for d in self if d["level"] in ("warning", "error")]


def demangle_symbols(symbols):
    names = sorted({row["name"] for row in symbols if re.fullmatch(r"_Z[A-Za-z0-9_.]+",row["name"])})
    program = shutil.which("arm-none-eabi-c++filt") or shutil.which("c++filt")
    if not names or not program:
        return
    result = subprocess.run([program,"--format=gnu-v3"],input="\n".join(names)+"\n", text=True,
                            capture_output=True, check=False, timeout=20)
    decoded=result.stdout.splitlines()
    if result.returncode==0 and len(decoded)==len(names):
        readable={name:label for name,label in zip(names,decoded) if name!=label}
        for symbol in symbols:
            if symbol["name"] in readable:
                symbol["display_name"]=readable[symbol["name"]]


def assemble(elf, link, chip, config, sources, object_dir, elf_path=None):
    identity = reconcile(elf, link, elf_path)
    diag = Diagnostics()
    physical = validate_chip(chip)
    for message in elf["warnings"]:
        diag.add("warning", "elf", message)
    sections = elf["sections"]
    parts = contributions(sections, link, sources, object_dir,
                          config.get("reserved_sections", ["._user_heap_stack"]), diag)
    regions, feasible = physical_regions(chip, config.get("confirmed_partition"), link["regions"],
                                         sections, elf["segments"], parts, diag)

    def region_of(address):
        return next((r["name"] for r in regions if address is not None
                     and r["start"] <= address < r["start"] + r["max"]), None)
    for sec in sections:
        sec.update(region=region_of(sec["vma"]) if sec["alloc"] else None,
                   image_region=region_of(sec["lma"]) if sec["alloc"] else None)
    attach_symbols(elf["symbols"], sections, parts, link, region_of, diag)
    for r in regions:
        # Aliases and overlapping symbols cover the same bytes once (A04).
        spans = [(s["address"], s["address"] + s["size"]) for s in elf["symbols"]
                 if s["locatable"] and s["size"] and s["region"] == r["name"]]
        r["symbol_union"] = length(clipped(spans, r["start"], r["start"] + r["max"]))
        r["symbol_sum"] = sum(b - a for a, b in spans)
    unknown_images = [s["name"] for s in sections if s["image"] == "unknown"]
    if unknown_images:
        diag.add("error", "image-unknown", f"{unknown_images} 的 Flash 镜像位置未知，镜像占用统计不完整")
    harmful = [u for u in link["unparsed"] if u["classification"] == "unknown" and u["phase"] == "layout"]
    if harmful:
        diag.add("warning", "map-unparsed-layout", f"{len(harmful)} 行布局区未解释文本可能影响归属，见 map.unparsed")
    if link["unparsed"]:
        diag.add("info", "map-unparsed", f"保留 {len(link['unparsed'])} 行未解释的 MAP 文本（分类见 map.unparsed）")
    if not elf["symbols"]:
        diag.add("warning", "no-symbols", "ELF 没有可浏览的符号")
    complete = not unknown_images and not any(d["level"] == "error" for d in diag)
    return dict(model=MODEL_VERSION, chip=chip["name"], physical_bytes=physical, complete=complete,
                shared=chip.get("shared"), confirmed_partition=config.get("confirmed_partition"),
                regions=regions, feasibility=feasible, sections=sections, segments=elf["segments"],
                symbols=elf["symbols"], contributions=parts, modules=modules(parts), map=link,
                identity=identity, diagnostics=diag, warnings=diag.messages())


def linker_declarations(script, regions):
    """Compare literal GNU ld MEMORY declarations, leaving expressions unevaluated."""
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", script, flags=re.S)
    block = re.search(r"\bMEMORY\s*\{([^}]*)\}", text)
    if not block:
        return dict(status="unverified", compared=[], mismatches=[])
    scalar = r"(0[xX][0-9a-fA-F]+|[0-9]+)\s*([KkMm]?)"
    entry = re.compile(rf"([\w.]+)\s*(?:\([^)]*\))?\s*:\s*(?:ORIGIN|ORG|o)\s*=\s*{scalar}\s*,\s*(?:LENGTH|LEN|l)\s*=\s*{scalar}(?=\s*(?:;|$|[\w.]+\s*(?:\([^)]*\))?\s*:))", re.M)
    def number(value, suffix):
        return int(value, 16 if value.lower().startswith("0x") else 10) * {"": 1, "k": 1024, "m": 1048576}[suffix.lower()]
    declarations = {n: (number(a, au), number(b, bu)) for n, a, au, b, bu in entry.findall(block[1])}
    mapped = {r["name"]: (r["start"], r["size"]) for r in regions}
    compared = sorted(declarations.keys() & mapped.keys())
    mismatches = [dict(region=n, ld=declarations[n], map=mapped.get(n))
                  for n in sorted(declarations) if declarations[n] != mapped.get(n)]
    state = "mismatch" if mismatches else "layout-consistent" if compared else "unverified"
    return dict(status=state, compared=compared, mismatches=mismatches, identity_proven=False, layout_source="MAP")


def analyze(project=None, *, elf=None, map_path=None, chip=None, root=None):
    """Read-only analysis. All paths may be Path objects. The report is strict-JSON serializable."""
    ctx = load_inputs(project, elf=elf, map_path=map_path, chip=chip, root=root)
    data = ctx["data"]
    binary = read_elf(data["elf"])
    demangle_symbols(binary["symbols"])
    sources, extra = {}, []
    if "compile_commands" in data:
        try:
            sources = source_index(data["compile_commands"], ctx["root"])
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            extra.append(f"编译数据库无效，源码归属保留 unknown: {exc}")
    try:
        chip_data = json.loads(data["chip"])
    except json.JSONDecodeError as exc:
        raise ValueError(f"芯片描述不是合法 JSON: {exc}") from exc
    report = assemble(binary, parse_map(data["map"].decode(errors="replace")), chip_data,
                      ctx["config"], sources, ctx["link_dir"], ctx["paths"]["elf"])
    if "ld" in data:
        relation = linker_declarations(data["ld"].decode(errors="replace"), report["map"]["regions"])
        report["ld_map"] = relation
        for item in relation["mismatches"]:
            report["diagnostics"].add("warning", "ld-map-mismatch",
                                      f"链接脚本与 MAP 的 {item['region']} 起点或容量不一致；本次布局使用 MAP")
        if relation["mismatches"]:
            report["complete"] = False
    for message in ctx["warnings"] + extra:
        report["diagnostics"].add("warning", "input", message)
    report["warnings"] = report["diagnostics"].messages()
    report["diagnostics"] = list(report["diagnostics"])
    ensure_unchanged(ctx["paths"], ctx["stats"])
    root = ctx["root"]
    report["metadata"] = dict(source="Static Analysis", tool=__version__, model=MODEL_VERSION,
                              analyzed_at=datetime.now(timezone.utc).isoformat(),
                              inputs=ctx["inputs"], project_root=str(root), project_name=root.name,
                              root_source=ctx["root_source"],
                              config_source=ctx["inputs"].get("project", {}).get("path", "CLI"),
                              git=git_identity(root), build_id=binary["build_id"], entry=binary["entry"],
                              machine=binary["machine"], elf_format=binary["format"],
                              compiler=binary["compiler"], warnings=report["warnings"])
    report["comparison"] = comparison_index(report)
    return report
