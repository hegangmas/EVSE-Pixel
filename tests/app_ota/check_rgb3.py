"""Verify compiled rgb3_vectors binary against tests/app_ota/reva_rgb3.npy (<= 1 PWM code)."""
import ast
import math
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NPY_PATH = ROOT / "tests/app_ota/reva_rgb3.npy"
VEC_EXE = ROOT / "build/ota/rgb3_vectors"


def load_npy(path):
    raw = Path(path).read_bytes()
    assert raw[:6] == b"\x93NUMPY"
    major = raw[6]
    if major == 1:
        hlen = struct.unpack_from("<H", raw, 8)[0]
        header = raw[10:10 + hlen].decode("latin1")
        body = raw[10 + hlen:]
    else:
        hlen = struct.unpack_from("<I", raw, 8)[0]
        header = raw[12:12 + hlen].decode("latin1")
        body = raw[12 + hlen:]
    meta = ast.literal_eval(header.strip())
    assert meta["shape"] == (7, 64, 3) and not meta["fortran_order"]
    fmt = "<d" if "f8" in meta["descr"] else "<f"
    step = struct.calcsize(fmt)
    vals = [struct.unpack_from(fmt, body, i)[0] for i in range(0, len(body), step)]
    assert len(vals) == 7 * 64 * 3
    anchors = []
    for idx in (1, 3, 5):
        base = idx * 64 * 3
        anchors.append(vals[base:base + 64 * 3])
    return anchors


def main():
    anchors = load_npy(NPY_PATH)
    out = subprocess.check_output([str(VEC_EXE)])
    expected_len = 101 * 64 * 3 * 256
    assert len(out) == expected_len, f"got {len(out)}, expected {expected_len}"

    max_err = 0.0
    pos = 0
    for b in range(101):
        row = 0 if b < 10 else 1
        lo = 3.0 if b < 10 else 10.0
        hi = 10.0 / 3.0 if b < 10 else 5.0
        w = max(0.0, min(1.0, math.log(max(b, 3) / lo) / math.log(hi)))
        a0, a1 = anchors[row], anchors[row + 1]
        for led in range(64):
            for ch in range(3):
                idx = led * 3 + ch
                gain = a0[idx] * (1.0 - w) + a1[idx] * w
                for v in range(256):
                    ref = min(255.0, v * gain)
                    got = out[pos]
                    pos += 1
                    err = abs(got - ref)
                    if err > max_err:
                        max_err = err
                    if err > 1.0 + 1e-9:
                        raise AssertionError(
                            f"b={b} led={led} ch={ch} v={v}: got={got} ref={ref:.3f} err={err:.3f}"
                        )
    print(f"RGB3 vectors verified ({expected_len} cases, max_err={max_err:.4f} <= 1.0)")


if __name__ == "__main__":
    main()
