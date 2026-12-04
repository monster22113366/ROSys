"""`rosys motion ...` subcommands."""
import json
from datetime import datetime, timezone
from pathlib import Path


def register(top):
    motion = top.add_parser("motion", help="O03 运动可视化").add_subparsers(dest="cmd", required=True)
    rep = motion.add_parser("report", help="从 O01 实验目录生成离线运动报告")
    rep.add_argument("capture")
    rep.add_argument("--out", help="新目录；默认 ./reports/motion/<UTC>")
    rep.add_argument("--robot")
    rep.add_argument("--max-frames", type=int, default=20000)
    syn = motion.add_parser("synth", help="生成合成实验目录（明确标注 synthetic）")
    syn.add_argument("out")
    syn.add_argument("--schema", required=True, help="真实实验的 schema.json（不修改）")
    syn.add_argument("--seconds", type=float, default=12.0)
    syn.add_argument("--seed", type=int, default=7)
    ver = motion.add_parser("verify", help="FK/方向/姿态/固件对照验证")
    ver.add_argument("--out")
    sim = motion.add_parser("simulate", help="V3 独立物理推演演示（合成单腿，mj_step）")
    sim.add_argument("--out", required=True)
    for p in (rep, syn, ver, sim):
        p.add_argument("--json", action="store_true")
        p.set_defaults(handler=run)


def run(a):
    if a.cmd == "report":
        from .report import write_motion_report
        from .trace import build_trace
        doc = build_trace(a.capture, a.robot, a.max_frames)
        out = a.out or Path("reports/motion") / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        path = write_motion_report(doc, out)
        print(json.dumps(dict(path=str(path), counts=doc["counts"]), ensure_ascii=False) if a.json else path)
    elif a.cmd == "synth":
        from .synthetic import generate
        print(generate(a.out, a.schema, a.seconds, a.seed))
    elif a.cmd == "verify":
        from .verify import run_all
        result = run_all()
        text = json.dumps(result, ensure_ascii=False, indent=2)
        if a.out:
            Path(a.out).write_text(text)
        print(text)
        return 0 if result["passed"] else 1
    elif a.cmd == "simulate":
        from .simulate import demo
        result = demo(a.out)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
