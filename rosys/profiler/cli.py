"""`rosys profile ...` subcommands."""
import json
from pathlib import Path


def register(top):
    prof = top.add_parser("profile", help="O04 动态性能分析").add_subparsers(dest="cmd", required=True)
    rep = prof.add_parser("report", help="解析 rosys.prof/1 包流并生成报告（含 Perfetto JSON）")
    rep.add_argument("stream", help="rosys_prof_packet 输出的二进制文件")
    rep.add_argument("--zones", help="rosys_prof_zones.def（区间名称顺序）")
    rep.add_argument("--out", required=True)
    rep.add_argument("--execution", action="store_true", help="读取 rosys.execution/1 JSON")
    rep.add_argument("--source", choices=["measured", "synthetic", "host-simulated"],
                     help="数据来源，必须显式声明")
    rep.add_argument("--overhead-cycles", type=int)
    rep.add_argument("--link-bytes-per-s", type=float)
    for p in (rep,):
        p.add_argument("--json", action="store_true")
        p.set_defaults(handler=run)


def read_zones(path):
    import re
    names = re.findall(r"^\s*ROSYS_PROF_ZONE\((\w+)\)", Path(path).read_text(), re.M)
    if not names:
        raise ValueError(f"{path} 中没有 ROSYS_PROF_ZONE 条目")
    return names


def run(a):
    from .bundle import build_bundle, build_execution_bundle
    raw = Path(a.stream).read_bytes()
    if a.execution:
        path = build_execution_bundle(raw, a.out)
    else:
        if not a.zones or not a.source:
            raise ValueError("RPRF 输入须指定 --zones 与 --source")
        path = build_bundle(raw, read_zones(a.zones), a.out, a.source, a.overhead_cycles, a.link_bytes_per_s)
    print(json.dumps(dict(path=str(path))) if a.json else path)
    return 0
