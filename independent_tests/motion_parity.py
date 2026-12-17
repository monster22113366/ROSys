"""Check exact real-time decoded V1 pose vs replay pose at selected device timestamps."""
import json
import math
import sys
from pathlib import Path
from rosys.motion.state import live_source
from rosys.motion.trace import Renderer, build_trace
from rosys.workbench.deployment import SNAP
from rosys.workbench.pipeline import load_o01_protocol


def compare(capture, alternate=None):
    schema=json.loads((capture/"schema.json").read_text())
    info={g["id"]:g for g in schema["groups"]}
    decoder=load_o01_protocol(SNAP/"tools/telemetry").SchemaDecoder(schema)
    stream=live_source({g["name"]:g.get("hz") for g in info.values()})
    renderer=Renderer(alternate)
    doc=build_trace(capture,alternate)
    selected={t:i for i,t in enumerate(doc["frames"]["t"]) if i%67==0}
    verified=0
    archived={signal["name"]:dict(zip(doc["groups"]["imu"]["t"],signal["values"]))
              for signal in doc["signals"] if signal["group"]=="imu" and signal["name"] in ("roll","pitch")}
    validity={"valid":0,"invalid":0}
    for frame in decoder.feed((capture/"raw.bin").read_bytes(),final=True):
        t=frame.timestamp_us
        group=info[frame.group_id]["name"]
        if t>=2**53:
            continue
        values={k:None if isinstance(v,float) and not math.isfinite(v) else v for k,v in frame.fields.items()}
        stream.push(group,t,values)
        # Use the wire validity flag and axis values as the independent oracle.
        if capture.name=="Fault" and group=="imu":
            expected=values.get("ok")==1 and all(values.get(axis) is not None for axis in ("roll","pitch"))
            live={row["name"]:row for row in renderer.curve_values(stream,t,group)}
            for axis in ("roll","pitch"):
                wanted=round(values[axis],6) if expected else None
                assert live[axis]["value"]==wanted==archived[axis][t],(t,axis,values)
            validity["valid" if expected else "invalid"]+=1
        if group in renderer.groups and t in selected:
            actual=renderer.sample(stream,t)
            i=selected[t]
            for key in actual:
                assert actual[key]==doc["frames"][key][i],(t,key)
            verified+=1
    assert verified==len(selected)
    print("PASS",capture.name,renderer.robot["name"],verified,"live/replay poses")
    if capture.name=="Fault":
        assert min(validity.values())>0,validity
        print("PASS Fault IMU raw flag / streaming curves / archive",validity)


if __name__=="__main__":
    project=Path(sys.argv[1])
    for name in ("Normal","Fault"):
        compare(project/"rosys_data/captures"/name)
    compare(project/"rosys_data/captures/Normal",project/"rigid.json")
