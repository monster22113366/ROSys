"""Decode and analyze explicit single-core observation records, independently of RPRF."""
import bisect
import hashlib
import json
import statistics
from collections import Counter, defaultdict

from .analyze import call_stats

MODEL = "rosys.execution/1"
SOURCES = {"Measured", "Synthetic", "Simulation"}
KINDS = {"task", "function", "isr", "idle", "unknown"}


def integer(value, label, minimum=0):
    if type(value) is not int or not minimum <= value <= 2**53 - 1:
        raise ValueError(f"{label} 须为安全整数 ≥ {minimum}")
    return value


def identifier(value, label):
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValueError(f"{label} 须为 1–128 字符")
    return value


def cpu_window(intervals, start, end):
    """Exact half-open intersection, counts in microseconds on the observation clock."""
    totals = Counter(busy=0, idle=0, unknown=0)
    objects = Counter()
    if end <= start:
        raise ValueError("观察窗口须具有正长度")
    index = bisect.bisect_right(intervals, start, key=lambda row: row["end_us"])
    covered = 0
    for i in range(index, len(intervals)):
        row = intervals[i]
        if row["start_us"] >= end:
            break
        duration = min(end, row["end_us"]) - max(start, row["start_us"])
        kind = row["kind"]
        covered += duration
        totals[kind if kind in ("idle", "unknown") else "busy"] += duration
        objects[(kind, row["context"], row["name"])] += duration
    duration = end - start
    totals["unknown"] += duration - covered
    known = duration - totals["unknown"]
    return dict(start_us=start, end_us=end, duration_us=duration, **totals, coverage=known / duration,
                utilization=totals["busy"] / duration if known == duration else None,
                lower=totals["busy"] / duration, upper=(duration - totals["idle"]) / duration,
                objects=[dict(kind=kind, context=c, name=n, us=us) for (kind, c, n), us in objects.items()])


def _timeline(rows, calls, start, end):
    intervals = []
    exclusive = Counter()
    cursor = start
    for row in rows:
        a = integer(row["start_us"], "区间起点")
        b = integer(row["end_us"], "区间终点")
        kind = row["kind"]
        name = identifier(row["name"], "执行对象")
        context = identifier(row["context"], "上下文")
        if a < cursor or b <= a or b > end or kind not in KINDS:
            raise ValueError("执行区间须有序、非空、互斥，且位于观察窗口内")
        if a > cursor:
            intervals.append(dict(start_us=cursor, end_us=a, kind="unknown", context="—", name="未观测"))
        target = row.get("call")
        if target is not None:
            call = calls.get(identifier(target, "调用 ID"))
            if (call is None or call["ctx"] != context or call["zone"] != name or
                    a < call["begin"] or b > call["end"] or kind not in {"function", "isr"}):
                raise ValueError(f"执行区间与调用 {target} 不一致")
            exclusive[target] += b - a
        intervals.append(dict(start_us=a, end_us=b, kind=kind, context=context, name=name, call=target))
        cursor = b
    if cursor < end:
        intervals.append(dict(start_us=cursor, end_us=end, kind="unknown", context="—", name="未观测"))
    return intervals, exclusive


def _calls(rows, start, end):
    calls = {}
    for row in rows:
        key = identifier(row["id"], "调用 ID")
        a = integer(row["start_us"], "调用起点")
        b = integer(row["end_us"], "调用终点")
        if key in calls or not start <= a < b <= end:
            raise ValueError("重复调用 ID 或非法调用范围")
        calls[key] = dict(id=key, zone=identifier(row["name"], "函数"), ctx=identifier(row["context"], "上下文"),
                          begin=a, end=b, inclusive=b-a, parent_id=row.get("parent"),
                          incomplete_reason=identifier(row["incomplete_reason"],"不完整原因") if row.get("incomplete_reason") else None,
                          preempted=integer(row["preempted_us"], "已观测抢占时间") if "preempted_us" in row else None)
    for call in calls.values():
        parent_id = call.pop("parent_id")
        if parent_id is None:
            continue
        parent = calls.get(identifier(parent_id, "父调用 ID"))
        if (parent is None or parent["ctx"] != call["ctx"] or
                not parent["begin"] <= call["begin"] < call["end"] <= parent["end"] or
                (parent["begin"], parent["end"]) == (call["begin"], call["end"])):
            raise ValueError("普通父调用须为同上下文严格包含区间")
        call["parent"] = parent["zone"]
    return calls


def _memory(pools, start, end):
    result = []
    ids = set()
    for pool in pools:
        key = identifier(pool["id"], "物理内存池 ID")
        if key in ids:
            raise ValueError(f"重复物理内存池 {key}")
        ids.add(key)
        raw_capacity = pool.get("capacity_bytes")
        capacity = integer(raw_capacity, "内存池容量", 1) if raw_capacity is not None else None
        method = pool["peak_method"]
        if method not in ("sampled", "high-water"):
            raise ValueError("峰值口径须为 sampled 或 high-water")
        samples = []
        peak = 0
        counters = {}
        previous = start - 1
        for row in pool["samples"]:
            t = integer(row["t_us"], "内存采样时间")
            used = integer(row["used_bytes"], "已用字节")
            reported = integer(row.get("peak_bytes", max(peak, used)), "最大字节")
            if not previous < t <= end or used > reported or (capacity is not None and reported > capacity) or reported < peak:
                raise ValueError(f"{key} 的采样顺序、容量或峰值不一致")
            if method == "high-water" and "peak_bytes" not in row:
                raise ValueError("high-water 须提供峰值")
            if method == "sampled" and reported != max(peak, used):
                raise ValueError("sampled 峰值须等于至今采样最大值")
            sample = dict(t_us=t, used_bytes=used, peak_bytes=reported)
            for field in ("allocations", "frees", "failures"):
                if field in row:
                    value = integer(row[field], field)
                    if value < counters.get(field, 0):
                        raise ValueError(f"{key} 的 {field} 计数下降")
                    counters[field] = sample[field] = value
            previous, peak = t, reported
            samples.append(sample)
        result.append(dict(id=key, name=identifier(pool["name"], "内存池名称"), capacity_bytes=capacity,
                           peak_method=method, samples=samples, latest=samples[-1] if samples else None))
    return result


def _realtime(tasks, start, end):
    result = []
    ids = set()
    for task in tasks:
        key = identifier(task["id"], "周期任务 ID")
        if key in ids:
            raise ValueError(f"重复周期任务 {key}")
        ids.add(key)
        period = integer(task["period_us"], "目标周期", 1)
        deadline = integer(task["deadline_us"], "截止时间", 1)
        samples = []
        previous = None
        for row in task["jobs"]:
            release = integer(row["release_us"], "释放时间")
            finish = integer(row["finish_us"], "完成时间")
            cpu = integer(row["cpu_us"], "任务 CPU 时间")
            response = finish - release
            if not start <= release <= finish <= end or cpu > response or previous is not None and release <= previous:
                raise ValueError(f"{key} 的周期样本不一致")
            delta = release - previous if previous is not None else None
            samples.append(dict(t_us=release, response_us=response, cpu_us=cpu, slack_us=deadline-response,
                                observed_period_us=delta,jitter_us=delta-period if delta is not None else None, missed=response > deadline))
            previous = release
        elapsed = samples[-1]["t_us"] - samples[0]["t_us"] if samples else 0
        missed = sum(s["missed"] for s in samples)
        response_values=sorted(s["response_us"] for s in samples)
        jitter_values=sorted(abs(s["jitter_us"]) for s in samples if s["jitter_us"] is not None)
        p95=lambda rows: rows[(len(rows)*95+99)//100-1] if rows else None
        missing=sum(max(0, (s["observed_period_us"]+period//2)//period-1) for s in samples if s["observed_period_us"] is not None)
        result.append(dict(id=key, period_us=period, deadline_us=deadline, samples=samples, count=len(samples),
                           frequency_hz=(len(samples)-1)*1e6/elapsed if elapsed else None,
                           missed=missed if samples else None, miss_fraction=missed/len(samples) if samples else None,
                           max_response_us=response_values[-1] if response_values else None,
                           p95_response_us=p95(response_values),p95_abs_jitter_us=p95(jitter_values),estimated_gap_cycles=missing,
                           mean_cpu_us=statistics.fmean(s["cpu_us"] for s in samples) if samples else None))
    return result


def analyze_execution(data):
    if not isinstance(data, dict) or data.get("model") != MODEL or data.get("unit") != "us":
        raise ValueError("要求 rosys.execution/1，时间单位 us")
    source = data.get("source")
    if source not in SOURCES:
        raise ValueError("未知数据来源")
    start, end = (integer(data["window"][key], key) for key in ("start_us", "end_us"))
    if end <= start:
        raise ValueError("观察窗口须具有正长度")
    identity = {key: identifier(data[key], key) for key in ("experiment", "build", "project", "clock_domain")}
    calls = _calls(data.get("calls", []), start, end)
    intervals, exclusive = _timeline(data["intervals"], calls, start, end)
    # An unknown span makes an intersecting lifecycle incomplete. Only complete
    # calls enter the rank/quantiles, while proven interval time remains in CPU totals.
    unknown = [row for row in intervals if row["kind"] == "unknown"]
    edges = defaultdict(lambda: dict(count=0, total_us=0))
    for key, call in calls.items():
        a, b = call["begin"], call["end"]
        i = bisect.bisect_right(unknown, a, key=lambda row: row["end_us"])
        reason=call.pop("incomplete_reason")
        if i<len(unknown) and unknown[i]["start_us"]<b and not reason:
            reason="unknown-coverage"
        call.update(complete=reason is None, exclusive=exclusive[key], reason=reason)
        if call["preempted"] is not None and call["preempted"] + call["exclusive"] > call["inclusive"]:
            raise ValueError("调用抢占与独占之和超过墙钟生命周期")
        if call["complete"] and call.get("parent"):
            edge = edges[call["parent"], call["zone"]]
            edge["count"] += 1
            edge["total_us"] += call["inclusive"]
    quality = data.get("quality", {})
    if not isinstance(quality, dict):
        raise ValueError("quality 须为对象")
    dropped = integer(quality.get("dropped", 0), "丢弃数") if "dropped" in quality else None
    sync_error = integer(quality["sync_error_us"], "对齐误差") if quality.get("sync_error_us") is not None else None
    cpu = cpu_window(intervals, start, end)
    bin_width = max(1, (end - start + 239) // 240)
    buckets = [cpu_window(intervals, a, min(end, a+bin_width)) for a in range(start, end, bin_width)]
    return dict(model="rosys.profile/1", execution_model=MODEL, source=source, **identity,
                clock_hz=1_000_000, t0=start, calls=list(calls.values()), zones=sorted({c["zone"] for c in calls.values()}),
                stats=call_stats(calls.values(), 1),
                edges=[dict(parent=p, child=c, **v) for (p, c), v in sorted(edges.items())],
                cpu=cpu, intervals=intervals, cpu_trend=[{k:v for k,v in b.items() if k != "objects"} for b in buckets],
                memory=_memory(data.get("memory", []), start, end),
                realtime=_realtime(data.get("tasks", []), start, end),
                quality=dict(sync_error_us=sync_error, dropped=dropped),
                problems=dict(incomplete_calls=sum(not c["complete"] for c in calls.values())),
                overflows=[], marks=[], dropped_total=dropped,
                budget=dict(records=len(data["intervals"]), span_s=(end-start)/1e6),
                overhead=dict(note="未提供 MCU 插桩开销"), semantics=dict(
                    inclusive="墙钟生命周期，含子调用和抢占", exclusive="调用 ID 对应的单核实际执行区间总和",
                    preempted="生产者明确标识的直接抢占时长", intervals="单核、左闭右开、时间单位 µs；空缺标为未知",
                    deadline="响应时间为完成减释放，响应时间超过截止时间记违约"))


def read_execution(raw):
    try:
        profile = analyze_execution(json.loads(raw))
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError(f"执行数据字段缺失或格式错误: {exc}") from exc
    profile["input_sha256"] = hashlib.sha256(raw).hexdigest()
    return profile
