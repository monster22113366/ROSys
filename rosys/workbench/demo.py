"""Deterministic offline project, firmware builds, and V1/CPU input producers."""
import argparse
import csv
import json
import math
import random
import shutil
from pathlib import Path
from datetime import datetime, timezone

from rosys.adapters.project import DEFAULT_CHIP
from rosys.memory import analyze as memory_analyze, write_report
from rosys.motion.capture import INVALID_TIME
from rosys.motion.synthetic import generate
from rosys.profiler.bundle import build_execution_bundle
from .deployment import SNAP, TEMPLATE, build
from .pipeline import FrameEncoder, load_o01_protocol
from .store import _sha
from .telemetry import finalize

START = 5_000_000
DOMAIN = "demo-device-us/1"
SEED = 731
SCHEMA = SNAP / "captures/20261202_162435_905452_static_swd3600/schema.json"
TOOLS = SNAP / "tools/telemetry"
VERSION = "rosys.demo/2.0"


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def control_time(i, variant):
    if variant == "Stress":
        return 2070 + (i * 73 % 730) + (410 if i % 127 == 0 else 0)
    return 630 + (i * 37 % 215) + int(105 * (1+math.sin(i/75)))


def execution(variant, seconds, build_id):
    end = START + seconds * 1_000_000
    period, deadline = 4000, 3100
    stress = variant == "Stress"
    fault = variant == "Fault"
    intervals, calls, jobs = [], [], []
    rng = random.Random(SEED + int(stress))

    def interval(a,b,kind,ctx,name,key=None):
        if b > a:
            intervals.append(dict(start_us=a, end_us=b, kind=kind, context=ctx, name=name, call=key))

    for i in range(seconds * 250):
        base = START + i*period
        a = base + rng.randrange(0,60)
        wall = control_time(i, variant)
        b = a + wall
        x = a + 105
        isr = 48 + (i%11)
        nested = 17 if i%3 == 0 else 0
        irq_a, irq_b = x+95, x+95+isr+nested
        y = x + (wall-200)*3//4
        control, solver, can, timer = [f"{prefix}-{i}" for prefix in ("ctrl","qp","can","tim")]
        calls.extend([dict(id=control, name="ctrl_tick", context="control", start_us=a, end_us=b, preempted_us=0),
                      dict(id=solver, name="qp_solve", context="control", start_us=x, end_us=y, parent=control,
                           preempted_us=isr+nested),
                      dict(id=can, name="CAN_RX", context="IRQ19", start_us=irq_a, end_us=irq_b,
                           preempted_us=nested)])
        interval(base,a,"idle","idle","Idle")
        interval(a,x,"function","control","ctrl_tick",control)
        interval(x,irq_a,"function","control","qp_solve",solver)
        if not (fault and i%11 == 0):
            interval(irq_a,irq_a+24,"isr","IRQ19","CAN_RX",can)
            if nested:
                interval(irq_a+24,irq_a+24+nested,"isr","IRQ28","TIM",timer)
                calls.append(dict(id=timer, name="TIM", context="IRQ28", start_us=irq_a+24, end_us=irq_a+24+nested,
                                  preempted_us=0))
            interval(irq_a+24+nested,irq_b,"isr","IRQ19","CAN_RX",can)
        interval(irq_b,y,"function","control","qp_solve",solver)
        interval(y,b,"function","control","ctrl_tick",control)
        finish_comm = b+135+(i%17)
        interval(b,finish_comm,"task","logger","Logger")
        interval(finish_comm,base+period,"idle","idle","Idle")
        jobs.append(dict(release_us=a, finish_us=b, cpu_us=wall-isr-nested))
    pools = []
    for pool_id, name, cap, low, growth in [("msp","MSP",2048,580,530), ("psp-control","PSP · Control",4096,1030,2060),
                                             ("heap","Runtime heap",24576,3800,17400), ("dma-pool","DMA pool",8192,1700,5100)]:
        peak = 0
        samples = []
        for i in range(seconds*4+1):
            if fault and i % 4 == 2:
                continue
            scale = (1 if stress else .40)
            ramp = min(i/24,1) * (.36 + .48 * (1+math.sin(i/8))/2 + .12 * math.sin(i/37))
            used = int(low + growth * scale * ramp)
            peak = max(used, peak)
            row = dict(t_us=START+i*250000, used_bytes=used, peak_bytes=peak)
            if pool_id == "heap":
                row.update(allocations=i*9, frees=i*8, failures=i//18 if stress else 0)
            samples.append(row)
        pools.append(dict(id=pool_id, name=name, capacity_bytes=cap, peak_method="sampled", samples=samples))
    return dict(model="rosys.execution/1", unit="us", source="Synthetic", experiment=variant, build=build_id,
                project="ROSys_Demo", clock_domain=DOMAIN, window=dict(start_us=START, end_us=end),
                intervals=intervals, calls=calls, memory=pools, tasks=[dict(id="control", period_us=period,
                deadline_us=deadline, jobs=jobs)], quality=dict(dropped=(seconds*250+10)//11 if fault else 0,
                                                              sync_error_us=None if fault else 0))


def telemetry_raw(capture, variant, seconds):
    schema = json.loads((capture / "schema.json").read_text())
    encoder = FrameEncoder(schema)
    data = {}
    for group in encoder.groups:
        path = capture / "data" / (group["name"] + ".csv")
        if path.is_file():
            with path.open() as file:
                data[group["name"]] = list(csv.DictReader(file))
    rows = []
    for group in encoder.groups:
        name = group["name"]
        if name in data:
            for vals in data[name]:
                stamp = int(vals.pop("timestamp_us"))
                seq = int(vals.pop("sequence"))
                t = START + seq*20_000 if stamp == INVALID_TIME else stamp
                rows.append((t, stamp, group, seq, {k: float(v) for k,v in vals.items()}))
        else:
            hz = min(int(group["hz"]), 50)
            for i in range(seconds*hz):
                t = i/hz
                cycle = int(t*250)
                vals = {}
                if name == "ctrl":
                    execution = control_time(cycle, variant)
                    if i % 271 == 151:
                        execution = min(3900, execution + (2370 if variant == "Stress" else 1300))
                    vals.update(exec_us=control_time(cycle, variant), period_us=4000,
                                exec_max_us=execution, overrun_count=(cycle//127+1) if variant=="Stress" else 0)
                    vals["exec_us"] = execution
                elif name == "system":
                    vals.update(schema_tag=int(schema["fingerprint"][:16],16), version=1, dwt_status=1, clock_hz=480_000_000)
                rows.append((START+round(t*1e6), START+round(t*1e6), group,i,vals))
    with (capture / "raw.bin").open("wb") as file:
        for index, (_, stamp, group, seq, values) in enumerate(sorted(rows,key=lambda row:(row[0],row[2]["id"]))):
            encoder.seq[group["id"]] = seq
            frame = encoder.frame(group, stamp, values)
            if variant == "Fault" and index % 103 == 17:
                frame = frame[:-1] + bytes([frame[-1]^128])
            file.write(frame)
    shutil.rmtree(capture / "data")


def profile(root, demo=False):
    firmware = dict(elf="build/normal/controller.elf", map="build/normal/controller.map",
                    ld="memory.ld", compile_commands="build/normal/compile_commands.json") if demo else {}
    telemetry = dict(tools=str(TOOLS), schema=str(SCHEMA), transport="mock") if demo else dict(transport="mock")
    data = dict(model="rosys.project/1", name=root.name, root=".", chip=str(DEFAULT_CHIP), firmware=firmware,
                telemetry=telemetry, hardware=dict(backend="mock", enabled=False),
                motion=dict(robot=None, alternate="rigid.json" if demo else None),
                demo=dict(experiments=["Normal","Stress","Fault"], clock_domain=DOMAIN) if demo else None)
    write(root / "rosys.project.json", data)
    return root / "rosys.project.json"


def initialize(parent):
    parent = parent.resolve()
    parent.mkdir(parents=True, exist_ok=True)
    root = parent / "ROSys_Demo"
    test = parent / "ROSys_Integration_Test"
    if (root / ".rosys-demo.json").is_file() and json.loads((root / ".rosys-demo.json").read_text()).get("model") == VERSION:
        return root / "rosys.project.json", test / "rosys.project.json"
    if root.exists() or test.exists():
        raise FileExistsError("Demo 或隔离工程已有内容，选用新目录")
    shutil.copytree(TEMPLATE, root)
    shutil.copytree(TEMPLATE, test)
    try:
        for label, stress in (("normal", False), ("stress", True)):
            result = build(root, "build/"+label, enabled=False, stress=stress)
            if not result["ok"]:
                raise RuntimeError(json.dumps(result, ensure_ascii=False))
            config = root / ("build-" + label + ".json")
            write(config, dict(root=".", chip=str(DEFAULT_CHIP), elf=f"build/{label}/controller.elf",
                               map=f"build/{label}/controller.map", ld="memory.ld",
                               compile_commands=f"build/{label}/compile_commands.json"))
            report = memory_analyze(config)
            report["metadata"].update(experiment=label.title(), build=result["sha256"], build_target=label.title())
            write_report(report, root / "memory_reports" / label.title())
        doc = dict(model="rosys.rigid/1", name="刚体姿态台", source_group="imu", roll="roll", pitch="pitch", valid="ok",
                   height=.25, size=[.19,.11,.035], rgba=[.48,.64,.97,1],
                   vectors=[dict(name="角速度",unit="rad/s",source_group="imu",fields=["gyro.x","gyro.y","gyro.z"],
                                 valid="ok",frame="local",scale=.12)],
                   curves=[dict(name="控制执行耗时",unit="µs",source_group="ctrl",field="exec_us")])
        write(root / "rigid.json", doc)
        for variant, seconds in (("Normal",60),("Stress",18),("Fault",12)):
            build_id = _sha(root / f"build/{'stress' if variant=='Stress' else 'normal'}/controller.elf")
            capture = root / "rosys_data/captures" / variant
            generate(capture, SCHEMA, seconds=seconds, seed=SEED, hz=50, start_us=START, scenario=variant.lower())
            telemetry_raw(capture, variant, seconds)
            schema = json.loads((capture / "schema.json").read_text())
            meta = json.loads((capture / "metadata.json").read_text())
            meta.update(experiment=variant, project=root.name, source="Synthetic", build=build_id, elf_sha256=build_id,
                        clock_domain=DOMAIN, start_us=START, sync_error_us=None if variant == "Fault" else 0,
                        end_reason="dataset ended", generated_at=datetime.now(timezone.utc).isoformat())
            protocol = load_o01_protocol(TOOLS)
            finalize(capture, meta, lambda: protocol.SchemaDecoder(schema))
            raw = json.dumps(execution(variant,seconds,build_id),separators=(",",":")).encode()
            source = root / "rosys_data" / f"{variant}.execution.json"
            source.write_bytes(raw)
            build_execution_bundle(raw, root / "rosys_data/analysis" / variant)
        profile(root, demo=True)
        profile(test)
        write(root / ".rosys-demo.json", dict(model=VERSION, seed=SEED))
    except Exception:
        # These are exclusively-created candidate directories; a failed build must be retryable.
        shutil.rmtree(root)
        shutil.rmtree(test)
        raise
    return root / "rosys.project.json", test / "rosys.project.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    for path in initialize(args.directory):
        print(path)


if __name__ == "__main__":
    main()
