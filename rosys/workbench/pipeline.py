"""Capture data pipeline: source → raw.bin (authoritative) → decoder → subscribers.

Design (PlotJuggler-style separation, see docs/upstream):
- The recorder thread appends every received byte to raw.bin and flushes periodically.
  It never waits for decoding or for any UI.
- A decoder thread reads the same bytes through O01's own ``protocol.SchemaDecoder``
  (loaded from the project's telemetry tools directory; ROSys does not reimplement V1).
- Each UI subscriber has a bounded queue. When full the OLDEST item is discarded and a
  per-subscriber drop counter increments. Slow or closed UIs never block recording.
- Raw-received bytes, decoded frames and decoder error counters are reported separately:
  received data is not "all generated data".
"""
import binascii
import builtins
import math
import importlib.util
import itertools
import json
import queue
import random
import struct
import threading
import time
from collections import Counter
from contextlib import closing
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


def load_o01_session(tools_dir):
    """Load the project's O01 Session without a global sys.path/sys.modules alias."""
    protocol = load_o01_protocol(tools_dir)
    path = Path(tools_dir) / "session.py"
    if not path.is_file():
        raise FileNotFoundError(f"找不到 O01 Session {path}；不能对真实数据跳过身份校验")

    def importing(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "protocol" and level == 0:
            return protocol
        return builtins.__import__(name, globals, locals, fromlist, level)

    ns = dict(__name__="rosys_o01_session", __file__=str(path),
              __builtins__=dict(vars(builtins), __import__=importing))
    exec(compile(path.read_bytes(), str(path), "exec"), ns)
    return ns["Session"]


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


class ReplaySource:
    """Replay intact V1 frame boundaries and recorded gaps at device timestamp pace."""

    def __init__(self, path, rate=1):
        self.path = Path(path)
        self.rate = rate
        self.finished = False

    def chunks(self, stop):
        origin, started = None, time.monotonic()
        with self.path.open("rb") as raw:
            while (header := raw.read(18)) and not stop.is_set():
                if len(header) < 18 or header[:2] != b"\xa5\x5a":
                    yield header + raw.read()
                    break
                size, _, stamp = struct.unpack_from("<HIQ", header, 4)
                rest = raw.read(size + 2)
                if stamp != 2**64 - 1:
                    if origin is None:
                        origin = stamp
                    if stop.wait(max(0, (stamp-origin)/1e6/self.rate - (time.monotonic()-started))):
                        break
                yield header + rest
        self.finished = not stop.is_set()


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
    def __init__(self, directory, schema_path, tools_dir, source, meta, session_class=None, *, store=None):
        self.dir = Path(directory)
        schema_bytes = Path(schema_path).read_bytes()
        self.schema = json.loads(schema_bytes)
        self.protocol = load_o01_protocol(tools_dir) if session_class is None else None
        self.session_class = session_class
        self.source, self.meta = source, meta
        self.decoder = self._new_decoder()             # validate before starting any source
        self.names = {g["id"]: g["name"] for g in self.schema["groups"]}
        self.dir.mkdir(parents=True, exist_ok=False)
        (self.dir / "schema.json").write_bytes(schema_bytes)
        self.store=store
        if store:
            store.mark_managed("captures",self.dir.name)
        if self.session_class:
            source.directory = self.dir
        self.stop_event = threading.Event()
        self.ready = threading.Event()
        self.record_done = threading.Event()
        self.done = threading.Event()
        self.raw = (self.dir / "raw.bin").open("xb")
        self.bytes_received = 0
        self.time_origin_us = None
        self.frames = Counter()
        self.sequence_gaps = Counter()
        self.decode_q = queue.Queue(maxsize=4096)
        self.decode_backlog_drops = 0
        self.subscribers = set()
        self.lock = threading.Lock()
        self.started = datetime.now(timezone.utc).isoformat()
        self.end_reason = None
        self.archive_error = None
        self.tools_dir = tools_dir
        self.stage = "recording"
        self.threads = [threading.Thread(target=self._record, daemon=True, name="capture-record"),
                        threading.Thread(target=self._decode, daemon=True, name="capture-decode")]
        for t in self.threads:
            t.start()
        self.archiver = threading.Thread(target=self._archive, daemon=True, name="capture-archive")
        self.archiver.start()

    def _new_decoder(self):
        if self.session_class:
            return self.session_class(self.schema, self.meta)
        return self.protocol.SchemaDecoder(self.schema)

    def _abort(self, reason):
        with self.lock:
            if self.end_reason in (None, "requested"):
                self.end_reason = reason
        self.stop_event.set()

    def _record(self):
        last_sync = time.monotonic()
        try:
            with closing(self.source.chunks(self.stop_event)) as chunks:
                for chunk in chunks:
                    if self.session_class:
                        self.meta["next_system_sequence"] = self.source.watermark
                    self.raw.write(chunk)
                    self.bytes_received += len(chunk)
                    if time.monotonic() - last_sync > 0.5:
                        self.raw.flush()
                        last_sync = time.monotonic()
                    try:
                        self.decode_q.put_nowait(chunk)
                    except queue.Full:
                        self.decode_backlog_drops += 1
                        if self.session_class:
                            raise RuntimeError("真实采集的解码队列溢出，不能继续验证实时流；保留原始字节")
        except Exception as exc:
            self._abort(f"source error: {exc}")
        finally:
            try:
                self.raw.close()
            except OSError as exc:
                self._abort(f"raw archive write failed: {exc}")
            finally:
                self.record_done.set()

    def _decode(self):
        first = True
        try:
            while True:
                try:
                    chunk = self.decode_q.get(timeout=0.05)
                except queue.Empty:
                    if not self.record_done.is_set():
                        continue
                    # Producer can finish immediately after our timed wait.
                    try:
                        chunk = self.decode_q.get_nowait()
                    except queue.Empty:
                        chunk = None
                final = chunk is None
                if first and self.session_class:
                    self.decoder = self._new_decoder()             # includes read-only watermark from the source
                first = False
                start_seen = False
                for frame in self.decoder.feed(b"" if final else chunk, final=final):
                    name = self.names.get(frame.group_id, str(frame.group_id))
                    self.frames[name] += 1
                    if self.session_class:
                        if frame.sequence_delta and frame.sequence_delta > 1:
                            self.sequence_gaps[name] += frame.sequence_delta - 1
                        if frame.group_id == 0:
                            self.source.last_heartbeat = time.monotonic()
                            start_seen = True
                    values = {k: None if isinstance(v, float) and not math.isfinite(v) else v
                              for k, v in frame.fields.items()}
                    stamp=frame.timestamp_us if frame.timestamp_us<2**53 else None
                    if stamp is not None and self.time_origin_us is None:
                        self.time_origin_us=stamp
                    item = dict(group=name, seq=frame.sequence, t_us=stamp, fields=values)
                    with self.lock:
                        subs = list(self.subscribers)
                    for sub in subs:
                        sub.put(item)
                if self.session_class and self.decoder.problem:
                    raise ValueError(self.decoder.problem)
                if start_seen and not self.ready.is_set() and not self.stop_event.is_set():
                    self.meta["valid_start_received_utc"] = datetime.now(timezone.utc).isoformat()
                    self.ready.set()
                if final:
                    return
        except Exception as exc:
            self._abort(f"decoder error: {exc}")

    def _archive(self):
        for worker in self.threads:
            worker.join()
        try:
            self.end_reason = self.end_reason or ("requested" if self.stop_event.is_set() else "source ended")
            meta = dict(self.meta, name=self.dir.name, start_utc=self.started, end_utc=datetime.now(timezone.utc).isoformat(),
                        end_reason=self.end_reason, schema_fingerprint=self.schema["fingerprint"],time_origin_us=self.time_origin_us,
                        bytes_received=self.bytes_received, decoded_frames=dict(self.frames),
                        decoder_errors=dict(self.decoder.errors), live_decode_backlog_drops=self.decode_backlog_drops,
                        note="bytes_received 是主机实际收到的字节；不是 MCU 生成的全部数据")
            if self.session_class:
                meta.update(identity=self.decoder.identity, reported=self.decoder.reported, valid_start_offset=self.decoder.start,
                            continuity=dict(self.decoder.counts), sequence_gaps=dict(self.sequence_gaps),
                            identity_problem=self.decoder.problem)
            from .telemetry import finalize
            self.stage = "decoding"
            finalize(self.dir, meta, self._new_decoder, lambda stage: setattr(self, "stage", stage),store=self.store)
        except Exception as exc:
            self.archive_error = str(exc)
            self.stage = "failed"
        finally:
            self.done.set()

    def subscribe(self, maxsize=512):
        s = Subscriber(max(1, min(maxsize, 4096)))
        with self.lock:
            self.subscribers.add(s)
        return s

    def unsubscribe(self, s):
        s.closed = True
        with self.lock:
            self.subscribers.discard(s)

    def stop(self):
        self.stop_event.set()
        # The owning controller must not release the resource until workers exit.
        self.archiver.join()
        if self.archive_error:
            raise RuntimeError(f"采集已停止，归档失败：{self.archive_error}")
        return self.public()

    def export_csv(self):
        """Re-decode the authoritative bytes; shared with history reanalysis."""
        from .telemetry import decode_csv
        return decode_csv(self.dir, self.schema, self._new_decoder())

    @property
    def running(self):
        return not self.done.is_set()

    def public(self):
        with self.lock:
            drops = [sub.dropped for sub in self.subscribers]
        return dict(dir=str(self.dir), running=self.running, bytes_received=self.bytes_received,
                    frames=dict(self.frames), decoder_errors=dict(self.decoder.errors),
                    decode_backlog_drops=self.decode_backlog_drops, subscriber_drops=drops,
                    source=self.meta.get("source"), stage=self.stage, name=self.dir.name, end_reason=self.end_reason, archive_error=self.archive_error,
                    identity=getattr(self.decoder, "identity", None))


class Pipeline:
    def __init__(self):
        self.session = None
        self.last = None
        self.selection = None

    @property
    def running(self):
        return self.session is not None and self.session.running

    def start_mock(self, profile, rate=1.0, corrupt_every=0):
        from .store import Store
        if self.running:
            raise RuntimeError("采集已在运行")
        schema, tools = profile.resolve("telemetry", "schema"), profile.resolve("telemetry", "tools")
        if not schema or not tools:
            raise ValueError("profile.telemetry.schema 与 telemetry.tools 必须配置")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        directory = profile.output("captures") / f"{stamp}_mock"
        meta = dict(source="Synthetic", synthetic=True, profile_sha256=profile.sha256)
        if self.selection:
            original = Store(profile).path("captures", self.selection)
            schema = original / "schema.json"
            meta.update(json.loads((original / "metadata.json").read_text()))
            meta.update(mode="Replay", replay_of=self.selection)
            source = ReplaySource(original / "raw.bin", rate)
        else:
            source = MockSource(json.loads(Path(schema).read_text()), rate=rate, corrupt_every=corrupt_every)
        self.session = CaptureSession(directory, schema, tools, source, meta,store=Store(profile))
        return self.session

    def start_rtt(self, profile, schema, tools, source, session_class, meta):
        from .store import Store
        if self.running:
            raise RuntimeError("采集已在运行")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        directory = profile.output("captures") / f"{stamp}_rtt"
        self.session = CaptureSession(directory, schema, tools, source,
                                      meta | dict(source="Measured", transport="rtt-tcp", synthetic=False,
                                                  profile_sha256=profile.sha256, next_system_sequence=None),
                                      session_class=session_class,store=Store(profile))
        return self.session

    def stop(self):
        if not self.session:
            return None
        # Keep the reference (and block conflicting actions) through cleanup.
        session = self.session
        try:
            return session.stop()
        finally:
            if not session.running and self.session is session:
                self.last = session.public()
                self.session = None

    def public(self):
        return self.session.public() if self.session else self.last
