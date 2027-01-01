"""core/c5r_wave_host.c for Python: compiled with gcc on first use. SPDX-License-Identifier: Apache-2.0 """
import ctypes as C
import pathlib
import subprocess

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA, HEAD, SYMBOLS = 239, 352, {2: 2056, 4: 1036}
CYCLES = 1243                       # of the app DATA RX
GOT = C.CFUNCTYPE(None, C.c_void_p, C.POINTER(C.c_uint8), C.c_int8, C.c_uint8, C.c_uint16)


def library(flags=("-O2",), src=ROOT / "core", out=ROOT / "build" / "wave_host"):
    names = [src / n for n in ("c5r_wave_host.c", "c5r_wave.c")]
    o = out.with_suffix(".dll")
    o.parent.mkdir(exist_ok=True)
    if not o.exists() or o.stat().st_mtime < max(p.stat().st_mtime for p in src.glob("c5r_wave*")):
        subprocess.run(["gcc", *flags, "-shared", "-Wall", "-Wextra", "-o", str(o), *map(str, names)], check=True)
    lib = C.CDLL(str(o))
    lib.c5r_wvh_init.argtypes = [C.c_void_p, C.c_uint8, C.c_uint32, C.c_uint16]
    lib.c5r_wvh_in.argtypes = [C.c_void_p, C.c_void_p, C.c_uint32, GOT, C.c_void_p]
    lib.c5r_wvh_head.argtypes = [C.c_uint8, C.c_void_p, C.c_uint32]
    lib.c5r_wvh_frame.argtypes = [C.c_uint8, C.c_char_p, C.c_void_p, C.c_uint32]
    lib.c5r_wvh_head.restype = lib.c5r_wvh_frame.restype = C.c_uint32
    return lib


class Decoder:
    def __init__(self, lib, levels, clock, cycles=CYCLES):
        self.levels = levels
        self.lib, self.got = lib, []            # (data or None, wrong bytes put right, wrong symbols in the mark, error)
        self.state = C.create_string_buffer(16384)
        lib.c5r_wvh_init(self.state, levels, clock, cycles)
        self.call = GOT(lambda _, d, fixed, slips, err: self.got.append((C.string_at(d, DATA) if fixed >= 0 else None, fixed, slips, err / 1024)))

    def feed(self, samples):
        a = np.ascontiguousarray(samples, dtype="<u2")
        self.lib.c5r_wvh_in(self.state, a.ctypes.data, len(a), self.call, None)


def symbols(lib, levels, blocks):
    """-> (number of symbols, 4 to a byte)"""
    n = HEAD + len(blocks) * SYMBOLS[levels]
    out = np.zeros(n // 4 + 65, np.uint8)
    lib.c5r_rs_init(1)
    at = lib.c5r_wvh_head(levels, out.ctypes.data, 0)
    for b in blocks:
        at = lib.c5r_wvh_frame(levels, bytes(b), out.ctypes.data, at)
    assert at == n
    return n, out[:-(-n // 256) * 64].tobytes().ljust(-(-n // 256) * 64, b"\0")
