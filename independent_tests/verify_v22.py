"""G5-oriented HTTP, read-only, deployment transaction and ARM target verification."""
import hashlib
import json
import shutil
import sys
from pathlib import Path
from unittest.mock import patch

from elftools.elf.elffile import ELFFile
from fastapi.testclient import TestClient
from rosys.workbench import deployment
from rosys.workbench.server import State, create_app

TEMPLATE=Path(__file__).resolve().parents[1]/"tests/fixtures/cmake-external"


def digest(value):
    return hashlib.sha256(value).hexdigest()


def tree(root, omit_build=False):
    result={}
    for path in sorted(root.rglob("*")):
        rel=path.relative_to(root).as_posix()
        if omit_build and rel.split("/")[0]=="build":
            continue
        result[rel]=digest(path.read_bytes()) if path.is_file() else "directory"
    return result


def segments(path):
    with open(path,"rb") as file:
        elf=ELFFile(file)
        return [{k:s[k] for k in ("p_vaddr","p_paddr","p_filesz","p_memsz","p_flags")}|{"sha256":digest(s.data())}
                for s in elf.iter_segments() if s["p_type"]=="PT_LOAD"]


def fixture(root,body):
    root.mkdir(parents=True)
    (root/"CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.20)\n"+body)
    (root/"main.c").write_text("int main(void){return 0;}\n")
    return root


def verify(out):
    base=out/"cases"; registry=base/"registry"
    startup=registry/"primary"
    startup.mkdir(parents=True)
    p=startup/"rosys.project.json"
    p.write_text('{"model":"rosys.project/1","root":".","hardware":{"backend":"mock","enabled":false}}')
    outer=base/"external"
    target=outer/"board"
    shutil.copytree(TEMPLATE,target)
    (target/"program.ioc").write_text("Mcu.CPN=STM32F429ZGT6\n")
    pristine=deployment.build(target,"build/pristine",False)
    assert pristine["ok"],pristine
    cases={
      "board":target,
      "literal":fixture(outer/"literal","project(literal C)\nadd_executable(literal main.c)\n"),
      "variable":fixture(outer/"variable","project(variable C)\nadd_executable(${PROJECT_NAME} main.c)\n"),
      "multi":fixture(outer/"multi","project(multi C)\nadd_executable(a main.c)\nadd_executable(b main.c)\n"),
      "manual":fixture(outer/"manual","project(manual C)\ninclude(firmware.cmake)\n"),
      "has-tools":fixture(outer/"has-tools","project(keep C)\nadd_executable(keep main.c)\n"),
    }
    (cases["manual"]/"firmware.cmake").write_text("add_executable(hand main.c)\n")
    (cases["has-tools"]/"tools/telemetry").mkdir(parents=True)
    (cases["has-tools"]/"tools/telemetry/native.txt").write_text("keep")
    cache=cases["variable"]/"build/metadata"
    cache.mkdir(parents=True)
    (cache/"CMakeCache.txt").write_text(f"CMAKE_HOME_DIRECTORY:INTERNAL={cases['variable']}\nCMAKE_GENERATOR:INTERNAL=Ninja\n")
    (cache/"artifact-only.elf").write_bytes(b"placeholder file name")
    # A real source corpus call in this test is opt-in and reads only.
    state=State(p,projects_root=registry)
    result={"profiles":{}}
    with TestClient(create_app(state)) as client:
        def http(path,method="GET",body=None,ai=False,code=200):
            response=client.request(method,"/api/v1"+path,json=body,
                         headers={"Authorization":"Bearer "+(state.ai_token if ai else state.ui_token)})
            assert response.status_code==code,(path,response.status_code,response.text[:700])
            return response.json()
        def register(root,label):
            key=http("/project/register","POST",{"path":str(root),"label":label})["id"]
            http("/projects/activate","POST",{"id":key})
            return key
        def edit(key,target,integration=None,**settings):
            return http("/projects/"+key,"POST",{"operation":"edit","settings":{"build":dict(target=target,integration=integration,**settings)}})
        keys={}
        for label,root in cases.items():
            before=tree(root)
            key=keys[label]=register(root,label)
            scan=http("/project/scan")
            pre={select:http("/deployment/preview?modules="+select) for select in ("o01","o04","o01,o04")}
            assert tree(root)==before
            result["profiles"][label]=dict(targets=scan["targets"],builds=scan["dirs"],preview_readonly=True,
                 initial={m:{"target":v["target"],"conflicts":v["conflicts"]} for m,v in pre.items()})
            if label=="board":
                assert all(v["target"]=="board_sample" and v["integration"]=="firmware/CMakeLists.txt" and not v["conflicts"] for v in pre.values())
            elif label=="literal":
                assert scan["targets"]==["literal"]
            elif label=="variable":
                assert scan["targets"]==["variable"] and scan["dirs"][0]["generator"]=="Ninja"
        http("/projects/activate","POST",{"id":keys["multi"]})
        assert http("/deployment/preview")["conflicts"]
        before=tree(cases["multi"])
        http("/project/configure","POST",{},code=403)
        proof=http("/project/configure","POST",{"confirmed":True})
        assert proof["scan"]["targets"]==["a","b"] and tree(cases["multi"])==before
        edit(keys["multi"],"b",directory=proof["directory"])
        assert http("/deployment/preview")["target"]=="b"
        result["multi_confirmed_file_api"]=proof["scan"]["target_details"]
        http("/projects/activate","POST",{"id":keys["manual"]})
        edit(keys["manual"],"hand","CMakeLists.txt")
        assert not http("/deployment/preview")["conflicts"]
        http("/projects/activate","POST",{"id":keys["has-tools"]})
        edit(keys["has-tools"],"keep")
        assert http("/deployment/preview?modules=o01")["conflicts"]
        assert not http("/deployment/preview?modules=o04")["conflicts"]
        http("/projects/activate","POST",{"id":keys["board"]})
        pre=http("/deployment/preview?modules=o01")
        original=tree(target,omit_build=True)
        body={"plan_id":pre["id"],"confirmed":True,"modules":["o01"]}
        http("/deployment/apply","POST",body|{"confirmed":False},code=403)
        http("/deployment/apply","POST",body,ai=True,code=403)
        assert tree(target,omit_build=True)==original
        link=target/"firmware/CMakeLists.txt"
        content=link.read_bytes()
        link.write_bytes(content+b"\n# changed since plan\n")
        http("/deployment/apply","POST",body,code=400)
        assert link.read_bytes()!=content
        link.write_bytes(content)
        edit(keys["board"],"board_sample","firmware/CMakeLists.txt")
        pre=http("/deployment/preview?modules=o01")
        assert http("/deployment/apply","POST",body|{"plan_id":pre["id"]})["changed"]
        http("/deployment/apply","POST",body|{"plan_id":pre["id"]},code=409)
        pre=http("/deployment/preview?modules=o04")
        assert http("/deployment/apply","POST",body|{"plan_id":pre["id"],"modules":["o04"]})["changed"]
        same=http("/deployment/preview")
        assert not http("/deployment/apply","POST",{"plan_id":same["id"],"confirmed":True})["changed"]
        builds=http("/deployment/verify","POST",{"confirmed":True})
        assert builds["ok"],builds
        assert segments(pristine["elf"])==segments(builds["builds"]["O01=0 / O04=0"]["elf"])
        assert all(x["target"]=="board_sample" and Path(x["elf"]).name=="application-image.elf" and
                   Path(x["map"]).name=="board-layout.map" for x in builds["builds"].values())
        config=target/"tools/rosys/execution_config.json"
        original_config=config.read_bytes()
        config.write_text(original_config.decode()+"\n")
        current=http("/deployment/preview")
        assert "tools/rosys/execution_config.json" in current["preserved_configs"]
        assert not http("/deployment/apply","POST",{"plan_id":current["id"],"confirmed":True})["changed"]
        assert config.read_bytes()==original_config+b"\n"
        http("/deployment/rollback","POST",{"confirmed":True},code=400)
        config.write_bytes(original_config)
        snapshot=base/"detached"
        shutil.copytree(target,snapshot,ignore=shutil.ignore_patterns("build"))
        detached=deployment.build(snapshot,"build/standalone",True)
        assert detached["ok"],detached
        assert all(not p.is_symlink() for p in snapshot.rglob("*"))
        updated=base/"packages-update"
        shutil.copytree(deployment.PACKAGES,updated)
        descriptor=updated/"o04/package.json"
        package=json.loads(descriptor.read_bytes())
        package["version"]="1.0.1-fixture"
        descriptor.write_text(json.dumps(package))
        generator=next(f for f in package["files"] if f.endswith(".py"))
        source=updated/"o04"/generator
        source.write_bytes(source.read_bytes()+b"\n# staged package update\n")
        with patch.object(deployment,"PACKAGES",updated):
            prior=tree(target,omit_build=True)
            update=http("/deployment/preview?modules=o04")
            assert tree(target,omit_build=True)==prior and update["versions"]["o04"]=="1.0.1-fixture"
            assert http("/deployment/apply","POST",{"plan_id":update["id"],"confirmed":True,"modules":["o04"]})["changed"]
            assert (target/"tools/rosys"/generator).read_bytes()==source.read_bytes()
            assert config.read_bytes()==original_config
        result["versioned_update_preserves_project_config"]=True
        assert http("/deployment/rollback","POST",{"confirmed":True})["changed"]
        assert tree(target,omit_build=True)==original
        result.update(arm=builds,baseline_load_segments=segments(pristine["elf"]),standalone=detached,
                      identical_off_segments=True,rollback_preserves_files=True)
    failed=base/"transaction"
    shutil.copytree(deployment.TEMPLATE,failed)
    (failed/"tools").mkdir()
    (failed/"tools/keep").write_text("unmanaged")
    baseline=tree(failed)
    old=deployment._write
    def fail_record(path,data):
        if path.name=="deployment.json":
            raise OSError("injected record failure")
        old(path,data)
    with patch.object(deployment,"_write",fail_record):
        try:
            deployment.apply(failed,deployment.plan(failed)[0]["id"])
        except OSError as error:
            assert "injected" in str(error)
        else:
            raise AssertionError("injection not reached")
    assert tree(failed)==baseline
    result["failed_apply_tree_restored"]=True
    (out/"external-arm.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print("External previews, target/config selection, ARM 4-way PT_LOAD, detached build and rollback passed")


if __name__=="__main__":
    out=Path(sys.argv[1]).resolve()
    out.mkdir(parents=True,exist_ok=True)
    verify(out)
