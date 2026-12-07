"""Start an unpacked offline delivery and read analyzed data over HTTP on a private port."""
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time
from urllib.request import Request, urlopen


def main():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port=s.getsockname()[1]
    env = os.environ.copy()
    env.pop("ROSYS_V2_PYTHON",None)
    env.pop("ROSYS_V2_WHEELHOUSE",None)
    with tempfile.TemporaryDirectory(prefix="rosys-delivery-smoke-") as work:
        env.update(ROSYS_V2_PORT=str(port),ROSYS_V2_PROJECTS=str(Path(work)/"projects"))
        path=Path(work)/"server.log"
        with path.open("wb") as output:
            server=subprocess.Popen(["bash","scripts/start-v2"],env=env,stdout=output,stderr=subprocess.STDOUT)
        try:
            timeout = time.monotonic()+90
            while time.monotonic()<timeout:
                log=path.read_text(errors="replace")
                match=re.search(r"工作台: (http://[^/]+)/#token=(\S+)",log)
                if match:
                    address,token=match.groups()
                    break
                if server.poll() is not None:
                    raise RuntimeError("启动失败\n"+log.split("ROSys 工作台")[0][-6000:])
                time.sleep(.2)
            else:
                raise TimeoutError("启动超过 90 秒")

            def get(path):
                req=Request(address+path,headers={"Authorization":"Bearer "+token})
                with urlopen(req,timeout=12) as response:
                    return response.read()
            for _ in range(50):
                try:
                    html=get("/")
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise TimeoutError("HTTP 入口不可用")
            assert b"/assets/workbench-" in html or b"./assets/workbench-" in html
            reg=json.loads(get("/api/v1/projects"))
            assert {r["id"] for r in reg["projects"]}=={"ROSys_Demo","ROSys_Integration_Test"}
            status=json.loads(get("/api/v1/status"))
            assert status["backend"]=="mock" and not status["hardware_allowed"]
            items=json.loads(get("/api/v1/experiments"))
            assert len(items)==8,items
            fault=json.loads(get("/api/v1/analysis/Fault/profile"))
            assert fault["cpu"]["unknown"]==14651 and fault["cpu"]["utilization"] is None
            statics=json.loads(get("/api/v1/memory/Stress"))
            assert statics["metadata"]["machine"]=="EM_ARM"
            print("PASS bash scripts/start-v2", "wheelhouse + prebuilt assets + 2 projects + 8 records")
            print("PASS Mock, ELF EM_ARM, Fault 14651 us unknown; local endpoint",address)
        finally:
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__=="__main__":
    main()
