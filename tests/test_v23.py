"""Wire and live-gap oracles for the scoped G6 findings."""
import binascii
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from rosys.motion.state import live_source
from rosys.motion.trace import Renderer, build_trace
from rosys.profiler.analyze import analyze
from rosys.profiler.bundle import build_execution_bundle
from rosys.profiler.decode import decode
from rosys.profiler.perfetto import export
from rosys.workbench.demo import SCHEMA, TOOLS
from rosys.workbench.pipeline import CaptureSession, FrameEncoder, load_o01_protocol
from rosys.workbench.server import State, create_app
from rosys.workbench.telemetry import finalize

WRAP=2**32


def packet(seq,*events):
    records=b"".join(struct.pack("<IHBB",cycles,zone,kind,arg) for kind,cycles,zone,arg in events)
    body=struct.pack("<BBHIII",1,0,len(events),seq,1_000_000,0)+records
    return b"RPRF"+body+struct.pack("<H",binascii.crc_hqx(body,0xffff))


def synthetic_capture(directory):
    """Create the real 50 Hz Replay source used by browser acceptance."""
    directory.mkdir()
    schema=json.loads(SCHEMA.read_bytes())
    encoder=FrameEncoder(schema)
    imu=next(row for row in encoder.groups if row["name"]=="imu")
    assert imu["hz"]==50
    rows=[]
    # Initial lead-in for workspace navigation, then a two-second whole-stream hiatus.
    for millis in [*range(0,5200,20),*range(7200,10300,20)]:
        values=dict(roll=.1 if millis<5200 else .34,pitch=.03,ok=1)
        rows.append(encoder.frame(imu,1_000_000+millis*1000,values))
    (directory/"raw.bin").write_bytes(b"".join(rows))
    (directory/"schema.json").write_bytes(SCHEMA.read_bytes())
    protocol=load_o01_protocol(TOOLS)
    finalize(directory,{"source":"Synthetic","synthetic":True},lambda:protocol.SchemaDecoder(schema))


class LegacyQuality(unittest.TestCase):
    def test_g6_wire_gap_keeps_local_duration_without_global_epoch(self):
        mark,begin,end,sync=5,1,2,4
        left = packet(0,(mark,WRAP-16,0,0))
        right = packet(2,(mark,16,0,0),(begin,17,0,0),(end,20,0,0))
        profile=analyze(decode(left+right)["records"],["loop"],1_000_000)
        self.assertEqual(profile["problems"]["packet_discontinuity"],1)
        self.assertEqual([(r["time_segment"],r["t"]) for r in profile["marks"]],[(0,WRAP-16),(1,16)])
        self.assertFalse(profile["common_time_axis"])
        self.assertIsNone(profile["budget"]["span_s"])
        self.assertEqual(profile["calls"][0]["inclusive"],3)
        self.assertEqual([r["dur"] for r in export(profile,1)["traceEvents"] if r["ph"]=="X"],[3])
        self.assertFalse(any(r["ph"]=="X" for r in export(profile)["traceEvents"]))
        # A trustworthy SYNC on each side relates the two runs. No call pairs across the loss.
        left = packet(0,(sync,WRAP-20,0,0),(mark,WRAP-16,0,0),(begin,WRAP-15,0,0))
        right = packet(2,(sync,16,1,0),(mark,16,0,0),(end,17,0,0),(begin,18,0,0),(end,21,0,0))
        anchored=analyze(decode(left+right)["records"],["loop"],1_000_000)
        self.assertTrue(anchored["common_time_axis"])
        self.assertEqual(anchored["marks"][1]["t"]-anchored["marks"][0]["t"],32)
        self.assertEqual([r["inclusive"] for r in anchored["calls"] if r["complete"]],[3])
        self.assertEqual(anchored["stats"]["loop"]["incomplete"],2)
        stale = packet(2,(sync,16,0,0),(mark,16,0,0))
        self.assertFalse(analyze(decode(left+stale)["records"],["loop"],1_000_000)["common_time_axis"])

    def test_g6_markdown_observed_coverage_and_zero(self):
        data=dict(model="rosys.execution/1",unit="us",source="Synthetic",project="oracle",experiment="coverage",
                  build="test",clock_domain="us",window={"start_us":1000,"end_us":1060},calls=[],intervals=[])
        for i,(name,value) in enumerate([("Mixed",0),("MissingOnly",None),("Mixed",3),("Mixed",None),("Zero",0)]):
            start=1000+10*i
            call=dict(id=str(i),name=name,context="thread",start_us=start,end_us=start+10)
            if value is not None:
                call["preempted_us"]=value
            data["calls"].append(call)
            data["intervals"].append(dict(start_us=start,end_us=start+10-(value or 0),kind="function",name=name,
                                          context="thread",call=str(i)))
            if value:
                data["intervals"].append(dict(start_us=start+10-value,end_us=start+10,kind="isr",
                                              name="Interrupt",context="irq1"))
        with TemporaryDirectory() as tmp:
            out=build_execution_bundle(json.dumps(data).encode(),Path(tmp)/"bundle")
            report=(out/"summary.md").read_text()
            rows={row.split("|")[1].strip():row for row in report.splitlines() if row.startswith("|")}
            self.assertTrue(rows["Mixed"].endswith("| 未知 | 3.00 | 2/3 (66.67%) |"),report)
            self.assertTrue(rows["MissingOnly"].endswith("| 未知 | 未知 | 0/1 (0.00%) |"),report)
            self.assertTrue(rows["Zero"].endswith("| 0.00 | 0.00 | 1/1 (100.00%) |"),report)


class MotionGaps(unittest.TestCase):
    def test_low_frequency_irregular_and_invalid_use_the_group_contract(self):
        source=live_source({"imu":4,"ctrl":100})
        renderer=Renderer()
        valid=dict(roll=.2,pitch=0,ok=1)
        for t in (100_000,350_000,880_000):
            source.push("imu",t,valid)
            self.assertFalse(list(renderer.curve_gaps(source,t)))
        source.push("ctrl",1_700_000,{"exec_us":100})
        self.assertEqual(renderer.sample(source,1_700_000)["attitude"],"stale")
        self.assertEqual({row["t"] for row in renderer.curve_gaps(source,1_700_000)},{1_630_000})
        source.push("imu",1_800_000,dict(valid,ok=0))
        self.assertEqual({row["quality"] for row in renderer.curve_values(source,1_800_000,"imu")},{"Invalid"})

    def test_wire_single_group_500ms_recovery_with_and_without_other_groups(self):
        for other_group in (False,True):
            with self.subTest(other_group=other_group), TemporaryDirectory() as tmp:
                folder=Path(tmp)
                profile=folder/"project.json"
                profile.write_text('{"model":"rosys.project/1","root":"."}')
                state=State(profile,projects_root=folder/"registry")
                encoder=FrameEncoder(json.loads(SCHEMA.read_bytes()))
                imu=next(row for row in encoder.groups if row["name"]=="imu")
                ctrl=next(row for row in encoder.groups if row["name"]=="ctrl")
                class Replay:
                    def chunks(self,stop):
                        if not stop.wait(.25):
                            yield encoder.frame(imu,100000,dict(roll=.2,pitch=0,ok=1))
                        if other_group and not stop.wait(.15):
                            yield encoder.frame(ctrl,400000,dict(exec_us=100))
                        if not stop.wait(.25):
                            yield encoder.frame(imu,600000,dict(roll=.3,pitch=0,ok=1))
                path=state.store.roots["captures"]/"g6-gap"
                session=state.pipeline.session=CaptureSession(
                    path,SCHEMA,TOOLS,Replay(),dict(source="Synthetic",synthetic=True),store=state.store)
                frames, waiting, poses=[],[],[]
                with TestClient(create_app(state)) as client:
                    with client.websocket_connect("/api/v1/live?motion=1&token="+state.ui_token) as ws:
                        while True:
                            message=ws.receive_json()
                            if message["type"]=="end":
                                break
                            if message["type"]=="motion_waiting":
                                waiting.append(message["missing"])
                            if message["type"]=="frames":
                                poses.extend(message["poses"])
                                frames.extend(r for r in message["motion_series"] if r["name"]=="roll")
                    self.assertTrue(session.done.wait(10))
                self.assertIsNone(session.archive_error)
                self.assertEqual([(row["t"],row["quality"]) for row in frames],
                                 [(100000,"Valid"),(160000,"Missing"),(600000,"Valid")])
                self.assertEqual([r["value"] for r in frames],[.2,None,.3])
                self.assertIn(True,waiting)
                self.assertFalse(waiting[-1])
                if other_group:
                    self.assertTrue(any(p["attitude"]=="stale" for p in poses))
                trace=build_trace(path)
                signal=next(v for v in trace["signals"] if v["name"]=="roll")
                self.assertEqual(signal["values"],[.2,.3])
                self.assertEqual(trace["groups"]["imu"]["stale_after_us"],60000)
                state.terminals.shutdown()


if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--gap-fixture":
        synthetic_capture(Path(sys.argv[2]))
    else:
        unittest.main()
