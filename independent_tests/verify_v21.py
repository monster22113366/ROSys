"""Offline cross-checks against the ARM build and the actual Perfetto importer."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess

from perfetto.trace_processor import TraceProcessor, TraceProcessorConfig
from rosys.workbench.deployment import TEMPLATE, apply, build, combinations, plan, rollback
from rosys.workbench.store import Store
from rosys.workbench.profile import load_profile
from tests.perfetto_check import BIN


def perfetto(project):
    results = {}
    for variant in ("Normal", "Stress", "Fault"):
        directory = project/"rosys_data"/"analysis"/variant
        profile = json.loads((directory/"profile.json").read_bytes())
        trace = json.loads((directory/"trace.perfetto.json").read_bytes())
        intervals = profile["intervals"]
        origin = profile["t0"]
        exact = [(row["start_us"]-origin,row["end_us"]-row["start_us"],row["kind"],row["name"]) for row in intervals]
        exported = [(x["ts"],x["dur"],x["cat"],x["name"]) for x in trace["traceEvents"] if x["ph"]=="X"]
        assert exported == exact
        assert all(a[0]+a[1]==b[0] for a,b in zip(exported,exported[1:]))
        assert exported[-1][0]+exported[-1][1]==profile["cpu"]["duration_us"]
        metadata=trace["metadata"]
        assert metadata["project"]==profile["project"] and metadata["build"]==profile["build"] and metadata["t0_us"]==origin
        assert sum(x["ph"]=="i" for x in trace["traceEvents"])==profile["problems"]["incomplete_calls"]
        with TraceProcessor(trace=str(directory/"trace.perfetto.json"),
                            config=TraceProcessorConfig(bin_path=str(BIN),load_timeout=40)) as processor:
            slices =[(x.ts//1000,x.dur//1000,x.category,x.name) for x in processor.query(
                "select ts,dur,category,name from slice where dur>0 order by ts")]
            errors=list(processor.query("select name from stats where severity in ('error','data_loss') and value>0"))
            assert not errors,errors
            assert exact==slices,(len(exact),len(slices),exact[:3],slices[:3])
        counts = {kind:sum(dur for _,dur,k,_ in slices if k==kind) for kind in ("function","isr","task","idle","unknown")}
        assert counts["idle"]==profile["cpu"]["idle"] and counts["unknown"]==profile["cpu"]["unknown"]
        assert sum(counts[key] for key in ("function","isr","task"))==profile["cpu"]["busy"]
        if variant=="Fault":
            assert (sum(counts.values()),profile["cpu"]["busy"],counts["idle"],counts["unknown"])==(12000000,2951792,9033557,14651)
        results[variant]=dict(slices=len(slices),ownership_us=counts,lower=profile["cpu"]["lower"],upper=profile["cpu"]["upper"],
                              coverage=profile["cpu"]["coverage"],incomplete=profile["problems"]["incomplete_calls"],t0_us=origin)
    return results


def arm(out):
    root=out/"ARM_Isolated"
    shutil.copytree(TEMPLATE,root)
    previous=(root/"CMakeLists.txt").read_bytes()
    baseline=build(root,"build/uninstrumented",False)
    assert baseline["ok"],baseline
    for module in ("o01","o04"):
        selected=[module]
        proposal,_=plan(root,selected)
        assert apply(root,proposal["id"],selected)["changed"]
        current,_=plan(root,selected)
        assert not apply(root,current["id"],selected)["changed"]
    matrix=combinations(root)
    assert matrix["ok"] and len(matrix["builds"])==4,matrix
    off=matrix["builds"]["O01=0 / O04=0"]
    assert off["resources"]==baseline["resources"]
    fingerprint=lambda filename: subprocess.check_output(["arm-none-eabi-objcopy","-O","binary",filename,"/dev/stdout"])
    assert fingerprint(off["elf"])==fingerprint(baseline["elf"])
    config=root/"tools/rosys/execution_config.json"
    configured=config.read_bytes()
    obj=root/"build/rosys-11/rosys_generated/execution/rosys_execution_generated.h"
    if not obj.exists():
        obj=next((root/"build/rosys-11/rosys_generated").glob("**/*execution*.h"))
    existing=obj.read_bytes()
    payload=json.loads(configured)
    payload["zones"].append("v21_incremental")
    config.write_text(json.dumps(payload))
    assert build(root,"build/rosys-11",True)["ok"]
    assert obj.read_bytes()!=existing
    try:
        rollback(root)
    except ValueError as exc:
        assert "用户修改" in str(exc)
    else:
        raise AssertionError("回滚没有保护已修改配置")
    assert json.loads(config.read_bytes())["zones"][-1]=="v21_incremental"
    config.write_bytes(configured)
    independent_file=root/"tools/reviewer.txt"
    independent_file.write_text("preserve")
    assert rollback(root)["changed"]
    assert (root/"CMakeLists.txt").read_bytes()==previous
    assert independent_file.read_text()=="preserve"
    assert not (root/"tools/rosys").exists()
    return dict(baseline=baseline,matrix=matrix,identical_off_binary=True,incremental_generation=True,protected_edit=True,rollback=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("demo",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    for name,verify in (("perfetto",lambda:perfetto(args.demo)),("arm",lambda:arm(args.output))):
        result=verify()
        (args.output/(name+".json")).write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
        print(name,"passed",flush=True)
    store=Store(load_profile(args.demo/"rosys.project.json"))
    for kind,variant in (("captures","Fault"),("memory_reports","Normal"),("analysis","Fault")):
        store.export(kind,variant,args.output)
        print(kind,variant,"archive exported",flush=True)


if __name__=="__main__":
    main()
