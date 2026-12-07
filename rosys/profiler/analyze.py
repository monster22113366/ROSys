"""Pair begin/end, unwrap CYCCNT, compute statistics. Real measurement vs synthetic is carried in metadata.

Unwrap: each record's 64-bit time = epoch·2^32 + cycles, where the epoch advances when
the counter decreases or a SYNC record announces it. Valid while consecutive records are
< 2^32 cycles apart; SYNC from rosys_prof_tick keeps idle gaps decodable.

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
    epoch, last = 0, None
    out = []
    for r in records:
        if r["type"] == "sync":
            epoch = max(epoch, r["zone"] | (r["arg"] << 16))   # authoritative when present
            last = r["cycles"]
            out.append(dict(r, t=epoch * MASK32 + r["cycles"]))
            continue
        if r["type"] == "clock_data":
            out.append(dict(r))
            continue
        if last is not None and r["cycles"] < last:
            epoch += 1
        last = r["cycles"]
        out.append(dict(r, t=epoch * MASK32 + r["cycles"]))
    return out


def discontinuity_before(previous, current):
    if current.get("discontinuity_before"):
        return True
    # Direct callers can supply packet numbers without decoder boundary markers.
    a, b = previous.get("packet"), current.get("packet")
    return a is not None and b is not None and b not in (a, (a + 1) & 0xFFFFFFFF)


def analyze(records, zone_names, clock_hz, source="measured", overhead_cycles=None, link_bytes_per_s=None):
    if not clock_hz:
        raise ValueError("clock_hz 无效（DWT 未就绪的数据不可换算时间）")
    recs = unwrap(records)
    stack, calls, marks, overflows, clocks = [], [], [], [], []
    cut = defaultdict(list)         # loss reasons for open frames, most recent frame last
    problems = defaultdict(int)
    clock_segment = 0
    names = lambda z: zone_names[z] if z < len(zone_names) else f"zone{z}"

    def clear_open_frames(loss_reason):
        reason = f"open-across-{loss_reason}"
        for f in stack:
            calls.append(dict(zone=names(f["zone"]), ctx=f["ctx"], begin=f["begin"], end=None,
                              complete=False, reason=reason))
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
        if typ == "begin":
            stack.append(dict(zone=r["zone"], ctx=r["arg"], begin=r["t"], children=0, preempted=0))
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
                                  reason=reason))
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
                                  reason=None))
                if stack:
                    if stack[-1]["ctx"] == f["ctx"]:
                        stack[-1]["children"] += dur
                    else:
                        for outer in reversed(stack):   # the interrupted (innermost other-context) zone
                            if outer["ctx"] != f["ctx"]:
                                outer["preempted"] += dur
                                break
        elif typ == "overflow":
            overflows.append(dict(t=r["t"], dropped=r["zone"]))
            clear_open_frames("overflow")
            clock_segment += 1
        elif typ == "mark":
            marks.append(dict(t=r["t"], zone=names(r["zone"]), ctx=r["arg"]))
        elif (typ == "clock" and i + 1 < len(recs) and recs[i + 1]["type"] == "clock_data"
              and not discontinuity_before(r, recs[i + 1])):
            d = recs[i + 1]
            clocks.append(dict(t=r["t"], segment=clock_segment, external_us=d["cycles"] | (d["zone"] << 32) | (d["arg"] << 48)))
            i += 1
        elif typ.startswith("unknown"):
            problems["unrecognized_events"] += 1
            clear_open_frames("unrecognized-event")
            clock_segment += 1
        elif typ in ("clock", "clock_data"):
            problems["orphan_" + typ] += 1
        i += 1
    for f in stack:
        calls.append(dict(zone=names(f["zone"]), ctx=f["ctx"], begin=f["begin"], end=None, complete=False, reason="no-end"))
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
    span_s = (max(timed) - min(timed)) / clock_hz if len(timed) > 1 else 0.0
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
                clock_sync=sync, clock_anchors=clocks, t0=min(timed, default=0), budget=budget,
                overhead=dict(pair_cycles=overhead_cycles,
                              pair_us=overhead_cycles * us if overhead_cycles is not None else None,
                              note="每对 begin/end 的观测开销；包含在被测区间内，未自动扣除"),
                semantics=dict(inclusive="包含任何中断抢占的墙钟周期", exclusive="扣除同上下文已插桩子区间及已插桩抢占区间；未插桩中断无法扣除",
                               incomplete="跨越丢弃或缺少 END 的调用不计入统计，也不补造事件"))


def call_stats(calls, us):
    by_zone = defaultdict(list)
    for call in calls:
        by_zone[call["zone"]].append(call)
    stats = {}
    for zone, group in sorted(by_zone.items()):
        done = [call for call in group if call["complete"]]
        inc = sorted(call["inclusive"] for call in done)
        exc = [call["exclusive"] for call in done]
        row = dict(zone=zone, count=len(done), incomplete=len(group) - len(done),
                   contexts=sorted({call["ctx"] for call in group}))
        if inc:
            row.update(total_us=sum(inc) * us, min_us=inc[0] * us, max_us=inc[-1] * us,
                       mean_us=statistics.fmean(inc) * us, p50_us=statistics.median(inc) * us,
                       p95_us=inc[math.ceil(.95 * len(inc)) - 1] * us,
                       p99_us=inc[math.ceil(.99 * len(inc)) - 1] * us,
                       exclusive_total_us=sum(exc) * us, exclusive_mean_us=statistics.fmean(exc) * us,
                       preempted_total_us=sum(call["preempted"] for call in done if call["preempted"] is not None) * us)
        stats[zone] = row
    return stats


def to_us(profile, t):
    return (t - profile["_t0"]) * 1e6 / profile["clock_hz"]
