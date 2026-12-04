"""Linux-only, opt-in OpenOCD adapter. No shell and no hardware activity at import."""
import fcntl
import hashlib
import io
import os
import re
import select
import shutil
import signal
import socket
import stat
import subprocess
import tempfile
import time
import zlib
from contextlib import contextmanager
from pathlib import Path

from elftools.elf.elffile import ELFFile

from .pipeline import Pipeline, load_o01_session

RTT_HOST = "127.0.0.1"
DONT_EXPOSE_DEBUG = ("-c", "gdb_port disabled", "-c", "tcl_port disabled",
                     "-c", "telnet_port disabled", "-c", f"bindto {RTT_HOST}")
WATERMARK = re.compile(rb"^ROSYS_WATERMARK (0x[0-9a-fA-F]+|[0-9]+)[ \t]*\r?\n", re.M)
# No shell/Tcl interpolation from profile strings; opaque values travel in environment variables.
CLEAN_ENV = ("ROSYS_ELF", "ROSYS_DAP_SERIAL", "ROSYS_EXPECT_DAP_SERIAL",
             "ROSYS_WINDOW", "ROSYS_RTT_CHUNK", "ROSYS_DUMP_BLOCK")
PATCH_MARKER = b"DAP_Info serial does not match ROSYS_EXPECT_DAP_SERIAL"


def _env(**values):
    return {k: v for k, v in os.environ.items() if k not in CLEAN_ENV} | values


def _is_executable(value):
    command = shutil.which(value)
    if not command:
        raise FileNotFoundError(f"找不到可执行文件 {value!r}")
    return command


def _live_group_members(pgid):
    for entry in Path("/proc").glob("[0-9]*/stat"):
        try:
            # comm can contain spaces and parentheses; state/ppid/pgrp follow its closing paren.
            state, _, group, *_ = entry.read_text(errors="replace").rsplit(")", 1)[1].split()
        except (FileNotFoundError, PermissionError, ProcessLookupError, ValueError, IndexError):
            continue
        if group == str(pgid) and state not in ("Z", "X"):
            return True
    return False


@contextmanager
def owned_process(command, **kwargs):
    """All processes they launch must remain in the owned process group."""
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, start_new_session=True, **kwargs)
    try:
        yield process
    finally:
        process.poll()
        if _live_group_members(process.pid):
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            deadline = time.monotonic() + 0.75
            while _live_group_members(process.pid) and time.monotonic() < deadline:
                process.poll()
                time.sleep(0.025)
            if _live_group_members(process.pid):
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        # A kernel-blocked process must not release the reservation before it actually exits.
        process.wait()
        while _live_group_members(process.pid):
            time.sleep(0.05)
        if process.stdout is not None:
            process.stdout.close()


def run_command(command, cwd, op, env=None):
    op.checkpoint()
    with owned_process(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as p:
        fd = p.stdout.fileno()
        os.set_blocking(fd, False)
        pending = b""

        def emit(block, final=False):
            nonlocal pending
            pending += block
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                op.emit(line[:4096].decode(errors="replace").rstrip("\r"))
            if len(pending) >= 4096 or (final and pending):
                op.emit(pending[:4096].decode(errors="replace"))
                pending = b""

        while True:
            op.checkpoint()
            ready, _, _ = select.select([fd], [], [], 0.1)
            if ready:
                block = os.read(fd, 16384)
                if block:
                    emit(block)
                elif p.poll() is None:
                    time.sleep(0.025)
            if p.poll() is not None:
                # Drain already-buffered output, not waiting for EOF from a child.
                while True:
                    try:
                        block = os.read(fd, 16384)
                    except BlockingIOError:
                        break
                    if not block:
                        break
                    emit(block)
                    op.checkpoint()
                emit(b"", final=True)
                if p.returncode != 0:
                    raise RuntimeError(f"命令退出状态 {p.returncode}；请检查操作日志")
                return dict(returncode=p.returncode)


@contextmanager
def claim_target(port=None):
    """App-to-app reservation plus best-effort discovery of standalone OpenOCD.

    Never take the absence of a process as operator release of a target. A real
    session always requires the user to have secured and released the bench.
    """
    base = Path("/run/user") / str(os.getuid())
    lockpath = (base if base.is_dir() else Path(tempfile.gettempdir())) / f"rosys-target-{os.getuid()}.lock"
    fd = os.open(lockpath, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
    try:
        st = os.fstat(fd)
        if st.st_uid != os.getuid() or not stat.S_ISREG(st.st_mode):
            raise PermissionError("ROSys 调试器锁不是当前用户的普通文件")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("另一 ROSys 进程已占用目标") from exc
        for comm in Path("/proc").glob("[0-9]*/comm"):
            try:
                name = comm.read_text(errors="replace").strip()
            except (FileNotFoundError, PermissionError, ProcessLookupError):
                continue
            if name.startswith("openocd"):
                raise RuntimeError("已有 OpenOCD 进程：不会接管或再连接调试器")
        if port is not None:
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    probe.bind((RTT_HOST, port))
                except OSError as exc:
                    raise RuntimeError(f"本机 RTT 端口 {port} 已占用：不会接入已有会话") from exc
        yield
    finally:
        os.close(fd)


def read_arm_elf(path):
    if not path or not path.is_file():
        raise FileNotFoundError("未找到固件 ELF；构建后核对 firmware.elf")
    data = path.read_bytes()
    elf = ELFFile(io.BytesIO(data))
    if elf.elfclass != 32 or not elf.little_endian or elf["e_machine"] != "EM_ARM":
        raise ValueError("固件必须是 ARM 32 位小端 ELF")
    return data, elf


def elf_identity(data, elf):
    """Same flash span/CRC and next-System symbol as O01 capture.py."""
    symbols = elf.get_section_by_name(".symtab")
    required = ("g_pfnVectors", "_sidata", "_edata", "_sdata", "telemetry_system")
    addresses = {}
    for name in required:
        values = {sym["st_value"] for sym in (symbols.get_symbol_by_name(name) or []) if sym["st_shndx"] != "SHN_UNDEF"} if symbols else set()
        if len(values) != 1:
            raise ValueError(f"ELF 中缺少唯一的 O01 符号 {name}")
        addresses[name] = values.pop()
    start = addresses["g_pfnVectors"]
    end = addresses["_sidata"] + addresses["_edata"] - addresses["_sdata"]
    pos, crc = start, 0
    for seg in elf.iter_segments():
        phys, count = seg["p_paddr"], seg["p_filesz"]
        if seg["p_type"] == "PT_LOAD" and count and start <= phys < end:
            if phys != pos or phys + count > end or seg["p_offset"] + count > len(data):
                raise ValueError("ELF Flash 镜像不连续或被截断")
            crc, pos = zlib.crc32(seg.data(), crc), phys + count
    if end <= start or pos != end:
        raise ValueError("ELF Flash 镜像不完整")
    return dict(elf_sha256=hashlib.sha256(data).hexdigest(), elf_flash_crc32=crc), addresses["telemetry_system"]


def _profile_probe(profile):
    hw = profile.data["hardware"]
    usb, dap_info = hw["probe_serial"], hw["dap_info_serial"]
    if not usb or not dap_info:
        raise PermissionError("真实动作需要 hardware.probe_serial (USB) 和 hardware.dap_info_serial (DAP_Info)；先确认探针已释放")
    return usb, dap_info


def _openocd_command(profile):
    cfg = profile.data["telemetry"]["openocd"]
    value = cfg["binary"]
    if "/" in value:
        value = str((profile.root / value).resolve())
    binary = Path(_is_executable(value)).resolve()
    expected = cfg["binary_sha256"]
    if not expected:
        raise PermissionError("真实 OpenOCD 需要已核验的原生补丁版及 telemetry.openocd.binary_sha256")
    data = binary.read_bytes()
    if data[:4] != b"\x7fELF" or PATCH_MARKER not in data or hashlib.sha256(data).hexdigest() != expected.lower():
        raise PermissionError("OpenOCD 二进制或 DAP_Info 补丁标记不匹配；拒绝通用版本和可能改写环境的包装脚本")
    scripts = profile.resolve("telemetry", "openocd", "scripts")
    if not scripts or not (scripts / "interface/cmsis-dap.cfg").is_file() or not (scripts / "target/stm32h7x.cfg").is_file():
        raise FileNotFoundError("需要可信的 OpenOCD scripts 目录（telemetry.openocd.scripts）")
    return [str(binary), "-s", str(scripts), *DONT_EXPOSE_DEBUG]


class RttSource:
    def __init__(self, profile, blob, watermark_addr, usb_serial, dap_info_serial, command):
        ocd = profile.data["telemetry"]["openocd"]
        self.root = profile.root
        self.blob = blob
        self.watermark_addr = watermark_addr
        self.usb_serial, self.dap_info_serial, self.command = usb_serial, dap_info_serial, command
        self.port = profile.data["telemetry"]["port"]
        self.config = profile.resolve("telemetry", "openocd", "config")
        self.swd_khz, self.poll_ms = ocd["swd_khz"], ocd["poll_ms"]
        self.timeout = ocd["heartbeat_timeout_s"]
        self.last_heartbeat = None
        self.watermark = None
        self.directory = None

    def chunks(self, stop):
        if stop.is_set():
            return
        with claim_target(self.port), tempfile.TemporaryDirectory(prefix="rosys-rtt-") as tmp:
            elf = Path(tmp) / "capture.elf"
            elf.write_bytes(self.blob)
            logpath = self.directory / "openocd.log"
            cmd = [*self.command, "-c", "set FIRMWARE_PATH [env ROSYS_ELF]",
                   "-c", "set DAP_SERIAL [env ROSYS_DAP_SERIAL]",
                   "-c", f"set RTT_PORT {self.port}", "-c", f"set SWD_KHZ {self.swd_khz}",
                   "-c", f"set RTT_POLL_MS {self.poll_ms}", "-f", str(self.config), "-c",
                   f'echo "ROSYS_WATERMARK [lindex [[target current] read_memory 0x{self.watermark_addr:x} 32 1] 0]"']
            with logpath.open("wb") as log, logpath.open("rb") as reader:
                env = _env(ROSYS_ELF=str(elf), ROSYS_DAP_SERIAL=self.usb_serial,
                           ROSYS_EXPECT_DAP_SERIAL=self.dap_info_serial, ROSYS_WINDOW="8",
                           ROSYS_RTT_CHUNK="32768", ROSYS_DUMP_BLOCK="65536")
                with owned_process(cmd, cwd=self.root, env=env, stdout=log, stderr=subprocess.STDOUT) as process:
                    self._watermark(stop, process, reader)
                    if stop.is_set():
                        return
                    with socket.create_connection((RTT_HOST, self.port), timeout=0.75) as sock:
                        sock.settimeout(0.15)
                        connected = time.monotonic()
                        while not stop.is_set():
                            if process.poll() is not None:
                                raise RuntimeError(f"OpenOCD 退出（{process.returncode}）；见 openocd.log")
                            if time.monotonic() - (self.last_heartbeat or connected) > self.timeout:
                                raise TimeoutError("未收到新鲜匹配的 System 心跳，或心跳已中断")
                            try:
                                data = sock.recv(65536)
                            except socket.timeout:
                                continue
                            if not data:
                                raise ConnectionError("RTT 连接断开；不会自动重连")
                            yield data

    def _watermark(self, stop, process, reader):
        deadline = time.monotonic() + self.timeout
        pending = b""
        serial_verified = False
        serial = re.compile(rb"CMSIS-DAP: Serial# = " + re.escape(self.dap_info_serial.encode()) + rb"[ \t]*\r?\n")
        while not stop.is_set():
            if process.poll() is not None:
                raise RuntimeError(f"OpenOCD 未能启动 RTT（{process.returncode}）；见 openocd.log")
            pending = (pending + reader.read(16384))[-32768:]
            serial_verified = serial_verified or bool(serial.search(pending))
            if serial_verified and (match := WATERMARK.search(pending)):
                value = match[1]
                self.watermark = int(value, 16 if value.startswith(b"0x") else 10)
                if not 0 <= self.watermark <= 0xffffffff:
                    raise ValueError("System 采集起点超出 32 位范围")
                return
            if time.monotonic() >= deadline:
                raise TimeoutError("OpenOCD 没有确认探针身份或返回 O01 只读采集起点；见 openocd.log")
            stop.wait(0.04)


class RealBackend:
    name = "openocd"

    def run(self, op, profile, pipeline: Pipeline):
        op.checkpoint()
        if op.action == "capture_stop":
            # Hold controller ownership until RTT child, socket and archive workers are done.
            return dict(capture=pipeline.stop())
        if op.action == "build":
            return self._build(op, profile)
        if op.action == "capture_start":
            return self._capture(op, profile, pipeline)
        if op.action in ("flash", "reset"):
            return self._target(op, profile)
        raise ValueError(f"未知动作 {op.action!r}")

    @staticmethod
    def _build(op, profile):
        command = profile.data["build"]["command"]
        cwd = profile.resolve("build", "cwd")
        if not cwd or not cwd.is_dir() or not cwd.is_relative_to(profile.root):
            raise ValueError("build.cwd 必须是工程根目录内的现有目录")
        op.emit(f"运行已配置的本机构建（目录 {cwd}）")
        result = run_command(command, cwd, op)
        elf = profile.resolve("firmware", "elf")
        blob, _ = read_arm_elf(elf)
        return result | dict(elf=str(elf), elf_sha256=hashlib.sha256(blob).hexdigest())

    @staticmethod
    def _target(op, profile):
        usb, dap_info = _profile_probe(profile)
        cmd = [*_openocd_command(profile), "-f", "interface/cmsis-dap.cfg", "-c", "cmsis_dap_backend usb_bulk",
               "-c", "adapter serial [env ROSYS_DAP_SERIAL]", "-c", "transport select swd",
               "-f", "target/stm32h7x.cfg", "-c", f"adapter speed {profile.data['hardware']['control_swd_khz']}"]
        base_env = _env(ROSYS_DAP_SERIAL=usb, ROSYS_EXPECT_DAP_SERIAL=dap_info)
        port = profile.data["telemetry"]["port"]
        with claim_target(port):
            if op.action == "reset":
                op.emit("真实复位：运行目标当前已有固件，本动作不核对当前 Flash 对应哪个 ELF")
                result = run_command(cmd + ["-c", "init; reset run; shutdown"], profile.root, op, base_env)
                return result | dict(note="MCU 已复位并运行当前已有固件；未验证固件身份；这不是安全停机")
            blob, _ = read_arm_elf(profile.resolve("firmware", "elf"))
            with tempfile.TemporaryDirectory(prefix="rosys-flash-") as tmp:
                image = Path(tmp) / "flash.elf"
                image.write_bytes(blob)
                op.emit("真实烧录并校验；本动作不发出复位运行命令")
                result = run_command(cmd + ["-c", "program [env ROSYS_ELF] verify exit"], profile.root, op,
                                     base_env | dict(ROSYS_ELF=str(image)))
                return result | dict(elf_sha256=hashlib.sha256(blob).hexdigest(),
                                     note="已烧录并校验；未执行复位运行，请按需要单独确认复位")

    @staticmethod
    def _capture(op, profile, pipeline):
        telemetry = profile.data["telemetry"]
        if telemetry["transport"] != "rtt-tcp" or telemetry["host"] != RTT_HOST:
            raise ValueError(f"真机采集仅接受本机 RTT：telemetry.transport=rtt-tcp、host={RTT_HOST}")
        usb, dap_info = _profile_probe(profile)
        command = _openocd_command(profile)
        cfg = profile.resolve("telemetry", "openocd", "config")
        elf_path = profile.resolve("firmware", "elf")
        schema = profile.resolve("telemetry", "schema")
        tools = profile.resolve("telemetry", "tools")
        if not cfg or not cfg.is_file():
            raise FileNotFoundError("需要 telemetry.openocd.config：O01 的仅采集 RTT 配置，不是烧录配置")
        if not schema or not schema.is_file() or not tools or not tools.is_dir():
            raise FileNotFoundError("需要 telemetry.schema 和包含 O01 protocol.py/session.py 的 telemetry.tools")
        if cfg.name != "openocd_rtt.cfg":
            raise ValueError("采集配置必须指向已审阅的 O01 openocd_rtt.cfg，不能使用烧录配置")
        blob, elf = read_arm_elf(elf_path)
        identity, addr = elf_identity(blob, elf)
        source = RttSource(profile, blob, addr, usb, dap_info, command)
        session_class = load_o01_session(tools)
        op.checkpoint()
        session = pipeline.start_rtt(profile, schema, tools, source, session_class,
                                     dict(identity, elf=str(elf_path), probe_serial=usb, dap_info_serial=dap_info,
                                          swd_khz=source.swd_khz, poll_ms=source.poll_ms, rtt_port=source.port))
        op.emit("正在等待新鲜且与预期 ELF / schema 匹配的 System 心跳")
        while True:
            op.checkpoint()
            if session.stop_event.is_set() or not session.running:
                raise RuntimeError(session.end_reason or "采集在身份确认前结束")
            if (session.ready.wait(0.05) and not session.stop_event.is_set() and
                    session.decoder.identity == "matched" and not session.decoder.problem):
                op.checkpoint()
                return dict(capture=session.public(), note="真实 RTT：System 身份与 O01 采集起点已校验")
