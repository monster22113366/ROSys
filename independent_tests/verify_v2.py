"""Independent checks on published ARM, V1, single-core and time-budget artifacts."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from tests.verify_real import verify


def record(path):
    return json.loads(path.read_text())


def check_demo(project):
    facts = {}
    for label in ("normal", "stress"):
        data = verify(project / f"build-{label}.json")
        assert data["passed"], data["problems"]
        facts[label + "_ELF"] = data["regions"]
    for name in ("Normal","Stress","Fault"):
        root = project / "rosys_data"
        raw = record(root / (name + ".execution.json"))
        report = record(root / f"analysis/{name}/profile.json")
        capture = root / "captures" / name
        meta = record(capture / "metadata.json")
        assert raw["source"] == report["source"] == meta["source"] == "Synthetic"
        assert raw["clock_domain"] == meta["clock_domain"] and raw["build"] == meta["build"]
        begin, end = raw["window"].values()
        cursor = begin
        by_kind = Counter()
        exclusive = Counter()
        for interval in raw["intervals"]:
            a, b = interval["start_us"], interval["end_us"]
            assert cursor <= a < b <= end
            by_kind["unknown"] += a-cursor
            by_kind[interval["kind"]] += b-a
            exclusive[interval["call"]] += b-a
            cursor = b
        by_kind["unknown"] += end-cursor
        for i, interval in enumerate(report["intervals"]):
            assert interval["start_us"] == (report["intervals"][i-1]["end_us"] if i else begin)
            assert interval["end_us"] > interval["start_us"]
        assert report["intervals"][-1]["end_us"] == end
        busy = end-begin-by_kind["idle"]-by_kind["unknown"]
        expected = dict(busy=busy, idle=by_kind["idle"], unknown=by_kind["unknown"])
        assert all(report["cpu"][k] == v for k,v in expected.items())
        assert report["cpu"]["utilization"] is None if name == "Fault" else report["cpu"]["utilization"] == busy/(end-begin)
        assert all(c["exclusive"] == exclusive[c["id"]] for c in report["calls"])
        jobs = raw["tasks"][0]["jobs"]
        deadline = raw["tasks"][0]["deadline_us"]
        responses = [job["finish_us"]-job["release_us"] for job in jobs]
        missed = sum(x > deadline for x in responses)
        assert report["realtime"][0]["missed"] == missed
        assert report["realtime"][0]["max_response_us"] == max(responses)
        assert (missed>0) == (name=="Stress")
        heaps = [pool for pool in report["memory"] if pool["id"]=="heap"]
        expected_heap = max(sample["used_bytes"] for sample in next(p["samples"] for p in raw["memory"] if p["id"]=="heap"))
        assert heaps[0]["latest"]["peak_bytes"] == expected_heap
        assert (heaps[0]["latest"]["failures"]>0) == (name=="Stress")
        with (capture/"data/imu.csv").open() as file:
            rows=list(csv.DictReader(file))
        assert len(rows)>400 and len({row["roll"] for row in rows})>100
        assert (meta["offline_export"]["errors"].get("crc", 0)>0) == (name=="Fault")
        facts[name] = dict(**expected, max_response_us=max(responses), misses=missed, heap_peak=expected_heap,
                           imu_frames=len(rows), raw_sha256=meta["raw_sha256"], build=meta["build"])
    return facts


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("project",type=Path)
    print(json.dumps(check_demo(parser.parse_args().project),ensure_ascii=False, indent=2))
