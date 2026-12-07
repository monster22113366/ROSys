"""Read, look up and compare memory reports.

Lookup semantics (A15)
- A range [a, a+size) matches when a <= address < a+size.
- A zero-size entry (marker) matches only its exact address and is reported
  with ``exact=True``, separately from covering entries.
- Only locatable symbols (defined in an allocated section, not ABS/UNDEF/mapping)
  take part; non-allocated sections never match.
"""
import json
from collections import defaultdict
from pathlib import Path

from rosys import MODEL_VERSION
from rosys.contract import require

KIND_ORDER = {"region": 0, "section": 1, "module": 2, "symbol": 3}


def read_report(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} 不是合法 JSON: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path} 不是 UTF-8 文本") from exc
    return require("memory", value)


def _match(start, size, address):
    if start is None:
        return None
    if size == 0:
        return "exact" if start == address else None
    return "cover" if start <= address < start + size else None


def lookup(report, address, space="vma"):
    """Return covering sections/symbols plus exact zero-size markers, aliases included."""
    if space not in ("vma", "lma"):
        raise ValueError("space 应为 vma 或 lma")
    if not isinstance(address, int) or address < 0:
        raise ValueError("地址必须是非负整数")
    sections, markers, symbols = [], [], []
    for s in report["sections"]:
        if s["alloc"] and (how := _match(s.get(space), s["size"], address)):
            (sections if how == "cover" else markers).append(dict(s, exact=how == "exact"))
    key = "address" if space == "vma" else "lma"
    for s in report["symbols"]:
        if s.get("locatable") and (how := _match(s.get(key), s["size"], address)):
            symbols.append(dict(s, exact=how == "exact"))
    return {"address": address, "space": space, "sections": sections, "section_markers": markers,
            "symbols": symbols}


def module_identity(m):
    return [m.get("kind"), m.get("source"), m.get("archive"), m.get("member"), m.get("object")]


def comparison_index(report):
    """Group identities as multisets (A16/A17). Local symbols without a known owner never pair."""
    index = defaultdict(list)

    def add(kind, name, identity, size, addresses, detail=None, pairable=True):
        key = json.dumps([kind, *identity], separators=(",", ":"), ensure_ascii=False)
        index[key].append(dict(name=name, size=size, addresses=addresses, detail=detail, pairable=pairable))
    for r in report["regions"]:
        add("region", r["name"], [r["name"]], r["allocated"], [r["start"]],
            [r["declared"], r["capacity"], r["reserved"], r["occupied"]])
    seen = defaultdict(int)
    for s in report["sections"]:
        ordinal = seen[s["name"]]
        seen[s["name"]] += 1
        add("section", s["name"], [s["name"], ordinal], s["size"], [s["vma"], s["lma"]], [s["type"], s["alloc"]])
    starts = defaultdict(list)
    for p in report["contributions"]:
        starts[json.dumps([p["kind"], p["source"], p["archive"], p["member"], p["object"]])].append(p["address"])
    for m in report["modules"]:
        identity = module_identity(m)
        add("module", m["object"] or f"unknown ({m['kind']})", identity, m["size"],
            sorted(starts[json.dumps(identity)]))
    for s in report["symbols"]:
        local = s["binding"] == "STB_LOCAL"
        scope = [s.get("archive"), s.get("member"), s.get("object")] if local else None
        pairable = not local or s.get("object") is not None
        add("symbol", s["name"], [s["name"], "local" if local else "global", scope, s["table"]], s["size"],
            [s["address"], s.get("lma")], [s["type"], s["section"], s.get("kind"), s.get("locatable")],
            pairable)
    return {k: sorted(rows, key=lambda r: json.dumps(r, sort_keys=True)) for k, rows in index.items()}


def compatibility(before, after):
    notes = []
    chip = before["chip"] == after["chip"]
    if not chip:
        notes.append(f"芯片不同（{before['chip']} → {after['chip']}），区域差值仅供参考")
    partition = before.get("confirmed_partition") == after.get("confirmed_partition")
    if not partition:
        notes.append("已确认共享划分不同，容量与可用量口径不同")
    ld_a, ld_b = (report.get("metadata", {}).get("inputs", {}).get("ld", {}).get("sha256")
                  for report in (before, after))
    if ld_a != ld_b:
        notes.append("链接脚本指纹不同，核对容量与归属口径" if ld_a and ld_b else "有一侧缺少链接脚本身份")
    for side, r in (("基线", before), ("当前", after)):
        if not r.get("complete", True):
            notes.append(f"{side}报告统计不完整（存在 error 级诊断）")
    return dict(chip_equal=chip, partition_equal=partition, comparable=chip and partition and (not ld_a or not ld_b or ld_a == ld_b), notes=notes)


def diff_changes(old, new):
    changes = []
    for key in sorted(old.keys() | new.keys(), key=lambda k: (KIND_ORDER.get(json.loads(k)[0], 9), k)):
        a, b = old.get(key, []), new.get(key, [])
        if a == b:
            continue
        delta = sum(row["size"] for row in b) - sum(row["size"] for row in a)
        tags = []
        ambiguous = any(not r.get("pairable", True) for r in a + b) or (a and b and (len(a) != 1 or len(b) != 1))
        if not a or not b:
            tags.append("added" if b else "removed")
        elif ambiguous:
            tags.append("ambiguous-group")
        else:
            if a[0]["size"] != b[0]["size"]:
                tags.append("resized")
            if a[0]["addresses"] != b[0]["addresses"]:
                tags.append("moved")
            if a[0]["detail"] != b[0]["detail"]:
                tags.append("attributes")
        changes.append(dict(kind=json.loads(key)[0], key=key, name=(a or b)[0]["name"], changes=tags,
                            ambiguous=bool(ambiguous), delta=delta, before=a, after=b))
    return changes


def diff_report(before, after):
    for r in (before, after):
        if r.get("model") != MODEL_VERSION:
            raise ValueError(f"不兼容的报告版本 {r.get('model')!r}，需要 {MODEL_VERSION}；请用当前版本重新分析")
    return dict(model="rosys.memory-diff/1", compatibility=compatibility(before, after),
                changes=diff_changes(comparison_index(before), comparison_index(after)))


def diff(before, after):
    """Backward-compatible API: the list of changes only."""
    return diff_report(before, after)["changes"]
