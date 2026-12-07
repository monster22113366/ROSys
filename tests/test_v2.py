"""Focused V2 regressions using isolated local files and production interfaces."""
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from rosys.memory import analyze as analyze_memory, write_report
from rosys.motion.state import live_source
from rosys.profiler.analyze import analyze
from rosys.profiler.decode import decode
from rosys.profiler.execution import analyze_execution, cpu_window
from rosys.workbench.deployment import SNAP, TEMPLATE, apply, build, plan, rollback
from rosys.workbench.profile import load_profile
from rosys.workbench.server import State, create_app
from rosys.workbench.store import Store
from tests.test_profiler import packet, rec

REPO = Path(__file__).resolve().parents[1]


class ExecutionOracle(unittest.TestCase):
    def setUp(self):
        segments = [(0,4,"task","t","outer","a"),(4,6,"function","t","inner","b"),(6,7,"isr","i","irq","c"),
                    (7,8,"isr","j","nested","d"),(8,9,"isr","i","irq","c"),(9,13,"function","t","inner","b"),
                    (13,17,"task","t","outer","a"),(17,24,"task","new","logger",None),
                    (27,40,"idle","idle","Idle",None)]
        # One microsecond cell per expected ownership, independent of interval intersection.
        self.truth = ["outer"]*4+["inner"]*2+["irq","nested","irq"]+["inner"]*4+["outer"]*4+["logger"]*7+["unknown"]*3+["Idle"]*13
        self.doc = dict(model="rosys.execution/1", unit="us", source="Synthetic", clock_domain="device", experiment="x",
                        project="demo", build="A", window=dict(start_us=0,end_us=40),
                        intervals=[dict(start_us=a,end_us=b,kind="function" if key=="a" else kind,context=ctx,name=name,call=key)
                                   for a,b,kind,ctx,name,key in segments],
                        calls=[dict(id="a",name="outer",context="t",start_us=0,end_us=17),
                               dict(id="b",name="inner",context="t",start_us=4,end_us=13,parent="a",preempted_us=3),
                               dict(id="c",name="irq",context="i",start_us=6,end_us=9,preempted_us=1),
                               dict(id="d",name="nested",context="j",start_us=7,end_us=8)],
                        tasks=[dict(id="t",period_us=40,deadline_us=10,jobs=[dict(release_us=0,finish_us=17,cpu_us=14)])],
                        memory=[dict(id="m",name="Heap",capacity_bytes=30,peak_method="sampled",
                                     samples=[dict(t_us=0,used_bytes=10),dict(t_us=9,used_bytes=19),
                                              dict(t_us=25,used_bytes=5,failures=1)])])

    def test_cpu_clipping_oracle(self):
        p = analyze_execution(self.doc)
        for a in range(40):
            for b in range(a+1,41):
                observed = self.truth[a:b]
                row = cpu_window(p["intervals"],a,b)
                self.assertEqual(row["unknown"],observed.count("unknown"))
                self.assertEqual(row["idle"],observed.count("Idle"))
                self.assertEqual(row["busy"],b-a-row["idle"]-row["unknown"])
                self.assertEqual(sum(x["us"] for x in row["objects"]),b-a)
        self.assertEqual(p["stats"]["inner"]["exclusive_total_us"],6)
        self.assertEqual(p["stats"]["irq"]["preempted_total_us"],1)
        self.assertEqual(p["realtime"][0]["missed"],1)
        self.assertEqual(p["memory"][0]["latest"]["peak_bytes"],19)
        self.assertEqual(p["memory"][0]["latest"]["failures"],1)

    def test_reject_overlap_and_bad_peak(self):
        self.doc["intervals"][1]["start_us"]=3
        with self.assertRaises(ValueError):
            analyze_execution(self.doc)
        self.doc["intervals"][1]["start_us"]=4
        self.doc["memory"][0]["samples"][2]["peak_bytes"]=10
        with self.assertRaises(ValueError):
            analyze_execution(self.doc)

    def test_legacy_recovery_context_and_clock_fit(self):
        start=packet(1,(10,0,1,0))
        broken=bytearray(packet(2,(12,0,5,0)))
        broken[6:8]=b"\xff\xff"
        end=packet(3,(15,0,2,19),(20,0,1,0),(24,1,1,19),(26,1,2,19),(30,0,2,0))
        data=decode(start+broken+end)
        self.assertEqual([p["seq"] for p in data["packets"]],[1,3])
        report=analyze(data["records"],["main","CAN"],1_000_000)
        self.assertEqual(report["stats"]["main"]["count"],1)
        self.assertEqual(report["edges"],[])
        self.assertEqual(report["stats"]["main"]["preempted_total_us"],2)
        crossed=analyze([rec(1,0,"begin"),rec(10,0,"end",19)],["main"],1_000_000)
        self.assertEqual(crossed["stats"]["main"]["count"],0)
        clock=analyze([rec(10,0,"clock"),rec(105,0,"clock_data"),rec(110,0,"clock"),
                       rec(305,0,"clock_data"),rec(210,0,"clock"),rec(505,0,"clock_data")],["main"],1_000_000)
        self.assertAlmostEqual(clock["clock_sync"]["rate_ratio"],2)
        self.assertEqual(clock["clock_sync"]["max_error_us"],0)

    def test_invalid_attitude_nonfinite(self):
        source=live_source({"imu":50,"legs":50})
        source.push("imu",100,{"ok":1,"roll":float("nan"),"pitch":0.})
        source.push("legs",100,{"zeroed":0,"q.LF.hip":.5,"q.LF.knee":.7})
        state=source.sample(100)
        self.assertIsNone(state["attitude"])
        self.assertEqual(state["legs"]["LF"]["q_status"],"unknown:not-zeroed")
        source.push("imu",200,{"ok":1,"roll":.1,"pitch":.2})
        self.assertEqual(source.sample(200)["attitude"],(.1,.2))


class ProjectChecks(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.project=self.root/"isolated"
        shutil.copytree(TEMPLATE,self.project)

    def tearDown(self):
        self.tmp.cleanup()

    def config(self, **values):
        path=self.project/"rosys.project.json"
        path.write_text(json.dumps(dict(model="rosys.project/1", root=".",**values)))
        return path

    def test_arm_link_workflow_and_rollback(self):
        original=(self.project/"CMakeLists.txt").read_bytes()
        preview,_=plan(self.project)
        self.assertFalse(preview["conflicts"])
        self.assertTrue(apply(self.project,preview["id"])["changed"])
        repeated,_=plan(self.project)
        self.assertFalse(apply(self.project,repeated["id"])["changed"])
        enabled=build(self.project)
        disabled=build(self.project,"build/disabled",False)
        self.assertTrue(enabled["ok"],enabled)
        self.assertTrue(disabled["ok"],disabled)
        self.assertEqual(enabled["machine"],"EM_ARM")
        self.assertTrue((self.project/"build/observed/rosys_generated/telemetry/schema.json").is_file())
        cfg=self.project/"tools/rosys/execution_config.json"
        unchanged=cfg.read_bytes()
        cfg.write_text('{"model":"rosys.execution.integration/1","zones":["bad name"]}')
        self.assertFalse(build(self.project)["ok"])
        with self.assertRaises(ValueError):
            rollback(self.project)
        cfg.write_bytes(unchanged)
        self.assertTrue(build(self.project)["ok"])
        self.assertTrue(rollback(self.project)["changed"])
        self.assertEqual((self.project/"CMakeLists.txt").read_bytes(),original)
        self.assertFalse((self.project/"tools/rosys").exists())
        (self.project/"tools/telemetry").mkdir(parents=True)
        before,_=plan(self.project)
        self.assertTrue(before["conflicts"])
        with self.assertRaises(ValueError):
            apply(self.project,before["id"])

    def test_default_output_optional_db_and_ld_mismatch(self):
        config=self.config(firmware={"elf":str(SNAP/"build/dog_test.elf"),"map":str(SNAP/"build/dog_test.map")})
        state=State(config)
        try:
            client=TestClient(create_app(state))
            ui={"Authorization":"Bearer "+state.ui_token}
            response=client.post("/api/v1/memory/analyze",headers=ui)
            self.assertEqual(response.status_code,200,response.text)
            self.assertTrue((self.project/"memory_reports"/response.json()["name"]/"report.html").is_file())
        finally:
            state.terminals.shutdown()
        cc=self.project/"db.json"
        cc.write_text("[null]")
        cfg=self.project/"memory.json"
        cfg.write_text(json.dumps(dict(elf=str(SNAP/"build/dog_test.elf"),map=str(SNAP/"build/dog_test.map"),
                                       ld="memory.ld",compile_commands="db.json")))
        result=analyze_memory(cfg)
        self.assertTrue(any("编译数据库无效" in d["message"] for d in result["diagnostics"]))
        self.assertEqual(result["ld_map"]["status"],"mismatch")
        with self.assertRaises(ValueError):
            write_report(result,self.project/"other"/"report")

    def test_legacy_import_produces_csv_and_metadata(self):
        tools=SNAP/"tools/telemetry"
        state=State(self.config(telemetry={"tools":str(tools)}))
        try:
            client=TestClient(create_app(state))
            ui={"Authorization":"Bearer "+state.ui_token}
            raw=(SNAP/"tests/telemetry/r061_v1.zip").read_bytes()
            response=client.post("/api/v1/import",headers=ui,files={"file":("fixture.zip",io.BytesIO(raw))})
            self.assertEqual(response.status_code,200,response.text)
            path=Path(response.json()["path"])
            meta=json.loads((path/"metadata.json").read_text())
            self.assertEqual(meta["source"],"Synthetic")
            self.assertEqual(meta["analysis_status"],"complete")
            self.assertGreater(len(list((path/"data").glob("*.csv"))),0)
            exp=Store(load_profile(state.profile.path)).list()[0]
            self.assertEqual(exp["bytes"],sum((path/f).stat().st_size for f in exp["files"]))
        finally:
            state.terminals.shutdown()


if __name__ == "__main__":
    unittest.main()
