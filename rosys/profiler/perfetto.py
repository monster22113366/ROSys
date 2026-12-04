"""Chrome JSON Trace Event export (loads in Perfetto UI / trace_processor).

Phases used: M (process/thread names), X (complete events), i (instant marks,
overflow), C (dropped counter). ts/dur in µs. One "thread" per exception context
(IPSR 0 = Thread mode). Incomplete calls are exported as instants, never as X.
"""
import json


def ctx_name(ctx):
    return "Thread mode" if ctx == 0 else f"Exception {ctx}" + (f" (IRQ{ctx - 16})" if ctx >= 16 else "")


def export(profile):
    hz = profile["clock_hz"]
    times = [c["begin"] for c in profile["calls"] if c.get("begin") is not None] + \
            [c["end"] for c in profile["calls"] if c.get("end") is not None]
    t0 = min(times) if times else 0
    us = lambda t: (t - t0) * 1e6 / hz
    ctxs = sorted({c["ctx"] for c in profile["calls"]} | {m["ctx"] for m in profile["marks"]})
    ev = [dict(ph="M", pid=1, tid=0, name="process_name", args=dict(name=f"MCU ({profile['source']})"))]
    for ctx in ctxs:
        ev.append(dict(ph="M", pid=1, tid=ctx, name="thread_name", args=dict(name=ctx_name(ctx))))
        ev.append(dict(ph="M", pid=1, tid=ctx, name="thread_sort_index", args=dict(sort_index=ctx)))
    for c in profile["calls"]:
        if c["complete"]:
            ev.append(dict(ph="X", pid=1, tid=c["ctx"], name=c["zone"], ts=round(us(c["begin"]), 3),
                           dur=round(us(c["end"]) - us(c["begin"]), 3),
                           args=dict(exclusive_us=round(c["exclusive"] * 1e6 / hz, 3), preempted_us=round(c["preempted"] * 1e6 / hz, 3))))
        else:
            t = c["begin"] if c.get("begin") is not None else c["end"]
            ev.append(dict(ph="i", s="t", pid=1, tid=c["ctx"], name=f"incomplete {c['zone']}", ts=round(us(t), 3),
                           args=dict(reason=c["reason"])))
    for m in profile["marks"]:
        ev.append(dict(ph="i", s="t", pid=1, tid=m["ctx"], name=m["zone"], ts=round(us(m["t"]), 3)))
    total = 0
    for o in profile["overflows"]:
        total += o["dropped"]
        ev.append(dict(ph="i", s="p", pid=1, tid=0, name="overflow", ts=round(us(o["t"]), 3), args=dict(dropped=o["dropped"])))
        ev.append(dict(ph="C", pid=1, tid=0, name="dropped_records", ts=round(us(o["t"]), 3), args=dict(total=total)))
    ev.sort(key=lambda e: (e.get("ts", -1), e["ph"] != "M"))
    return dict(traceEvents=ev, displayTimeUnit="ns",
                metadata=dict(model=profile["model"], source=profile["source"], clock_hz=hz, t0_cycles=t0))


def dumps(trace):
    return json.dumps(trace, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
