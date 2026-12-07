"""Controlled local PTY sessions (principles from VS Code/Theia ptyHost, see docs/upstream).

- The backend owns every process. Closing a session, or the server stopping, terminates it:
  SIGHUP to the process group, SIGKILL after a grace period.
- The working directory must be inside the project root (resolved, symlinks followed).
- Only the configured shell is started (no command string from the client); the
  environment is minimal and never contains the server's auth token.
- Persistent sessions drain into bounded scrollback; ephemeral sessions expire after detach grace.
- Session count is capped.
"""
import fcntl
import os
import pty
import secrets
import select
import signal
import struct
import termios
import threading
import time
from pathlib import Path

MAX_SESSIONS = 4
SCROLLBACK_BYTES = 512 * 1024


class TerminalSession:
    def __init__(self, root, cwd=None, shell=None, cols=100, rows=30, env_extra=None, persistent=False):
        root = Path(root).resolve()
        cwd = Path(cwd).resolve() if cwd else root
        if cwd != root and root not in cwd.parents:
            raise PermissionError(f"终端工作目录必须位于工程根目录内: {root}")
        if not cwd.is_dir():
            raise FileNotFoundError(cwd)
        cols, rows = int(cols), int(rows)
        self.id = secrets.token_hex(6)
        self.cwd = cwd
        self.shell = shell or os.environ.get("SHELL", "/bin/bash")
        env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "USER", "LOGNAME") if k in os.environ}
        env.update(TERM="xterm-256color", ROSYS_PROJECT_ROOT=str(root), **(env_extra or {}))
        self.pid, self.fd = pty.fork()
        if self.pid == 0:                      # child
            try:
                os.chdir(cwd)
                os.execve(self.shell, [self.shell, "-i"], env)
            finally:
                os._exit(127)
        self.resize(cols, rows)
        self.created = time.time()
        self.detached_since = time.time()
        self.exit_code = None
        self.lock = threading.Lock()
        self.wait_lock = threading.Lock()
        self.persistent = persistent
        self.attachments = 0
        self.output = bytearray()
        self.offset = 0
        self.output_lock = threading.Lock()
        self.reader = None
        if persistent:
            self.reader = threading.Thread(target=self._pump, daemon=True, name="terminal-output")
            self.reader.start()

    def resize(self, cols, rows):
        cols, rows = max(10, min(500, int(cols))), max(2, min(200, int(rows)))
        fd = self.fd
        if fd is not None:
            try:
                fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
            except OSError:
                if self.alive():
                    raise

    def write(self, data: bytes):
        fd = self.fd
        if fd is not None and self.alive():
            try:
                os.write(fd, data)
            except OSError:
                if self.alive():
                    raise

    def read(self, timeout=0.05):
        if self.fd is None:
            return None
        try:
            fd = self.fd
            r, _, _ = select.select([fd], [], [], timeout)
            return os.read(fd, 65536) if r else b""
        except (OSError, TypeError, ValueError):
            return None                        # EIO: child side closed

    def _pump(self):
        while (data := self.read(.1)) is not None:
            if data:
                with self.output_lock:
                    self.output.extend(data)
                    extra = max(len(self.output) - SCROLLBACK_BYTES, 0)
                    if extra:
                        del self.output[:extra]
                        self.offset += extra

    def history(self, cursor):
        with self.output_lock:
            return bytes(self.output[max(0,cursor-self.offset):]), self.offset + len(self.output)

    def attach(self):
        with self.output_lock:
            self.attachments += 1
            self.detached_since = None

    def detach(self):
        with self.output_lock:
            self.attachments -= 1
            if not self.attachments:
                self.detached_since = time.time()

    def alive(self):
        with self.wait_lock:
            if self.exit_code is not None:
                return False
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.exit_code = os.waitstatus_to_exitcode(status)
                return False
            return True

    def close(self, grace=2.0):
        with self.lock:
            if self.alive():
                for sig, wait in ((signal.SIGHUP, grace), (signal.SIGKILL, 2.0)):
                    try:
                        os.killpg(os.getpgid(self.pid), sig)
                    except ProcessLookupError:
                        break
                    end = time.time() + wait
                    while time.time() < end and self.alive():
                        time.sleep(0.02)
                    if not self.alive():
                        break
            if self.fd is not None:
                try:
                    os.close(self.fd)
                except OSError:
                    pass
                self.fd = None
        if self.reader:
            self.reader.join(.3)
        return self.exit_code

    def public(self):
        return dict(id=self.id, cwd=str(self.cwd), shell=self.shell, pid=self.pid, alive=self.alive(),
                    exit_code=self.exit_code, created=self.created, persistent=self.persistent)


class TerminalManager:
    def __init__(self, root, detach_grace_s=30.0, shell=None):
        self.root, self.grace, self.shell = Path(root).resolve(), detach_grace_s, shell
        self.sessions = {}
        self.lock = threading.Lock()
        self._stop = threading.Event()
        threading.Thread(target=self._reaper, daemon=True, name="terminal-reaper").start()

    def create(self, cwd=None, cols=100, rows=30, *, root=None, persistent=False):
        with self.lock:
            live = [s for s in self.sessions.values() if s.alive()]
            if len(live) >= MAX_SESSIONS:
                raise RuntimeError(f"终端数量已达上限 {MAX_SESSIONS}")
            s = TerminalSession(root or self.root, cwd, self.shell, cols, rows, persistent=persistent)
            self.sessions[s.id] = s
            return s

    def get(self, sid):
        s = self.sessions.get(sid)
        if s is None:
            raise KeyError(sid)
        return s

    def close(self, sid):
        s = self.sessions.pop(sid, None)
        return s.close() if s else None

    def _reaper(self):
        while not self._stop.wait(0.5):
            now = time.time()
            for sid, s in list(self.sessions.items()):
                if not s.persistent and s.detached_since is not None and now - s.detached_since > self.grace:
                    self.close(sid)
                elif not s.alive():
                    self.close(sid)

    def shutdown(self):
        self._stop.set()
        for sid in list(self.sessions):
            self.close(sid)
