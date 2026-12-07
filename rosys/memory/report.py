"""summary.md and the atomic four-file report directory (A20)."""
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "report.html"
REPORT_FILES = ("report.html", "memory.json", "summary.md", "metadata.json")
MARKER = "__ROSYS_EMBEDDED_JSON__"
# JSON-compatible escapes for markup characters (written as code points to avoid editor unescaping).
HTML_ESCAPES = {ord(c): "\\u%04x" % ord(c) for c in "<>&"}


def dumps(value, **kw):
    """Strict JSON: NaN/Infinity are rejected everywhere ROSys writes JSON."""
    return json.dumps(value, ensure_ascii=False, allow_nan=False, **kw)


def summary(report):
    labels = {"fixed": "", "confirmed": "（已确认）", "unknown": ""}
    rows = [f"# {report['metadata']['project_name']} · {report['chip']}", "",
            f"物理总量 {report['physical_bytes']} B（共享池计一次）。所有列以 B 为单位。"
            f"统计{'完整' if report.get('complete') else '不完整，见诊断'}。", "",
            "| 区域 | 容量 / 合法范围 | 声明 | Section 并集 | 含 PT_LOAD 占用 | 其中预留 | 声明内静态未分配 |",
            "|---|---:|---:|---:|---:|---:|---:|"]
    for r in report["regions"]:
        capacity = (f"{r['capacity']}{labels[r['capacity_status']]}" if r["capacity"] is not None
                    else f"未确认 ({r['min']}–{r['max']})")
        rows.append(f"| {r['name']} | {capacity} | {r['declared']} | {r['allocated']} | "
                    f"{r['occupied']} | {r['reserved']} | {r['unallocated']} |")
    feas = report.get("feasibility") or {}
    rows += ["", "共享划分未确认时，未分配列只计算所有合法划分都能保证的容量；它不是运行时可用内存。"]
    if feas.get("applicable"):
        ok = [r["option"] for r in feas["options"] if r["feasible"]]
        rows.append(f"可同时容纳现有占用的共享划分：{len(ok)}/{len(feas['options'])} — " +
                    "; ".join(" / ".join(f"{k} {v}" for k, v in o.items()) for o in ok))
    ident = report.get("identity") or {}
    if ident:
        rows += ["", f"ELF/MAP 身份：{ident['status']}（proven={str(ident['proven']).lower()}）。{ident.get('note', '')}"]
    rows += ["", "## 诊断", ""]
    rows += [f"- [{d['level']}] {d['code']}: {d['message']}" for d in report.get("diagnostics", [])] or ["- 无"]
    return "\n".join(rows) + "\n"


def render(report, template):
    if template.count(MARKER) != 1:
        raise ValueError("报告模板的数据插槽无效")
    data = json.dumps(report, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    # Inside <script type="application/json"> only '<' could end the element; escape all markup chars.
    return template.replace(MARKER, data.translate(HTML_ESCAPES))


def _resolve_target(report, out):
    root = Path(report["metadata"]["project_root"]).resolve()
    report_root = root / "memory_reports"
    if out is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        target = (report_root / stamp)
        if report_root.exists() and report_root.resolve() != report_root:
            raise ValueError("默认报告目录 memory_reports 是指向外部的符号链接，拒绝写入")
        return target.resolve()
    given = Path(out)
    if given.is_symlink():
        raise FileExistsError(f"输出路径是符号链接，拒绝写入: {given}")
    target = given.resolve()
    allowed = (report_root, root / "rosys_data" / "memory_reports")
    if target.is_relative_to(root) and not any(target != base and target.is_relative_to(base) for base in allowed):
        raise ValueError("被观测工程内的输出须位于 memory_reports 或 rosys_data/memory_reports 的子目录")
    return target


def write_report(report, out=None, template=None):
    """Publish report.html, memory.json, summary.md and metadata.json atomically into a new directory."""
    template_path = Path(template) if template else TEMPLATE
    if not template_path.is_file():
        raise FileNotFoundError("缺少预构建模板 rosys/assets/report.html。运行项目内 npm run build 后重试")
    target = _resolve_target(report, out)
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"输出目录已存在: {target}")
    html = render(report, template_path.read_text(encoding="utf-8"))   # fail before touching disk
    payload = {"memory.json": dumps(report, separators=(",", ":")),
               "metadata.json": dumps(report["metadata"], separators=(",", ":")),
               "summary.md": summary(report), "report.html": html}
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".rosys-", dir=target.parent))
    try:
        for name in REPORT_FILES:
            with open(stage / name, "w", encoding="utf-8") as fh:
                fh.write(payload[name])
                fh.flush()
                os.fsync(fh.fileno())
        os.rename(stage, target)           # atomic on one filesystem; fails if target appeared meanwhile
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return target
