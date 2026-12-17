"""O04 report directory: report.html, profile.json, trace.perfetto.json, summary.md, metadata.json."""
import hashlib
from datetime import datetime, timezone
from pathlib import Path

from rosys import __version__
from rosys.bundle import strict_json, write_bundle
from .analyze import analyze
from .decode import decode
from .perfetto import dumps, export

TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "trace.html"
MAX_VIEW_CALLS = 200_000


def summary(p, errors):
    display=lambda value:f"{value:.2f}" if value is not None else "未知"
    rate=p["budget"].get("bytes_per_s")
    lines = [f"# O04 性能分析（来源：{p['source']}）", "",
             "**合成/宿主模拟数据，不是 MCU 实测。**" if p["source"].lower() != "measured" else "MCU 实测数据。", "",
             f"时钟 {p['clock_hz']} Hz；记录 {p['budget']['records']} 条，{display(rate)} B/s；"
             f"丢弃 {p['dropped_total']} 条；解码错误 {errors}；配对问题 {p['problems']}", "",
             "| 区间 | 次数 | 不完整 | 平均 µs | 最小 | 最大 | 独占平均 µs | 被抢占合计 µs | 已观测抢占小计 µs | 抢占观测覆盖（完整调用） |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for z, s in p["stats"].items():
        if s["count"]:
            observed=s["preempted_observed"]
            lines.append(f"| {z} | {s['count']} | {s['incomplete']} | {s['mean_us']:.2f} | {s['min_us']:.2f} | {s['max_us']:.2f} | "
                         f"{display(s['exclusive_mean_us'])} | {display(s['preempted_total_us'])} | "
                         f"{display(s['preempted_known_us'])} | {observed}/{s['count']} ({observed/s['count']:.2%}) |")
        else:
            lines.append(f"| {z} | 0 | {s['incomplete']} | — | — | — | — | — | — | 0/0 · 不适用 |")
    lines += ["", "覆盖率以完整调用次数为分母。不完整调用单列。存在未观测的完整调用时，抢占总量未知，已观测小计仍可用。"]
    if not p.get("common_time_axis",True):
        lines += ["", "缺少可关联多个包段的 SYNC。整体时间跨度和速率未知，Perfetto 按独立时间段导出。"]
    lines += ["", f"开销：{p['overhead']['note']}（每对 {p['overhead'].get('pair_cycles')} 周期）", ""]
    lines += [f"- {k}: {v}" for k, v in p["semantics"].items()]
    return "\n".join(lines) + "\n"


def build_bundle(stream, zone_names, out, source, overhead_cycles=None, link_bytes_per_s=None):
    decoded = decode(stream)
    if not decoded["packets"]:
        raise ValueError("流中没有有效的 rosys.prof/1 包")
    hz = {p["clock_hz"] for p in decoded["packets"]}
    if len(hz) != 1:
        raise ValueError(f"流中 clock_hz 不一致: {sorted(hz)}")
    profile = analyze(decoded["records"], zone_names, hz.pop(), source, overhead_cycles, link_bytes_per_s)
    profile["decode_errors"] = decoded["errors"]
    profile["dropped_total"] = max(profile["dropped_total"], max(p["dropped"] for p in decoded["packets"]))
    profile["input_sha256"] = hashlib.sha256(stream).hexdigest()
    trace = export(profile)
    view = dict(profile, calls=profile["calls"][:MAX_VIEW_CALLS], calls_truncated=len(profile["calls"]) > MAX_VIEW_CALLS,
                t0=trace["metadata"]["t0_cycles"])
    meta = dict(model=profile["model"], tool=__version__, generated_at=datetime.now(timezone.utc).isoformat(),
                source=source, input_sha256=profile["input_sha256"], clock_hz=profile["clock_hz"])
    local_traces = {} if profile["common_time_axis"] else {
        f"trace.segment-{s['id']}.perfetto.json": dumps(export(profile,time_segment=s["id"]))
        for s in profile["time_segments"][1:]}
    return write_bundle(out, {**local_traces, "profile.json": strict_json(profile, separators=(",", ":")),
                              "trace.perfetto.json": dumps(trace), "summary.md": summary(profile, decoded["errors"]),
                              "metadata.json": strict_json(meta, indent=2)}, template=TEMPLATE, doc=view)


def build_execution_bundle(raw, out):
    from .execution import read_execution
    profile = read_execution(raw)
    trace = export(profile)
    meta = {key: profile[key] for key in ("source", "experiment", "build", "project", "clock_domain", "input_sha256")}
    meta.update(model=profile["model"], execution_model=profile["execution_model"], tool=__version__,
                quality=dict(profile["quality"],coverage=profile["cpu"]["coverage"],unknown_us=profile["cpu"]["unknown"]),
                duration_us=profile["cpu"]["duration_us"], generated_at=datetime.now(timezone.utc).isoformat())
    return write_bundle(out, {"execution.json": raw.decode("utf-8"),
                              "profile.json": strict_json(profile, separators=(",", ":")),
                              "trace.perfetto.json": dumps(trace), "summary.md": summary(profile, {}),
                              "metadata.json": strict_json(meta, indent=2)}, template=TEMPLATE, doc=profile)
