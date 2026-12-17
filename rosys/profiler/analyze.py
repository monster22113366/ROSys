"""Pair begin/end, unwrap CYCCNT, compute statistics. Real measurement vs synthetic is carried in metadata.

Unwrap uses authoritative SYNC and a conservative end-to-start counter boundary
test. Unexplained changes interrupt pairing and leave the last valid anchor intact.

Pairing uses one global LIFO stack (Cortex-M exception nesting is LIFO). After an
OVERFLOW or a packet discontinuity the host cannot know which BEGIN/END records
were lost. Every open frame becomes incomplete and the stack is cleared. An END
without a visible BEGIN does not contribute a duration. Nothing is fabricated.

Durations
- inclusive: end − begin (includes any preemption)
- preempted: time of instrumented zones from another context (different IPSR) nested inside
- exclusive: inclusive − instrumented children (same context) − preempted
"""
import math
import statistics
from collections import defaultdict

MASK32 = 1 << 32


def unwrap(records):
    """Unwrap independent contiguous packet runs, anchoring only with producer SYNC."""
    runs = []
    for i, record in enumerate(records):
        if not runs or discontinuity_before(records[i-1] if i else {},record):
            runs.append([])
        runs[-1].append(record)
    result, segments = [], []
    for segment, run in enumerate(runs):
        parsed, epoch, last, offset = [], 0, None, None
        for record in run:
            r = dict(record, time_segment=segment)
            parsed.append(r)
            cycles = r["cycles"]
            if r["type"] == "clock_data":
                continue
            sync = r["type"] == "sync"
            absolute = ((r["zone"] | (r["arg"] << 16))*MASK32+cycles) if sync else None
            candidate = epoch*MASK32+cycles
            if sync and (offset is not None or segment==0):
                candidate = absolute-(offset or 0)
            elif last is not None and candidate<last:
                low = last % MASK32
                if (low>=3*MASK32//4 and cycles<MASK32//4 and candidate+MASK32-last<MASK32//2
                        or sync and absolute>=MASK32 and 0<=candidate+MASK32-last<MASK32//2):
                    candidate+=MASK32
            if last is not None and candidate<last:
                r["time_quality"]="invalid-sync" if sync else "ambiguous-counter-order"
                continue
            if sync and offset is None:
                offset=absolute-candidate
            r["t"]=last=candidate
            epoch=candidate//MASK32
        timed=[r for r in parsed if "t" in r]
        if not timed:
            result.extend(parsed)
            continue
        anchored=offset is not None and timed[0]["t"]+offset>=0
        if anchored and segments and segments[-1]["anchored"] and timed[0]["t"]+offset<segments[-1]["end_cycles"]:
            anchored=False
        for r in timed:
            if anchored:
                r["t"]+=offset
        segments.append(dict(id=segment,anchored=anchored,start_cycles=timed[0]["t"],end_cycles=timed[-1]["t"]))
        result.extend(parsed)
    return result,segments


def discontinuity_before(previous, current):
    if current.get("discontinuity_before"):
        return True
    # Direct callers can supply packet numbers without decoder boundary markers.
    a, b = previous.get("packet"), current.get("packet")
    return a is not None and b is not None and b not in (a, (a + 1) & 0xFFFFFFFF)


def analyze(records, zone_names, clock_hz, source="measured", overhead_cycles=None, link_bytes_per_s=None):
    if not clock_hz:
        raise ValueError("clock_hz 无效（DWT 未就绪的数据不可换算时间）")
    recs, time_segments = unwrap(records)
    stack, calls, marks, overflows, clocks = [], [], [], [], []
    cut = defaultdict(list)         # loss reasons for open frames, most recent frame last
    problems = defaultdict(int)
    clock_segment = 0
    common_time_axis = len(time_segments)<=1 or all(run["anchored"] for run in time_segments)
    names = lambda z: zone_names[z] if z < len(zone_names) else f"zone{z}"

    def clear_open_frames(loss_reason):
        reason = f"open-across-{loss_reason}"
        for f in stack:
            calls.append(dict(zone=names(f["zone"]), ctx=f["ctx"], begin=f["begin"], end=None,
                              complete=False, reason=reason, time_segment=f["time_segment"]))
            cut[(f["zone"], f["ctx"])].append(loss_reason)
        if stack and loss_reason == "packet-gap":
            problems["open_across_packet_gap"] += len(stack)
        stack.clear()

    i = 0
    while i < len(recs):
        r = recs[i]
        typ = r["type"]
        if discontinuity_before(recs[i - 1] if i else {}, r):
            problems["packet_discontinuity"] += 1
            clear_open_frames("packet-gap")
            clock_segment += 1
        if r.get("time_quality"):
            problems["invalid_timestamp"] += 1
            clear_open_frames("invalid-timestamp")
            clock_segment += 1
            if typ=="begin":
                cut[(r["zone"],r["arg"])].append("invalid-timestamp")
            i += 1
            continue
        if typ == "begin":
            stack.append(dict(zone=r["zone"], ctx=r["arg"], begin=r["t"], children=0, preempted=0, time_segment=r["time_segment"]))
        elif typ == "end":
            if not stack or (stack[-1]["zone"], stack[-1]["ctx"]) != (r["zone"], r["arg"]):
                if stack:
                    clear_open_frames("mismatch")
                    problems["context_or_zone_mismatch"] += 1
                cut_ends = cut.get((r["zone"], r["arg"]))
                if cut_ends:
                    reason = f"end-of-frame-cut-by-{cut_ends.pop()}"
                else:
                    reason = "unmatched-end"
                problems[reason.replace("-", "_")] += 1
                calls.append(dict(zone=names(r["zone"]), ctx=r["arg"], begin=None, end=r["t"], complete=False,
                                  reason=reason,time_segment=r["time_segment"]))
            else:
                f = stack.pop()
                dur = r["t"] - f["begin"]
                complete = True
                calls.append(dict(zone=names(f["zone"]), ctx=f["ctx"], begin=f["begin"], end=r["t"], depth=len(stack),
                                  parent=names(stack[-1]["zone"]) if stack and stack[-1]["ctx"] == f["ctx"] else None,
                                  interrupts=names(stack[-1]["zone"]) if stack and stack[-1]["ctx"] != f["ctx"] else None,
                                  complete=complete,
                                  inclusive=dur if complete else None,
                                  exclusive=dur - f["children"] - f["preempted"] if complete else None,
                                  preempted=f["preempted"] if complete else None,
                                  reason=None,time_segment=f["time_segment"]))
                if stack:
                    if stack[-1]["ctx"] == f["ctx"]:
                        stack[-1]["children"] += dur
                    else:
                        for outer in reversed(stack):   # the interrupted (innermost other-context) zone
                            if outer["ctx"] != f["ctx"]:
                                outer["preempted"] += dur
                                break
        elif typ == "overflow":
            overflows.append(dict(t=r["t"], dropped=r["zone"], time_segment=r["time_segment"]))
            clear_open_frames("overflow")
            clock_segment += 1
        elif typ == "mark":
            marks.append(dict(t=r["t"], zone=names(r["zone"]), ctx=r["arg"], time_segment=r["time_segment"]))
        elif (typ == "clock" and i + 1 < len(recs) and recs[i + 1]["type"] == "clock_data"
              and not discontinuity_before(r, recs[i + 1])):
            d = recs[i + 1]
            clocks.append(dict(t=r["t"], segment=clock_segment, time_segment=r["time_segment"], external_us=d["cycles"] | (d["zone"] << 32) | (d["arg"] << 48)))
            i += 1
        elif typ.startswith("unknown"):
            problems["unrecognized_events"] += 1
            clear_open_frames("unrecognized-event")
            clock_segment += 1
        elif typ in ("clock", "clock_data"):
            problems["orphan_" + typ] += 1
        i += 1
    for f in stack:
        calls.append(dict(zone=names(f["zone"]), ctx=f["ctx"], begin=f["begin"], end=None, complete=False, reason="no-end", time_segment=f["time_segment"]))
        problems["open_at_end"] += 1
    us = 1e6 / clock_hz
    stats = call_stats(calls, us)
    edges = defaultdict(lambda: dict(count=0, total_us=0.0))
    for c in calls:
        if c["complete"] and c.get("parent"):
            e = edges[(c["parent"], c["zone"])]
            e["count"] += 1
            e["total_us"] += c["inclusive"] * us
    timed = [r["t"] for r in recs if "t" in r]
    t0 = min(timed,default=0) if common_time_axis else time_segments[0]["start_cycles"]
    span_s = (max(timed) - t0) / clock_hz if common_time_axis and timed else 0.0 if common_time_axis else None
    event_bytes = 8 * len(records)
    budget = dict(records=len(records), bytes=event_bytes, span_s=span_s,
                  bytes_per_s=event_bytes / span_s if span_s else None, link_bytes_per_s=link_bytes_per_s)
    if link_bytes_per_s and budget["bytes_per_s"]:
        budget["link_fraction"] = budget["bytes_per_s"] / link_bytes_per_s
    segments = defaultdict(list)
    for point in clocks:
        segments[point["segment"]].append(point)
    fits = []
    for points in segments.values():
        if len(points) < 2:
            continue
        first = points[0]
        xs = [(p["t"] - first["t"]) * us for p in points]
        ys = [p["external_us"] - first["external_us"] for p in points]
        if any(b <= a for a, b in zip(xs, xs[1:])) or any(b <= a for a, b in zip(ys, ys[1:])):
            problems["nonmonotonic_clock_anchors"] += 1
            continue
        fit = statistics.linear_regression(xs, ys)
        fits.append(dict(points=len(points), first=first, rate_ratio=fit.slope, offset_us=fit.intercept,
                         last_cycles=points[-1]["t"], max_error_us=max(abs(y - fit.intercept - fit.slope * x)
                                                                    for x, y in zip(xs, ys))))
    sync = (fits[0] | dict(segments=fits, external_domain="producer-declared",
                          note="external_us = first.external_us + offset_us + rate_ratio × (t − first.t) × 1e6 / clock_hz")
            if fits else None)
    return dict(model="rosys.profile/1", source=source, clock_hz=clock_hz, zones=list(zone_names), calls=calls, stats=stats,
                edges=[dict(parent=p, child=c, **v) for (p, c), v in sorted(edges.items())], marks=marks,
                overflows=overflows, dropped_total=sum(o["dropped"] for o in overflows), problems=dict(problems),
                clock_sync=sync, clock_anchors=clocks, t0=t0, time_segments=time_segments, common_time_axis=common_time_axis, budget=budget,
                overhead=dict(pair_cycles=overhead_cycles,
                              pair_us=overhead_cycles * us if overhead_cycles is not None else None,
                              note="每对 begin/end 的观测开销；包含在被测区间内，未自动扣除"),
                semantics=dict(inclusive="包含任何中断抢占的墙钟周期", exclusive="扣除同上下文已插桩子区间及已插桩抢占区间；未插桩中断无法扣除",
                               incomplete="跨越丢弃或缺少 END 的调用不计入统计，也不补造事件",
                               time="time_segment 标记连续包段。缺少可信 SYNC 时跨段时差未知，同段时差仍有效"))


def call_stats(calls, us):
    by_zone = defaultdict(list)
    for call in calls:
        by_zone[call["zone"]].append(call)
    stats = {}
    for zone, group in sorted(by_zone.items()):
        done = [call for call in group if call["complete"]]
        inc = sorted(call["inclusive"] for call in done)
        exc = [call["exclusive"] for call in done if call["exclusive"] is not None]
        preempted=[call["preempted"] for call in done if call.get("preempted") is not None]
        row = dict(zone=zone, count=len(done), incomplete=len(group) - len(done),
                   contexts=sorted({call["ctx"] for call in group}))
        if inc:
            row.update(total_us=sum(inc) * us, min_us=inc[0] * us, max_us=inc[-1] * us,
                       mean_us=statistics.fmean(inc) * us, p50_us=statistics.median(inc) * us,
                       p95_us=inc[math.ceil(.95 * len(inc)) - 1] * us,
                       p99_us=inc[math.ceil(.99 * len(inc)) - 1] * us,
                       exclusive_total_us=sum(exc)*us if len(exc)==len(done) else None,
                       exclusive_mean_us=statistics.fmean(exc)*us if exc and len(exc)==len(done) else None,
                       preempted_total_us=sum(preempted)*us if len(preempted)==len(done) else None,
                       preempted_known_us=sum(preempted)*us if preempted else None,
                       preempted_observed=len(preempted),preempted_unknown=len(done)-len(preempted))
        stats[zone] = row
    return stats


def to_us(profile, t):
    return (t - profile["_t0"]) * 1e6 / profile["clock_hz"]
