"""Compile the firmware's own leg_kin.c and gait.c (from a frozen snapshot) for host use.

Used as ground truth in tests and to generate synthetic trajectories with exactly
the firmware's float arithmetic. Requires a host C compiler; nothing runs on the MCU.
"""
import ctypes
import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path

SNAPSHOT = Path(__file__).resolve().parents[2] / "snapshots" / "dog_test_20261203T071335Z"


class Geom(ctypes.Structure):
    _fields_ = [("l1", ctypes.c_float), ("l2", ctypes.c_float), ("l_min", ctypes.c_float), ("l_max", ctypes.c_float)]


class Gait(ctypes.Structure):
    _fields_ = [("stride", ctypes.c_float), ("height", ctypes.c_float), ("z0", ctypes.c_float), ("apex", ctypes.c_float)]


class FirmwareKinematics:
    def __init__(self, snapshot=SNAPSHOT, cache=None):
        comp = Path(snapshot) / "USER_FILE" / "Componnet"
        sources = [comp / "leg" / "leg_kin.c", comp / "gait" / "gait.c"]
        for s in sources:
            if not s.is_file():
                raise FileNotFoundError(f"固件源文件缺失: {s}")
        cc = shutil.which("cc") or shutil.which("gcc")
        if not cc:
            raise RuntimeError("需要宿主 C 编译器（cc/gcc）")
        digest = hashlib.sha256(b"".join(s.read_bytes() for s in sources)).hexdigest()[:16]
        cache = Path(cache or tempfile.gettempdir()) / f"rosys-fwref-{digest}"
        cache.mkdir(parents=True, exist_ok=True)
        lib = cache / "libfwkin.so"
        if not lib.exists():
            subprocess.run([cc, "-shared", "-fPIC", "-O2", "-std=c11", f"-I{comp / 'leg'}", f"-I{comp / 'gait'}",
                            *map(str, sources), "-lm", "-o", str(lib)], check=True, capture_output=True)
        self.sources = {str(s): hashlib.sha256(s.read_bytes()).hexdigest() for s in sources}
        self.lib = ctypes.CDLL(str(lib))
        f, P = ctypes.c_float, ctypes.POINTER
        self.lib.leg_fk.argtypes = [P(Geom), f, f, P(f * 2)]
        self.lib.leg_ik.argtypes = [P(Geom), P(f * 2), P(f), P(f)]
        self.lib.leg_jacobian.argtypes = [P(Geom), f, f, P((f * 2) * 2)]
        self.lib.gait_trot_foot.argtypes = [P(Gait), f, P(f * 2)]
        self.lib.gait_s5.argtypes = [f]
        self.lib.gait_s5.restype = f

    def geom(self, g):
        return Geom(g["l1"], g["l2"], g["l_min"], g["l_max"])

    def fk(self, g, qh, qk):
        out = (ctypes.c_float * 2)()
        rc = self.lib.leg_fk(ctypes.byref(self.geom(g)), qh, qk, ctypes.byref(out))
        return None if rc else (out[0], out[1])

    def ik(self, g, x, z):
        p = (ctypes.c_float * 2)(x, z)
        qh, qk = ctypes.c_float(), ctypes.c_float()
        rc = self.lib.leg_ik(ctypes.byref(self.geom(g)), ctypes.byref(p), ctypes.byref(qh), ctypes.byref(qk))
        return None if rc else (qh.value, qk.value)

    def jacobian(self, g, qh, qk):
        J = ((ctypes.c_float * 2) * 2)()
        self.lib.leg_jacobian(ctypes.byref(self.geom(g)), qh, qk, ctypes.byref(J))
        return ((J[0][0], J[0][1]), (J[1][0], J[1][1]))

    def trot_foot(self, stride, height, z0, apex, phase):
        out = (ctypes.c_float * 2)()
        self.lib.gait_trot_foot(ctypes.byref(Gait(stride, height, z0, apex)), phase, ctypes.byref(out))
        return out[0], out[1]
