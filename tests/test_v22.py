"""Independent regression cases for the G5 data and ownership findings."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from rosys.motion.robot import DEFAULT_ROBOT, load_robot
from rosys.motion.state import live_source
from rosys.motion.trace import Renderer
from rosys.profiler.analyze import analyze,call_stats
from rosys.workbench.demo import SCHEMA, TOOLS
from rosys.workbench.pipeline import CaptureSession, FrameEncoder
from rosys.workbench.profile import load_profile
from rosys.workbench.store import Store, _sha
from rosys.workbench.telemetry import finalize


def events(*rows):
    return [dict(type=typ,cycles=cycles,zone=0,arg=0) for typ,cycles in rows]


class AnalysisQuality(unittest.TestCase):
    def test_counter_order_and_reset_without_false_durations(self):
        p=analyze(events(("begin",100),("end",99),("begin",98),("end",101),("begin",120),("end",120),
                         ("begin",130),("end",142)),["loop"],1_000_000)
        self.assertEqual(p["problems"]["invalid_timestamp"],2)
        self.assertEqual(p["stats"]["loop"]["count"],2)
        self.assertEqual(p["stats"]["loop"]["total_us"],12)
        self.assertLess(p["budget"]["span_s"],.001)
        real=analyze(events(("begin",0xfffffff0),("end",15)),["loop"],1_000_000)
        self.assertEqual(real["stats"]["loop"]["total_us"],31)

    def test_preemption_coverage_is_not_a_zero(self):
        def call(name,value):
            return dict(zone=name,complete=True,ctx=0,inclusive=7,exclusive=3,preempted=value)
        stats=call_stats([call("mixed",2),call("mixed",None),call("zero",0),call("unknown",None)],1)
        self.assertIsNone(stats["mixed"]["preempted_total_us"])
        self.assertEqual(stats["mixed"]["preempted_known_us"],2)
        self.assertEqual(stats["mixed"]["preempted_unknown"],1)
        self.assertIsNone(stats["unknown"]["preempted_total_us"])
        self.assertEqual(stats["zero"]["preempted_total_us"],0)

    def test_odometry_curve_uses_the_same_live_validity_as_pose(self):
        src=live_source({"imu":50},clock_domain="device-A")
        renderer=Renderer()
        for t,roll,pitch,valid,quality in [(100,0,0,1,"Valid"),(200,.5,.3,0,"Invalid"),
                                            (300,.5,float("nan"),1,"Invalid"),
                                            (400,None,0,1,"Invalid")]:
            src.push("imu",t,dict(roll=roll,pitch=pitch,ok=valid))
            values=list(renderer.curve_values(src,t,"imu"))
            self.assertTrue(all(x["quality"]==quality for x in values))
            status=renderer.sample(src,t)["attitude"]
            self.assertEqual(status=="measured",quality=="Valid")
            self.assertEqual(values[0]["value"],0 if quality=="Valid" else None)
        self.assertEqual(list(renderer.curve_values(src,0,"imu"))[0]["quality"],"Missing")
        self.assertEqual(list(renderer.curve_values(src,80000,"imu"))[0]["quality"],"Missing")
        self.assertEqual(src.mapped_values(100,dict(source_group="imu",clock_domain="other"),["roll"]),
                         (None,"unknown:clock-domain"))

    def test_five_bar_rejects_unmapped_ids_before_pose(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"renamed.json"
            robot=load_robot(DEFAULT_ROBOT)
            robot["legs"][0]["name"]="CUSTOM"
            path.write_text(json.dumps(robot))
            with self.assertRaisesRegex(ValueError,"腿部 ID"):
                Renderer(path)


class ShortReplay:
    def __init__(self,payload,natural):
        self.payload=payload
        self.natural=natural

    def chunks(self,stop):
        yield self.payload
        if not self.natural:
            stop.wait(timeout=10)


class Lifecycle(unittest.TestCase):
    def test_both_stop_paths_publish_the_same_ownership_and_preserve_shared(self):
        with TemporaryDirectory() as tmp:
            profile=Path(tmp)/"p.json"
            profile.write_text('{"model":"rosys.project/1","root":"."}')
            store=Store(load_profile(profile))
            schema=json.loads(SCHEMA.read_bytes())
            encoder=FrameEncoder(schema)
            group=encoder.groups[0]
            packet=encoder.frame(group,15000,{})
            for natural in (True,False):
                name="natural" if natural else "requested"
                directory=store.roots["captures"]/name
                session=CaptureSession(directory,SCHEMA,TOOLS,ShortReplay(packet,natural),{"source":"Synthetic"},store=store)
                if natural:
                    self.assertTrue(session.done.wait(15))
                else:
                    session.stop()
                self.assertIsNone(session.archive_error)
                archive=directory.with_name(name+".zip")
                original=(archive.stat().st_ino,_sha(archive))
                finalize(directory,{},session._new_decoder,store=store)
                self.assertEqual(original,(archive.stat().st_ino,_sha(archive)))
                row=next(x for x in store.list() if x["name"]==name)
                self.assertEqual(row["managed_bytes"],row["bytes"]+archive.stat().st_size)
                with zipfile.ZipFile(archive) as z:
                    self.assertEqual(z.read(name+"/metadata.json"),(directory/"metadata.json").read_bytes())
                store.rename("captures",name,"review")
                assert store.list()[0]["label"]=="review"
                result=store.remove([{"kind":"captures","name":name}],delete=True)
                self.assertEqual(result["bytes_released"],row["managed_bytes"])
                self.assertFalse(archive.exists())
            name="failed"
            directory=store.roots["captures"]/name
            directory.mkdir()
            (directory/"schema.json").write_bytes(SCHEMA.read_bytes())
            (directory/"raw.bin").write_bytes(packet)
            store.mark_managed("captures",name)
            with patch("rosys.workbench.store.export_directory",side_effect=OSError("ZIP fixture I/O error")):
                with self.assertRaisesRegex(OSError,"fixture"):
                    finalize(directory,{},session._new_decoder,store=store)
            meta=json.loads((directory/"metadata.json").read_bytes())
            self.assertEqual(meta["analysis_status"],"failed")
            self.assertEqual((directory/"raw.bin").read_bytes(),packet)
            shared=directory.with_name("failed.zip")
            shared.write_bytes(b"external")
            with self.assertRaises(PermissionError):
                finalize(directory,meta,session._new_decoder,store=store)
            store.remove([{"kind":"captures","name":name}],delete=True)
            self.assertEqual(shared.read_bytes(),b"external")

            name="ledger-interrupted"
            directory=store.roots["captures"]/name
            directory.mkdir()
            (directory/"schema.json").write_bytes(SCHEMA.read_bytes())
            (directory/"raw.bin").write_bytes(packet)
            store.mark_managed("captures",name)
            publish=store._publish
            attempts=0

            def fail_commit(data):
                nonlocal attempts
                attempts+=1
                if attempts==2:
                    raise OSError("archive ledger commit interrupted")
                publish(data)

            with patch.object(store,"_publish",side_effect=fail_commit):
                with self.assertRaisesRegex(OSError,"commit interrupted"):
                    finalize(directory,{},session._new_decoder,store=store)
            archive=directory.with_name(name+".zip")
            self.assertTrue(archive.exists())
            raw_hash=_sha(directory/"raw.bin")
            finalize(directory,{},session._new_decoder,store=store)
            self.assertEqual(raw_hash,_sha(directory/"raw.bin"))
            row=next(x for x in store.list() if x["name"]==name)
            self.assertEqual(row["managed_bytes"],row["bytes"]+archive.stat().st_size)
            store.remove([{"kind":"captures","name":name}],delete=False)
            self.assertTrue(archive.exists())
            self.assertFalse(any(x["name"]==name for x in store.list()))
