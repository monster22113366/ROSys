"""Chrome JSON Trace Event export (loads in Perfetto UI / trace_processor).

Phases used: M (process/thread names), X (complete events), i (instant marks,
overflow), C (dropped counter). ts/dur in µs. One "thread" per exception context
(IPSR 0 = Thread mode). Incomplete calls are exported as instants, never as X.
"""
import json


def ctx_name(ctx):
    if isinstance(ctx, str):
        return ctx
    return "Thread mode" if ctx == 0 else f"Exception {ctx}" + (f" (IRQ{ctx - 16})" if ctx >= 16 else "")


def export(profile, time_segment=None):
    if profile.get("execution_model") and "intervals" in profile:
        return export_cpu(profile)
    segments = profile.get("time_segments", [])
    if time_segment is None and not profile.get("common_time_axis",True):
        time_segment=segments[0]["id"]
    if time_segment is not None:
        segment=next(s for s in segments if s["id"]==time_segment)
        profile={**profile,"t0":segment["start_cycles"], **{
            key:[row for row in profile[key] if row["time_segment"]==time_segment]
            for key in ("calls","marks","overflows")}}
    hz = profile["clock_hz"]
    times = [c["begin"] for c in profile["calls"] if c.get("begin") is not None] + \
            [c["end"] for c in profile["calls"] if c.get("end") is not None]
    t0 = profile.get("t0", min(times) if times else 0)
    us = lambda t: (t - t0) * 1e6 / hz
    ctxs = sorted({c["ctx"] for c in profile["calls"]} | {m["ctx"] for m in profile["marks"]})
    tids = {ctx: ctx if isinstance(ctx, int) else i + 1 for i, ctx in enumerate(ctxs)}
    ev = [dict(ph="M", pid=1, tid=0, name="process_name", args=dict(name=f"MCU ({profile['source']})"))]
    for ctx in ctxs:
        ev.append(dict(ph="M", pid=1, tid=tids[ctx], name="thread_name", args=dict(name=ctx_name(ctx))))
        ev.append(dict(ph="M", pid=1, tid=tids[ctx], name="thread_sort_index", args=dict(sort_index=tids[ctx])))
    for c in profile["calls"]:
        if c["complete"]:
            ev.append(dict(ph="X", pid=1, tid=tids[c["ctx"]], name=c["zone"], ts=round(us(c["begin"]), 3),
                           dur=round(us(c["end"]) - us(c["begin"]), 3),
                           args=dict(exclusive_us=round(c["exclusive"] * 1e6 / hz, 3), preempted_us=round(c["preempted"] * 1e6 / hz, 3) if c["preempted"] is not None else None)))
        else:
            t = c["begin"] if c.get("begin") is not None else c["end"]
            ev.append(dict(ph="i", s="t", pid=1, tid=tids[c["ctx"]], name=f"incomplete {c['zone']}", ts=round(us(t), 3),
                           args=dict(reason=c["reason"])))
    for m in profile["marks"]:
        ev.append(dict(ph="i", s="t", pid=1, tid=tids[m["ctx"]], name=m["zone"], ts=round(us(m["t"]), 3)))
    total = 0
    for o in profile["overflows"]:
        total += o["dropped"]
        ev.append(dict(ph="i", s="p", pid=1, tid=0, name="overflow", ts=round(us(o["t"]), 3), args=dict(dropped=o["dropped"])))
        ev.append(dict(ph="C", pid=1, tid=0, name="dropped_records", ts=round(us(o["t"]), 3), args=dict(total=total)))
    ev.sort(key=lambda e: (e.get("ts", -1), e["ph"] != "M"))
    return dict(traceEvents=ev, displayTimeUnit="ns",
                metadata=dict(model=profile["model"], source=profile["source"], clock_hz=hz, t0_cycles=t0, common_time_axis=profile.get("common_time_axis",True),
                              time_segment=time_segment))


def export_cpu(profile):
    """Single-track trace for the exact mutually exclusive intervals."""
    t0 = profile["t0"]
    events = [
        dict(ph="M", pid=1, tid=0, name="process_name",
             args=dict(name=f"{profile['project']} · {profile['experiment']}")),
        dict(ph="M", pid=1, tid=1, name="thread_name", args=dict(name="CPU 0 · Exclusive execution")),
    ]
    events.extend(dict(ph="X", pid=1, tid=1, cat=row["kind"], name=row["name"],
                       ts=row["start_us"]-t0, dur=row["end_us"]-row["start_us"],
                       args=dict(context=row["context"], kind=row["kind"], call=row.get("call")))
                  for row in profile["intervals"])
    events.extend(dict(ph="i", s="t", pid=1, tid=1, name="Incomplete call",
                       ts=call["begin"]-t0, args=dict(zone=call["zone"], reason=call["reason"]))
                  for call in profile["calls"] if not call["complete"])
    metadata = {k:profile.get(k) for k in ("model","project","experiment","build","input_sha256",
                                           "source","clock_domain","quality","problems")}
    metadata.update(t0_cycles=t0, t0_us=t0, window={k:profile["cpu"][k] for k in ("start_us","end_us")})
    return dict(traceEvents=events, displayTimeUnit="ns", metadata=metadata)


def dumps(trace):
    return json.dumps(trace, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
