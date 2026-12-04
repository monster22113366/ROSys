"""Read an O01 experiment directory (schema.json, metadata.json, data/<group>.csv).

The archived schema is the authority for group names, axes and units; column names
are derived from it (same expansion rule as O01's protocol.layouts), never assumed.
UINT64_MAX timestamps mean "MCU time unavailable" and become NaN, never zero.
"""
import csv
import hashlib
import itertools
import json
from pathlib import Path

import numpy as np

INVALID_TIME = (1 << 64) - 1


def schema_fingerprint(schema):
    data = {k: v for k, v in schema.items() if k != "fingerprint"}
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def columns(schema, group):
    out = []
    for f in group["fields"]:
        if not f.get("enabled", True):
            continue
        for labels in itertools.product(*(schema["axes"][axis] for axis in f["axes"])):
            out.append(dict(column=".".join((f["name"], *labels)), field=f["name"], axes=list(labels),
                            unit=f.get("unit"), type=f["type"], meaning=f.get("meaning")))
    return out


class Series:
    """One telemetry group: its own time axis (µs, float64 with NaN for unavailable) and columns."""

    def __init__(self, name, hz, t, seq, values, meta):
        self.name, self.hz, self.t, self.seq, self.values, self.meta = name, hz, t, seq, values, meta

    def __len__(self):
        return len(self.t)

    @property
    def valid_t(self):
        return self.t[~np.isnan(self.t)]


def read_capture(path):
    path = Path(path)
    if not (path / "schema.json").is_file():
        raise FileNotFoundError(f"{path} 不是 O01 实验目录（缺少 schema.json）")
    schema = json.loads((path / "schema.json").read_text(encoding="utf-8"))
    if schema.get("version") != 1:
        raise ValueError(f"不支持的 schema 版本 {schema.get('version')!r}")
    if schema_fingerprint(schema) != schema.get("fingerprint"):
        raise ValueError("schema.json 指纹不匹配（文件被修改或不完整）")
    meta_path = path / "metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    if meta.get("schema_fingerprint", schema["fingerprint"]) != schema["fingerprint"]:
        raise ValueError("metadata 与 schema 指纹不一致")
    groups = {}
    for group in schema["groups"]:
        file = path / "data" / f"{group['name']}.csv"
        if not group.get("enabled") or not file.is_file():
            continue
        cols = columns(schema, group)
        with open(file, newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            header = next(reader, None)
            if header is None:
                continue
            index = {name: i for i, name in enumerate(header)}
            missing = [c["column"] for c in cols if c["column"] not in index]
            if "timestamp_us" not in index or missing:
                raise ValueError(f"{file.name} 列与 schema 不一致: 缺少 {(['timestamp_us'] if 'timestamp_us' not in index else []) + missing[:5]}")
            rows = list(reader)
        t = np.array([float("nan") if int(r[index["timestamp_us"]]) == INVALID_TIME else float(r[index["timestamp_us"]])
                      for r in rows], dtype=np.float64)
        seq = np.array([int(r[index["sequence"]]) for r in rows], dtype=np.int64) if "sequence" in index else None
        values = {}
        for c in cols:
            i = index[c["column"]]
            values[c["column"]] = np.array([float(r[i]) if r[i] != "" else np.nan for r in rows], dtype=np.float64)
        groups[group["name"]] = Series(group["name"], group.get("hz"), t, seq, values, {c["column"]: c for c in cols})
    return dict(path=str(path), name=meta.get("name", path.name), schema=schema, metadata=meta, groups=groups,
                synthetic=bool(meta.get("synthetic")), enums=schema.get("enums", {}))
