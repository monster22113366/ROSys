"""ROSys command line.

Exit codes: 0 success; 2 usage or input error (bad path, malformed/incompatible
file, ELF/MAP mismatch); 3 analysis finished but the report is incomplete and
--strict was given; 70 internal error (traceback only with --debug).
"""
import argparse
import json
import sys

EXIT_OK, EXIT_INPUT, EXIT_INCOMPLETE, EXIT_INTERNAL = 0, 2, 3, 70


class Parser(argparse.ArgumentParser):
    """argparse that reports usage errors as JSON when --json is present."""

    def error(self, message):
        if "--json" in sys.argv[1:]:
            print(json.dumps({"error": message, "kind": "usage"}, ensure_ascii=False), file=sys.stderr)
            raise SystemExit(EXIT_INPUT)
        super().error(message)


def address(text):
    try:
        value = int(text, 0)
    except ValueError:
        raise argparse.ArgumentTypeError(f"无效地址 {text!r}（用 0x 前缀十六进制或十进制）") from None
    if value < 0:
        raise argparse.ArgumentTypeError("地址必须非负")
    return value


def build_parser():
    parser = Parser(prog="rosys", description="Robot Observation System")
    parser.add_argument("--debug", action="store_true", help="内部错误时打印 traceback")
    top = parser.add_subparsers(dest="module", required=True, parser_class=Parser)
    memory = top.add_parser("memory", help="O02 静态内存分析").add_subparsers(dest="cmd", required=True)
    run = memory.add_parser("analyze", help="分析 ELF/MAP。默认写四文件报告；--json 只输出模型到 stdout，除非同时给出 --out")
    for key in ("project", "elf", "map", "root", "chip", "out"):
        run.add_argument("--" + key)
    run.add_argument("--strict", action="store_true", help="统计不完整（存在 error 级诊断）时退出码 3")
    compare = memory.add_parser("diff", help="比较两个 memory.json")
    compare.add_argument("before")
    compare.add_argument("after")
    query = memory.add_parser("lookup", help="按地址反查 Section 与符号")
    query.add_argument("report")
    query.add_argument("address", type=address)
    query.add_argument("--space", choices=["vma", "lma"], default="vma")
    show = memory.add_parser("summary", help="打印 summary.md 或区域 JSON")
    show.add_argument("report")
    for sub in (run, compare, query, show):
        sub.add_argument("--json", action="store_true", help="机器可读输出；错误以 JSON 写入 stderr")
    for name, register in _extensions():
        register(top)
    return parser


def _extensions():
    """Other modules register their subcommands lazily so O02 keeps working without their deps."""
    out = []
    for mod in ("rosys.motion.cli", "rosys.profiler.cli", "rosys.workbench.cli"):
        try:
            module = __import__(mod, fromlist=["register"])
        except ImportError:
            continue
        out.append((mod, module.register))
    return out


def memory_command(a):
    from .memory import analyze, diff_report, lookup, read_report, summary, write_report
    if a.cmd == "analyze":
        data = analyze(a.project, elf=a.elf, map_path=a.map, chip=a.chip, root=a.root)
        path = write_report(data, a.out) if (a.out or not a.json) else None
        if a.json:
            print(json.dumps(data, ensure_ascii=False, allow_nan=False))
        else:
            print(path)
        return EXIT_INCOMPLETE if a.strict and not data["complete"] else EXIT_OK
    if a.cmd == "diff":
        data = diff_report(read_report(a.before), read_report(a.after))
        if not a.json:
            print(f"可比性: {'是' if data['compatibility']['comparable'] else '否'} {' '.join(data['compatibility']['notes'])}")
            for c in data["changes"]:
                print(f"{c['kind']:8} {c['name']:<40} {','.join(c['changes']):<22} {c['delta']:+d} B")
            print(f"{len(data['changes'])} 项变化")
            return EXIT_OK
    elif a.cmd == "lookup":
        data = lookup(read_report(a.report), a.address, a.space)
    else:
        report = read_report(a.report)
        if not a.json:
            print(summary(report), end="")
            return EXIT_OK
        data = dict(chip=report["chip"], complete=report["complete"], regions=report["regions"],
                    feasibility=report["feasibility"], diagnostics=report["diagnostics"])
    print(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=None if a.json else 2))
    return EXIT_OK


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        if a.module == "memory":
            return memory_command(a)
        return a.handler(a)
    except (OSError, ValueError, ImportError, KeyError, TypeError, json.JSONDecodeError) as exc:
        message = str(exc) if not isinstance(exc, KeyError) else f"缺少字段 {exc}"
        if getattr(a, "json", False):
            print(json.dumps({"error": message, "kind": type(exc).__name__}, ensure_ascii=False), file=sys.stderr)
        else:
            print(f"错误: {message}", file=sys.stderr)
        if a.debug:
            raise
        return EXIT_INPUT
    except Exception as exc:  # noqa: BLE001 - last resort, never leak a traceback by default
        print(f"内部错误: {type(exc).__name__}: {exc}（使用 --debug 查看 traceback）", file=sys.stderr)
        if a.debug:
            raise
        return EXIT_INTERNAL
