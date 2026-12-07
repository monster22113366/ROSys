"""G3 lifecycle, isolation, time and model validation against the production API."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from rosys.motion.state import live_source
from rosys.motion.trace import Renderer
from rosys.workbench.server import State, create_app
from rosys.workbench.telemetry import series, report_data
from rosys.workbench.demo import SCHEMA


class WorkspaceApi(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.scope=self.base/"registry"
        self.primary=self.scope/"primary"
        self.primary.mkdir(parents=True)
        self.external=self.base/"external"
        self.external.mkdir()
        self.config=self.primary/"rosys.project.json"
        self.config.write_text(json.dumps(dict(model="rosys.project/1",root=".",name="Primary")))
        self.state=State(self.config,projects_root=self.scope)
        self.addCleanup(self.state.terminals.shutdown)
        self.client=TestClient(create_app(self.state))
        self.ui={"Authorization":"Bearer "+self.state.ui_token}
        self.ai={"Authorization":"Bearer "+self.state.ai_token}

    def query(self,path,method="GET",headers=None,**kwargs):
        return self.client.request(method,"/api/v1"+path,headers=self.ui if headers is None else headers,**kwargs)

    def item(self,name,managed=False):
        root=self.state.store.roots["analysis"]/name
        root.mkdir(parents=True)
        (root/"metadata.json").write_text('{"source":"Synthetic","project_name":"Primary"}')
        (root/"summary.md").write_text("observed")
        if managed:
            self.state.store.mark_managed("analysis",name)
        return root

    def test_registration_context_and_permissions(self):
        text="add_executable(existing main.c)\n"
        (self.external/"CMakeLists.txt").write_text(text)
        browser=self.query("/project/directories",params={"path":str(self.base)}).json()
        self.assertIn(str(self.external),[p["path"] for p in browser["entries"]])
        self.assertEqual(self.query("/project/directories",headers=self.ai).status_code,403)
        self.assertEqual(self.query("/project/scan-directory",params={"path":str(self.external)}).json()["targets"],["existing"])
        original=self.item("Normal")
        headers=self.ui|{"X-ROSys-Project":self.state.profile.sha256}
        selected=self.query("/project/register","POST",json={"path":str(self.external),"label":"External"})
        self.assertEqual(selected.status_code,200,selected.text)
        key=selected.json()["id"]
        p=self.query("/projects/activate","POST",json={"id":key})
        self.assertEqual(p.status_code,200,p.text)
        self.assertEqual(self.query("/experiments",headers=headers).status_code,409)
        self.assertEqual(self.query("/experiments").json(),[])
        self.assertEqual(self.query("/projects/activate","POST",json={"id":"primary"}).status_code,200)
        self.assertEqual(self.query("/projects/"+key,"DELETE").status_code,200)
        self.assertEqual((self.external/"CMakeLists.txt").read_text(),text)
        self.assertTrue(original.exists())

    def test_rename_bulk_removal_and_ownership(self):
        owned=self.item("managed",True)
        previous=self.item("external")
        result=self.query("/experiments/rename","POST",json={"kind":"analysis","name":"managed","label":"诊断记录"})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()["label"],"诊断记录")
        self.assertTrue(any(x.get("label")=="诊断记录" and x["name"]=="managed" for x in self.query("/experiments").json()))
        def remove(names,mode,confirm=True,headers=None):
            return self.query("/experiments/remove","POST",headers=headers,
                              json=dict(items=[dict(kind="analysis",name=n) for n in names],mode=mode,confirmed=confirm))
        self.assertEqual(remove(["managed"],"delete",headers=self.ai).status_code,403)
        self.assertNotEqual(remove(["managed"],"delete",False).status_code,200)
        self.assertNotEqual(remove(["managed","external"],"delete").status_code,200)
        self.assertTrue(owned.exists() and previous.exists())
        self.assertEqual(remove(["external"],"hide").status_code,200)
        self.assertTrue(previous.exists())
        self.assertEqual(remove(["managed"],"delete").status_code,200)
        self.assertFalse(owned.exists())
        self.assertEqual(self.query("/experiments").json(),[])

    def test_proposals_duplicate_expiration_and_rejection(self):
        def propose(reason):
            p=self.query("/ai/propose","POST",headers=self.ai,json={"action":"build","reason":reason})
            self.assertEqual(p.status_code,200,p.text)
            return p.json()
        p=propose("request")
        self.assertEqual(propose("request")["id"],p["id"])
        prefix="/ai/proposals/"+p["id"]
        self.assertEqual(self.query(prefix+"/approve","POST",headers=self.ai).status_code,403)
        self.assertEqual(self.query(prefix+"/reject","POST").json()["status"],"rejected")
        self.assertNotEqual(self.query(prefix+"/approve","POST").status_code,200)
        pending=propose("expiration")
        with patch("rosys.workbench.server.time.time",return_value=pending["expires"]+10):
            self.assertNotEqual(self.query("/ai/proposals/"+pending["id"]+"/approve","POST").status_code,200)
            latest=self.query("/ai/proposals").json()[-1]
        self.assertEqual(latest["status"],"expired")
        self.assertEqual(self.state.controller.status()["operations"],[])

    def test_configured_generic_pose_uses_named_group(self):
        config=dict(model="rosys.rigid/1",name="Generic",size=[.15,.1,.02],height=.25,rgba=[.2,.7,.9,1],
                    source_group="orientation",roll="x",pitch="y",valid="ready",unit="deg",
                    vectors=[dict(name="acc",source_group="vectors",fields=["a","b","c"],unit="m/s²",frame="local",scale=.1)])
        saved=self.query("/motion/config?alternate=true","PUT",json=config)
        self.assertEqual(saved.status_code,200,saved.text)
        source=live_source({"orientation":50,"vectors":50})
        source.push("orientation",42,dict(x=90,y=0,ready=1))
        source.push("vectors",42,dict(a=0,b=2,c=0))
        source.push("orientation",20042,dict(x=90,y=0,ready=0))
        renderer=Renderer(self.state.layout_path.parent/"rigid-model.json")
        self.assertEqual(renderer.sample(source,42)["attitude"],"measured")
        self.assertAlmostEqual(renderer.sample(source,42)["poses"][4],.70711,places=5)
        self.assertEqual(renderer.sample(source,42)["vectors"],[(0,2,0)])
        self.assertEqual(renderer.sample(source,20042)["attitude"],"unknown:invalid")
        self.assertNotEqual(self.query("/motion/config?alternate=true","PUT",json=config|{"size":[-1,2,1]}).status_code,200)
        self.assertEqual(self.query("/motion/config?alternate=true").json(),config)


class TelemetryRange(unittest.TestCase):
    def test_origin_and_extrema_are_independent_of_view(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            (path/"data").mkdir()
            (path/"schema.json").write_bytes(SCHEMA.read_bytes())
            with (path/"data/imu.csv").open("w",newline="") as file:
                writer=csv.writer(file)
                writer.writerow(["timestamp_us","sequence","roll","pitch"])
                for n in range(200):
                    writer.writerow([10001+n,n,900 if n==93 else -700 if n==98 else n/10,n/9])
            rows=series(path,["imu/roll","imu/pitch"],10051,10151,17)
            self.assertEqual(rows[0]["origin_us"],10001)
            self.assertEqual(rows[0]["stats"]["count"],101)
            self.assertLessEqual(len(rows[0]["points"]),17)
            self.assertEqual(max(v for _,v in rows[0]["points"]),900)
            self.assertEqual(min(v for _,v in rows[0]["points"]),-700)
            compared=series(path,["imu/roll","imu/pitch"],50,150,17,relative=True)
            self.assertEqual(compared,rows)
            archived=report_data(path,{"source":"Synthetic"})
            self.assertEqual(archived["origin_us"],10001)
            self.assertEqual({c["name"] for c in archived["groups"][0]["fields"]},{"roll","pitch"})


if __name__=="__main__":
    unittest.main()
