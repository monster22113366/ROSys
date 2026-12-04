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
        if typ == "begin":
            stack.append(dict(zone=r["zone"], ctx=r["arg"], begin=r["t"], children=0, preempted=0))
        elif typ == "end":
            if not stack or stack[-1]["zone"] != r["zone"]:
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
                                  parent=names(stack[-1]["zone"]) if stack else None, complete=complete,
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
        elif typ == "mark":
            marks.append(dict(t=r["t"], zone=names(r["zone"]), ctx=r["arg"]))
        elif (typ == "clock" and i + 1 < len(recs) and recs[i + 1]["type"] == "clock_data"
              and not discontinuity_before(r, recs[i + 1])):
            d = recs[i + 1]
            clocks.append(dict(t=r["t"], external_us=d["cycles"] | (d["zone"] << 32) | (d["arg"] << 48)))
            i += 1
        i += 1
    for f in stack:
        calls.append(dict(zone=names(f["zone"]), ctx=f["ctx"], begin=f["begin"], end=None, complete=False, reason="no-end"))
        problems["open_at_end"] += 1
    stats = {}
    us = 1e6 / clock_hz
    for zone in sorted({c["zone"] for c in calls}):
        done = [c for c in calls if c["zone"] == zone and c["complete"]]
        inc = [c["inclusive"] for c in done]
        exc = [c["exclusive"] for c in done]
        row = dict(zone=zone, count=len(done), incomplete=sum(1 for c in calls if c["zone"] == zone and not c["complete"]),
                   contexts=sorted({c["ctx"] for c in calls if c["zone"] == zone}))
        if inc:
            row.update(total_us=sum(inc) * us, min_us=min(inc) * us, max_us=max(inc) * us, mean_us=statistics.fmean(inc) * us,
                       p50_us=statistics.median(inc) * us, exclusive_total_us=sum(exc) * us, exclusive_mean_us=statistics.fmean(exc) * us,
                       preempted_total_us=sum(c["preempted"] for c in done) * us)
        stats[zone] = row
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
    sync = None
    if len(clocks) >= 2:
        a, b = clocks[0], clocks[-1]
        rate = (b["external_us"] - a["external_us"]) / ((b["t"] - a["t"]) / clock_hz) / 1e6 if b["t"] != a["t"] else None
        sync = dict(points=len(clocks), first=a, rate_ratio=rate,
                    note="外部时间 = first.external_us + (t − first.t)/clock_hz·1e6；与 O01 时间戳同源时可直接关联")
    return dict(model="rosys.profile/1", source=source, clock_hz=clock_hz, zones=list(zone_names), calls=calls, stats=stats,
                edges=[dict(parent=p, child=c, **v) for (p, c), v in sorted(edges.items())], marks=marks,
                overflows=overflows, dropped_total=sum(o["dropped"] for o in overflows), problems=dict(problems),
                clock_sync=sync, budget=budget,
                overhead=dict(pair_cycles=overhead_cycles,
                              pair_us=overhead_cycles * us if overhead_cycles is not None else None,
                              note="每对 begin/end 的观测开销；包含在被测区间内，未自动扣除"),
                semantics=dict(inclusive="包含任何中断抢占的墙钟周期", exclusive="扣除同上下文已插桩子区间及已插桩抢占区间；未插桩中断无法扣除",
                               incomplete="跨越丢弃或缺少 END 的调用不计入统计，也不补造事件"))


def to_us(profile, t):
    return (t - profile["_t0"]) * 1e6 / profile["clock_hz"]
