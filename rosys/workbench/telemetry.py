"""O01 post-processing of authoritative V1 bytes and production CSV consumption."""
import csv
import json
import math
import tempfile
from collections import Counter
from contextlib import ExitStack
from pathlib import Path

from rosys.memory.report import dumps, render
from .store import export_directory, _sha

INVALID_TIME = 2**64 - 1
REPORT_TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "telemetry.html"


def decode_csv(directory, schema, decoder):
    names = {g["id"]: g["name"] for g in schema["groups"]}
    data = directory / "data"
    data.mkdir(exist_ok=True)
    counts, gaps, previous = Counter(), Counter(), {}
    with tempfile.TemporaryDirectory(prefix=".decode-", dir=directory) as tmp, ExitStack() as stack:
        raw = stack.enter_context((directory / "raw.bin").open("rb"))
        writers = {}
        while True:
            block = raw.read(65536)
            for frame in decoder.feed(block, final=not block):
                group, seq, stamp, fields = frame.group_id, frame.sequence, frame.timestamp_us, frame.fields
                name = names[group]
                if "/" in name or "\\" in name or name.startswith("."):
                    raise ValueError("非法信号组名")
                if name not in writers:
                    file = stack.enter_context((Path(tmp) / f"{name}.csv").open("w", newline=""))
                    writers[name] = csv.writer(file)
                    writers[name].writerow(["timestamp_us", "sequence", *fields])
                writers[name].writerow([stamp, seq, *fields.values()])
                counts[name] += 1
                if name in previous:
                    delta = (seq - previous[name]) & 0xffffffff
                    if 1 < delta < 0x80000000:
                        gaps[name] += delta - 1
                previous[name] = seq
            if not block:
                break
        stack.close()
        for path in Path(tmp).iterdir():
            path.replace(data / path.name)
    result = dict(frames=dict(counts), errors=dict(decoder.errors), sequence_gaps=dict(gaps))
    if hasattr(decoder, "problem"):
        result.update(identity=decoder.identity, reported=decoder.reported, continuity=dict(decoder.counts),
                      valid_start_offset=decoder.start, problem=decoder.problem)
    return result


def write_metadata(directory, meta):
    path = directory / ".metadata.json.tmp"
    path.write_text(dumps(meta, indent=2), encoding="utf-8")
    path.replace(directory / "metadata.json")


def catalog(directory):
    from rosys.motion.capture import columns
    path = directory if directory.is_file() else directory / "schema.json"
    schema = json.loads(path.read_text())
    return [dict(group=g["name"], hz=g.get("hz"), fields=columns(schema, g))
            for g in schema["groups"] if g.get("enabled")]


def _range_stats(series):
    values = [v for _, v in series if v is not None]
    return dict(count=len(values), min=min(values, default=None), max=max(values, default=None),
                mean=math.fsum(values)/len(values) if values else None)


def _numeric(raw):
    if raw in ("", None):
        return None
    value = float(raw)
    return value if math.isfinite(value) else None


def _group_rows(directory, group):
    path = directory / "data" / f"{group}.csv"
    if not path.is_file() or path.is_symlink():
        return [], set()
    with path.open(newline="") as file:
        csv_rows = csv.DictReader(file)
        rows = [(stamp, row) for row in csv_rows if 0 <= (stamp := int(row["timestamp_us"])) < 2**53]
        rows.sort(key=lambda item: item[0])
        return rows, set(csv_rows.fieldnames or ())


def _envelope(points, limit):
    if len(points) <= limit:
        return points
    size = math.ceil(len(points) / max(1, (limit - 2) // 3))
    out = [points[0]]
    for start in range(1, len(points) - 1, size):
        finite, gap = [], None
        for i in range(start, min(start + size, len(points) - 1)):
            if points[i][1] is None:
                if gap is None:
                    gap = i
            else:
                finite.append(i)
        keep = {gap} if gap is not None else set()
        if finite:
            keep.update((min(finite,key=lambda i:points[i][1]),max(finite,key=lambda i:points[i][1])))
        out.extend(points[i] for i in sorted(keep))
    return out + [points[-1]]


def series(directory, fields, start=None, end=None, limit=4000, *, relative=False):
    allowed = {g["group"]: {f["column"]: f for f in g["fields"]} for g in catalog(directory)}
    if start is not None and end is not None and end < start:
        raise ValueError("结束时间早于开始时间")
    output, read = [], {}
    origin = None
    for group in allowed:
        if group.replace("_", "").isalnum():
            rows, present = read[group] = _group_rows(directory, group)
            if rows:
                origin = rows[0][0] if origin is None else min(origin, rows[0][0])
    if relative and origin is not None:
        start = None if start is None else origin+start
        end = None if end is None else origin+end
    for key in fields:
        group, _, field = key.partition("/")
        info = allowed.get(group, {}).get(field)
        if info is None or group not in read:
            raise ValueError(f"未知信号 {key}")
        rows, present = read[group]
        points = [(t,_numeric(row.get(field))) for t,row in rows
                  if field in present and (start is None or t >= start) and (end is None or t <= end)]
        output.append(dict(key=key, unit=info.get("unit"), origin_us=origin, missing=field not in present,
                           stats=_range_stats(points), points=_envelope(points,limit), decimated=len(points)>limit))
    return output


def report_data(directory, meta):
    groups = []
    for group in catalog(directory):
        name = group["group"]
        if not name.replace("_", "").isalnum():
            continue
        rows, present = _group_rows(directory,name)
        if not present:
            continue
        fields = [field for field in group["fields"] if field["column"] in present]
        groups.append(dict(group=group["group"], hz=group["hz"], t=[t for t,_ in rows], fields=[
            dict(name=field["column"],unit=field.get("unit"),value=[_numeric(row.get(field["column"])) for _,row in rows])
            for field in fields]))
    origin = min((group["t"][0] for group in groups if group["t"]),default=None)
    return dict(model="rosys.telemetry.report/1", origin_us=origin, groups=groups, metadata=meta)


def report(directory, meta):
    doc = report_data(directory, meta)
    html = render(doc, REPORT_TEMPLATE.read_text(encoding="utf-8"))
    target = directory / ".report.html.tmp"
    target.write_text(html, encoding="utf-8")
    target.replace(directory / "report.html")
    (directory / "summary.md").write_text(
        f"# {meta.get('name', directory.name)}\n\n来源 {meta.get('source', '未知')}\n\n{meta['offline_export']}\n", encoding="utf-8")


def finalize(directory, meta, decoder_factory, progress=lambda _: None, make_archive=True, *, store=None, force=False):
    schema = json.loads((directory / "schema.json").read_text())
    raw_sha=_sha(directory/"raw.bin")
    saved=directory/"metadata.json"
    if store and make_archive and not force and saved.is_file():
        existing=json.loads(saved.read_text())
        if (existing.get("analysis_status")=="complete" and existing.get("raw_sha256")==raw_sha
                and existing.get("schema_fingerprint")==schema["fingerprint"] and store.archive_current(directory)
                and (directory/"report.html").is_file()):
            progress("complete")
            return existing
    meta.update(analysis_status="processing", name=directory.name if make_archive else meta["name"], schema_fingerprint=schema["fingerprint"],
                bytes_received=(directory / "raw.bin").stat().st_size)
    write_metadata(directory, meta)
    try:
        progress("decoding")
        meta["offline_export"] = decode_csv(directory, schema, decoder_factory())
        progress("analysis")
        meta["raw_sha256"] = raw_sha
        report(directory, dict(meta, analysis_status="complete", analysis_error=None))
        progress("packaging")
        complete=dict(meta,analysis_status="complete",analysis_error=None)
        if make_archive:
            metadata=dumps(complete,indent=2).encode("utf-8")
            if store:
                store.commit_capture_archive(directory,metadata,meta.get("profile_sha256"))
            else:
                export_directory(directory,"captures",directory.with_name(directory.name+".zip"),
                                 meta.get("profile_sha256"),metadata=metadata)
        write_metadata(directory,complete)
        meta.update(complete)
        progress("complete")
    except Exception as exc:
        meta.update(analysis_status="failed", analysis_error=str(exc))
        write_metadata(directory, meta)
        raise
    return meta
