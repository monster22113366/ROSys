"""G6 package-rename oracle against released V2.2 files and production V2.3 APIs."""
import base64
import hashlib
import json
import shutil
import sys
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from independent_tests.verify_v22 import segments, tree, TEMPLATE
from rosys.workbench import deployment as deploy, deployment_history as history
from rosys.workbench.server import State, create_app

V22 = TEMPLATE.parent / "v22-release"
MODULES = ("o01", "o04")
POINT = "firmware/CMakeLists.txt"
SETTINGS = {"target": "1_blinky", "integration": POINT}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def install_v22(root):
    """Reproduce the published unsigned V2.2 ledger from frozen release bytes."""
    files, created, versions = {}, [], {}
    original = (root/POINT).read_bytes()
    relative = "../tools/rosys/observe.cmake"
    data = original.rstrip(b"\r\n") + ('\n# ROSys package integration\nset(ROSYS_TARGET "1_blinky")\n'
        'include("${CMAKE_CURRENT_LIST_DIR}/'+relative+'")\n').encode()
    (root/POINT).write_bytes(data)
    files[POINT]=digest(data)
    assets = {"observe.cmake": V22/"integration/toolkit/observe.cmake"}
    for module in MODULES:
        base = V22/"packages"/module
        manifest = json.loads((base/"package.json").read_bytes())
        versions[module] = manifest["version"]
        assets.update({relative:base/relative for relative in manifest["files"]})
    for relative, source in assets.items():
        path = root/"tools/rosys"/relative
        for folder in reversed(list(path.parents)):
            if folder.is_relative_to(root) and not folder.exists():
                folder.mkdir()
                created.append(folder.relative_to(root).as_posix())
        shutil.copyfile(source,path)
        files[path.relative_to(root).as_posix()] = digest(path.read_bytes())
    record = dict(model="rosys.cmake-observation/2", files=files,
                  originals={POINT:base64.b64encode(original).decode()},target="1_blinky",
                  integration=POINT,packages=versions,directory_log=created)
    (root/deploy.OWNER).write_text(json.dumps(record,indent=2))
    return record


def variant(base, name, *, put=(), remove=(), rename=None, both=(), config=None):
    out=base/name
    shutil.copytree(deploy.PACKAGES,out)
    for module in MODULES:
        folder=out/module
        path=folder/"package.json"
        row=json.loads(path.read_bytes())
        row["version"]=name
        for relative in both:
            (folder/relative).parent.mkdir(parents=True,exist_ok=True)
            (folder/relative).write_text("shared tool file\n")
            row["files"].append(relative)
        if module=="o04":
            for relative in put:
                (folder/relative).parent.mkdir(parents=True,exist_ok=True)
                (folder/relative).write_text("release member "+relative+"\n")
                row["files"].append(relative)
            for relative in remove:
                if relative in row["files"]:
                    row["files"].remove(relative)
                    (folder/relative).unlink()
            if rename:
                old=next(p for p in row["files"] if p.endswith(".py"))
                (folder/rename).parent.mkdir(parents=True,exist_ok=True)
                (folder/old).rename(folder/rename)
                row["files"][row["files"].index(old)]=rename
                entry=folder/row["entry"]
                entry.write_text(entry.read_text().replace(old,rename))
            if config:
                old=row["config"]
                (folder/old).rename(folder/config)
                row["config"]=config
                row["files"][row["files"].index(old)]=config
        path.write_text(json.dumps(row))
    return out


def fixture(source):
    shutil.copytree(TEMPLATE,source)
    cmake=source/"CMakeLists.txt"
    cmake.write_text(cmake.read_text().replace("board_sample","1_blinky"))
    (source/"tools/keep-empty").mkdir(parents=True)
    (source/"tools/user.txt").write_text("user-owned\n")


def verify(output):
    output.mkdir(parents=True)
    source=output/"external"
    fixture(source)
    pristine=tree(source,omit_build=True)
    initial=deploy.build(source,"build/pristine",False,settings=SETTINGS)
    assert initial["ok"],initial
    baseline=segments(initial["elf"])
    assert deploy.scan(source)["selected"]["name"]=="1_blinky"
    old=install_v22(source)
    installed=tree(source,omit_build=True)
    assert deploy.build(source,"build/v22",True,settings=SETTINGS)["ok"]
    old_only=output/"old-only"
    shutil.copytree(source,old_only,ignore=shutil.ignore_patterns("build"))
    project=output/"registry/primary"
    project.mkdir(parents=True)
    profile=project/"rosys.project.json"
    profile.write_text('{"model":"rosys.project/1","root":"."}')
    state=State(profile,projects_root=project.parent)
    report={"target":"1_blinky","initial":initial,"stages":{}}
    with patch.object(history,"AUTHORITY",output/".ownership-test-key"), TestClient(create_app(state),raise_server_exceptions=False) as client:
        def api(path,body=None,expect=200,ai=False):
            key=state.ai_token if ai else state.ui_token
            response=client.request("POST" if body is not None else "GET","/api/v1"+path,json=body,
                                    headers={"Authorization":"Bearer "+key})
            assert response.status_code==expect,(path,response.status_code,response.text)
            return response.json() if expect != 500 else response.text
        key=api("/project/register",{"path":str(source)})["id"]
        api("/projects/activate",{"id":key})
        auto=api("/project/scan")
        assert auto["selected"]["name"]=="1_blinky"
        api("/projects/"+key,{"operation":"edit","settings":{"build":SETTINGS}})
        assert api("/project/scan")["selected"]["status"]=="specified"

        def reviewed(expect_ops=()):
            before=tree(source,omit_build=True)
            plan=api("/deployment/preview")
            assert not plan["conflicts"],plan["conflicts"]
            ops={row["path"]:row["operation"] for row in plan["files"]}
            for relative,op in expect_ops:
                assert ops["tools/rosys/"+relative]==op,ops
            assert tree(source,omit_build=True)==before
            return plan,ops

        preview,ops=reviewed((("generate_execution.py","remove"),("execution/generate_runtime.py","add")))
        report["stages"]["v22-to-v23"]=ops
        assert preview["installed_versions"]==old["packages"] and preview["target"]=="1_blinky"
        body={"confirmed":True,"plan_id":preview["id"]}
        api("/deployment/apply",body|{"confirmed":False},403)
        api("/deployment/apply",body,403,ai=True)
        assert tree(source,omit_build=True)==installed
        old_generator=source/"tools/rosys/generate_execution.py"
        old_bytes=old_generator.read_bytes()
        old_generator.write_bytes(old_bytes+b"\n# local edit\n")
        api("/deployment/apply",body,400)
        conflicts=api("/deployment/preview")["conflicts"]
        assert any("generate_execution.py" in row for row in conflicts)
        old_generator.write_bytes(old_bytes)
        preview,_=reviewed()
        writer=deploy._write
        fired=[]
        def fail(path,data):
            if path.name=="deployment.json" and not fired:
                fired.append(True)
                raise OSError("fixture: commit failure after package add/update/remove")
            writer(path,data)
        with patch.object(deploy,"_write",fail):
            api("/deployment/apply",body|{"plan_id":preview["id"]},500)
        assert fired and tree(source,omit_build=True)==installed
        assert deploy.build(source,"build/recovered-v22",True,settings=SETTINGS)["ok"]
        assert deploy.rollback(old_only)["changed"] and tree(old_only,omit_build=True)==pristine

        occupied=source/"tools/rosys/execution/generate_runtime.py"
        occupied.parent.mkdir()
        occupied.write_text("unmanaged project file\n")
        protected=tree(source,omit_build=True)
        assert any("非本部署文件" in row for row in api("/deployment/preview")["conflicts"])
        assert tree(source,omit_build=True)==protected
        occupied.unlink()
        occupied.parent.rmdir()

        config=source/"tools/rosys/execution_config.json"
        cfg=config.read_bytes()
        config.write_bytes(cfg+b"\n")
        preview,_=reviewed()
        assert "tools/rosys/execution_config.json" in preview["preserved_configs"]
        assert api("/deployment/apply",body|{"plan_id":preview["id"]})["changed"]
        assert not old_generator.exists() and config.read_bytes()==cfg+b"\n"
        builds_after_migration=api("/deployment/verify",{"confirmed":True})
        assert builds_after_migration["ok"],builds_after_migration
        assert segments(builds_after_migration["builds"]["O01=0 / O04=0"]["elf"])==baseline
        api("/deployment/rollback",{"confirmed":True},400)
        config.write_bytes(cfg)

        extra="execution/notes.txt"
        shared="shared/common.txt"
        for name,options,expected in [
            ("same-set",{},(("execution/generate_runtime.py","keep"),)),
            ("added",{"put":(extra,),"both":(shared,)},((extra,"add"),(shared,"add"))),
            ("removed",{"both":(shared,),"remove":(shared,)},((extra,"remove"),(shared,"keep"))),
            ("renamed",{"both":(shared,),"remove":(shared,),"rename":"execution/renamed.py"},
             (("execution/generate_runtime.py","remove"),("execution/renamed.py","add"))),
            ("combined",{"put":("extra/new.txt",),"rename":"execution/final.py"},
             ((shared,"remove"),("execution/renamed.py","remove"),("execution/final.py","add"),("extra/new.txt","add"))),
        ]:
            release=variant(output,name,**options)
            with patch.object(deploy,"PACKAGES",release):
                preview,ops=reviewed(expected)
                assert api("/deployment/apply",body|{"plan_id":preview["id"]})["changed"]
                report["stages"][name]=ops
                for relative,operation in expected:
                    data=source/"tools/rosys"/relative
                    assert data.exists()==(operation!="remove"),data
                if name=="removed":
                    record=json.loads((source/deploy.OWNER).read_bytes())
                    assert record["owners"]["tools/rosys/"+shared]==["o01"]
        # Current shipped files do not include the arbitrary latest fixture generator.
        matrix=api("/deployment/verify",{"confirmed":True})
        assert matrix["ok"] and len(matrix["builds"])==4,matrix
        assert segments(matrix["builds"]["O01=0 / O04=0"]["elf"])==baseline
        detached=output/"detached"
        shutil.copytree(source,detached,ignore=shutil.ignore_patterns("build"))
        assert deploy.build(detached,"build/standalone",True,settings=SETTINGS)["ok"]
        record_path=source/deploy.OWNER
        genuine=record_path.read_bytes()
        user=source/"tools/rosys/user-local.txt"
        user.write_text("not ours\n")
        modified=json.loads(genuine)
        modified["files"]["tools/rosys/user-local.txt"]=digest(user.read_bytes())
        record_path.write_text(json.dumps(modified))
        api("/deployment/rollback",{"confirmed":True},400)
        assert user.read_text()=="not ours\n"
        record_path.write_bytes(genuine)
        user.unlink()
        moved=variant(output,"unsafe-config-rename",config="renamed-config.json")
        with patch.object(deploy,"PACKAGES",moved):
            assert any("配置路径变更" in row for row in api("/deployment/preview")["conflicts"])
        assert api("/deployment/rollback",{"confirmed":True})["changed"]
        assert tree(source,omit_build=True)==pristine
    report.update(baseline_load_segments=baseline,arm_after_v22=builds_after_migration,arm_final=matrix,
                  transaction_restored=True,shared_preserved=True,unmanaged_preserved=True,
                  old_release_independent_rollback=True,pristine_restored=True,stale_confirmation_refused=True)
    (output/"upgrade.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print("PASS frozen V2.2 → V2.3 / add / remove / rename / combined, 1_blinky, ARM 4-way PT_LOAD, transaction and full rollback")


if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--fixture":
        source=Path(sys.argv[2]).resolve()
        fixture(source)
        install_v22(source)
        print(source)
    else:
        verify(Path(sys.argv[1]).resolve())
