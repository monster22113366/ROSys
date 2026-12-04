"""Capture data pipeline: source → raw.bin (authoritative) → decoder → subscribers.

Design (PlotJuggler-style separation, see docs/upstream):
- The recorder thread appends every received byte to raw.bin and fsyncs periodically.
  It never waits for decoding or for any UI.
- A decoder thread reads the same bytes through O01's own ``protocol.SchemaDecoder``
  (loaded from the project's telemetry tools directory; ROSys does not reimplement V1).
- Each UI subscriber has a bounded queue. When full the OLDEST item is discarded and a
  per-subscriber drop counter increments. Slow or closed UIs never block recording.
- Raw-received bytes, decoded frames and decoder error counters are reported separately:
  received data is not "all generated data".
"""
import binascii
import importlib.util
import itertools
import json
import queue
import random
import shutil
import struct
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

FORMATS = {'u8': 'B', 'i8': 'b', 'u16': 'H', 'i16': 'h', 'u32': 'I', 'i32': 'i', 'u64': 'Q', 'f32': 'f'}


def load_o01_protocol(tools_dir):
    """Import O01's protocol.py by file path under a private module name."""
    path = Path(tools_dir) / "protocol.py"
    if not path.is_file():
        raise FileNotFoundError(f"找不到 O01 解码器 {path}（profile.telemetry.tools）")
    spec = importlib.util.spec_from_file_location("rosys_o01_protocol", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FrameEncoder:
    """Mock-only V1 encoder from an archived schema. Its output is checked by O01's decoder in tests."""

    def __init__(self, schema):
        self.groups = []
        for g in schema["groups"]:
            if not g["enabled"]:
                continue
            cols, fmt = [], "<"
            for f in g["fields"]:
                if not f["enabled"]:
                    continue
                for labels in itertools.product(*(schema["axes"][a] for a in f["axes"])):
                    cols.append((".".join((f["name"], *labels)), f["type"]))
                    fmt += FORMATS[f["type"]]
            self.groups.append(dict(id=g["id"], name=g["name"], hz=g.get("hz") or 1, cols=cols, st=struct.Struct(fmt)))
        self.seq = Counter()

    def frame(self, group, t_us, values):
        payload = group["st"].pack(*[self._coerce(values.get(c, 0), t) for c, t in group["cols"]])
        seq = self.seq[group["id"]]
        self.seq[group["id"]] += 1
        head = struct.pack("<BBHIQ", 1, group["id"], len(payload), seq & 0xFFFFFFFF, t_us)
        body = head + payload
        return b"\xa5\x5a" + body + struct.pack("<H", binascii.crc_hqx(body, 0xFFFF))

    @staticmethod
    def _coerce(v, t):
        if t == "f32":
            return float(v)
        bits = int(t[1:])
        v = int(v)
        return v & ((1 << bits) - 1) if t[0] == "u" else max(-(1 << bits - 1), min((1 << bits - 1) - 1, v))


class MockSource:
    """Produces V1 bytes in real time from a schema; optional corruption to exercise error paths."""

    def __init__(self, schema, rate=1.0, seed=1, corrupt_every=0):
        self.enc = FrameEncoder(schema)
        self.rate, self.rng, self.corrupt_every = rate, random.Random(seed), corrupt_every
        self.t0 = time.monotonic()

    def chunks(self, stop):
        next_due = {g["id"]: 0.0 for g in self.enc.groups}
        n = 0
        while not stop.is_set():
            now = (time.monotonic() - self.t0) * self.rate
            out = bytearray()
            for g in self.enc.groups:
                while next_due[g["id"]] <= now:
                    t = next_due[g["id"]]
                    vals = {c: 0.1 * self.rng.uniform(-1, 1) + 0.3 * __import__("math").sin(t * 2 + i)
                            for i, (c, _) in enumerate(g["cols"])}
                    frame = bytearray(self.enc.frame(g, int(1_000_000 + t * 1e6), vals))
                    n += 1
                    if self.corrupt_every and n % self.corrupt_every == 0:
                        frame[-1] ^= 0xFF
                    out += frame
                    next_due[g["id"]] += 1.0 / g["hz"]
            if out:
                yield bytes(out)
            time.sleep(0.01)


class Subscriber:
    def __init__(self, maxsize=512):
        self.q = queue.Queue(maxsize)
        self.dropped = 0
        self.closed = False

    def put(self, item):
        if self.closed:
            return
        while True:
            try:
                self.q.put_nowait(item)
                return
            except queue.Full:
                try:
                    self.q.get_nowait()
                    self.dropped += 1
                except queue.Empty:
                    pass


class CaptureSession:
    def __init__(self, directory, schema_path, tools_dir, source, meta):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=False)
        shutil.copyfile(schema_path, self.dir / "schema.json")
        self.schema = json.loads((self.dir / "schema.json").read_text())
        self.protocol = load_o01_protocol(tools_dir)
        self.decoder = self.protocol.SchemaDecoder(self.schema)      # validates fingerprint/layout
        self.names = {g["id"]: g["name"] for g in self.schema["groups"]}
        self.source, self.meta = source, meta
        self.stop_event = threading.Event()
        self.raw = open(self.dir / "raw.bin", "wb")
        self.bytes_received = 0
        self.frames = Counter()
        self.decode_q = queue.Queue(maxsize=4096)
        self.decode_backlog_drops = 0
        self.subscribers = set()
        self.lock = threading.Lock()
        self.started = datetime.now(timezone.utc).isoformat()
        self.end_reason = None
        self.threads = [threading.Thread(target=self._record, daemon=True, name="capture-record"),
                        threading.Thread(target=self._decode, daemon=True, name="capture-decode")]
        for t in self.threads:
            t.start()

    def _record(self):
        last_sync = time.monotonic()
        try:
            for chunk in self.source.chunks(self.stop_event):
                self.raw.write(chunk)
                self.bytes_received += len(chunk)
                if time.monotonic() - last_sync > 0.5:
                    self.raw.flush()
                    last_sync = time.monotonic()
                try:
                    self.decode_q.put_nowait(chunk)
                except queue.Full:
                    # Decoding fell behind: live view loses data, raw.bin does not. Re-decode offline.
                    self.decode_backlog_drops += 1
        except Exception as exc:
            self.end_reason = f"source error: {exc}"
        finally:
            self.raw.flush()
            self.decode_q.put(None)

    def _decode(self):
        while True:
            chunk = self.decode_q.get()
            final = chunk is None
            for frame in self.decoder.feed(b"" if final else chunk, final=final):
                name = self.names.get(frame.group_id, str(frame.group_id))
                self.frames[name] += 1
                item = dict(group=name, seq=frame.sequence, t_us=frame.timestamp_us, fields=frame.fields)
                with self.lock:
                    subs = list(self.subscribers)
                for s in subs:
                    s.put(item)
            if final:
                return

    def subscribe(self, maxsize=512):
        s = Subscriber(maxsize)
        with self.lock:
            self.subscribers.add(s)
        return s

    def unsubscribe(self, s):
        s.closed = True
        with self.lock:
            self.subscribers.discard(s)

    def stop(self, reason="requested"):
        self.stop_event.set()
        for t in self.threads:
            t.join(10)
        self.raw.close()
        self.end_reason = self.end_reason or reason
        summary = self.public()
        meta = dict(self.meta, name=self.dir.name, start_utc=self.started, end_utc=datetime.now(timezone.utc).isoformat(),
                    end_reason=self.end_reason, schema_fingerprint=self.schema["fingerprint"],
                    bytes_received=self.bytes_received, decoded_frames=dict(self.frames),
                    decoder_errors=dict(self.decoder.errors), live_decode_backlog_drops=self.decode_backlog_drops,
                    note="bytes_received 是主机实际收到的字节；未收到的帧不可见，不能等同于 MCU 生成的全部数据")
        meta["offline_export"] = self.export_csv()
        (self.dir / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
        return summary

    def export_csv(self):
        """Re-decode raw.bin from scratch (O01 decoder) into data/<group>.csv; live decoding is not reused."""
        import csv
        decoder = self.protocol.SchemaDecoder(self.schema)
        (self.dir / "data").mkdir(exist_ok=True)
        writers, files, counts = {}, [], Counter()
        try:
            with open(self.dir / "raw.bin", "rb") as fh:
                while block := fh.read(1 << 16):
                    for frame in decoder.feed(block):
                        self._write(frame, writers, files, counts, csv)
                for frame in decoder.feed(b"", final=True):
                    self._write(frame, writers, files, counts, csv)
        finally:
            for f in files:
                f.close()
        return dict(frames=dict(counts), errors=dict(decoder.errors))

    def _write(self, frame, writers, files, counts, csv):
        name = self.names.get(frame.group_id, str(frame.group_id))
        if name not in writers:
            f = open(self.dir / "data" / f"{name}.csv", "w", newline="")
            files.append(f)
            writers[name] = csv.writer(f)
            writers[name].writerow(["timestamp_us", "sequence", *frame.fields])
        writers[name].writerow([frame.timestamp_us, frame.sequence, *frame.fields.values()])
        counts[name] += 1

    @property
    def running(self):
        return not self.stop_event.is_set()

    def public(self):
        return dict(dir=str(self.dir), running=self.running, bytes_received=self.bytes_received,
                    frames=dict(self.frames), decoder_errors=dict(self.decoder.errors),
                    decode_backlog_drops=self.decode_backlog_drops,
                    subscriber_drops=[s.dropped for s in list(self.subscribers)], source=self.meta.get("source"))


class Pipeline:
    def __init__(self):
        self.session = None

    @property
    def running(self):
        return self.session is not None and self.session.running

    def start_mock(self, profile, rate=1.0, corrupt_every=0):
        if self.running:
            raise RuntimeError("采集已在运行")
        schema, tools = profile.resolve("telemetry", "schema"), profile.resolve("telemetry", "tools")
        if not schema or not tools:
            raise ValueError("profile.telemetry.schema 与 telemetry.tools 必须配置")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        directory = profile.output("captures") / f"{stamp}_mock"
        source = MockSource(json.loads(Path(schema).read_text()), rate=rate, corrupt_every=corrupt_every)
        self.session = CaptureSession(directory, schema, tools, source,
                                      dict(source="mock", synthetic=True, profile_sha256=profile.sha256))
        return self.session

    def stop(self):
        if not self.session:
            return None
        s, self.session = self.session, None
        return s.stop() if s.running else s.public()

    def public(self):
        return self.session.public() if self.session else None
