"""Shared POSIX USB CDC v1 transport helpers (standard library only)."""
from binascii import crc_hqx
from contextlib import contextmanager
import fcntl
import glob
import os
from pathlib import Path
import select
import struct
import sys
import tempfile
import termios
import time
import tty

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from shared.wire import encode


def find_port(explicit=None):
    if explicit:
        return explicit
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    if len(ports) != 1:
        raise RuntimeError(f"Expected 1 /dev/cu.usbmodem* port, found {ports}; pass --port")
    return ports[0]


def decode_map(data):
    if len(data) != 49:
        raise ValueError("invalid diagnostic length")
    report = {"state": ["idle", "running", "done", "failed"][data[0]]}
    for start, key in [(1, "open"), (25, "short")]:
        report[key] = []
        for index in range(192):
            if data[start + index // 8] & (1 << (index % 8)):
                sw, cs = divmod(index, 16)
                report[key].append(f"D{cs * 4 + sw // 3 + 1}.{'RGB'[sw % 3]}")
    return report


def write_all(fd: int, data: bytes, timeout_s: float = 1.0):
    view = memoryview(data)
    written = 0
    deadline = time.perf_counter() + timeout_s
    while written < len(data):
        rem = deadline - time.perf_counter()
        if rem <= 0:
            raise TimeoutError("write timeout")
        _, w, _ = select.select([], [fd], [], rem)
        if not w:
            raise TimeoutError("write select timeout")
        try:
            n = os.write(fd, view[written:])
            if n > 0:
                written += n
        except BlockingIOError:
            pass


def read_frame_keep_tail(fd: int, timeout_s: float = 0.5):
    buf = bytearray()
    deadline = time.perf_counter() + timeout_s
    while True:
        while len(buf) >= 2:
            if buf[0] != ord("P") or buf[1] != ord("X"):
                idx = buf.find(b"PX", 1)
                if idx == -1:
                    if buf[-1] == ord("P"):
                        del buf[:-1]
                    else:
                        buf.clear()
                    break
                del buf[:idx]
            if len(buf) < 8:
                break
            ver, op, seq, plen = struct.unpack_from("<BBHH", buf, 2)
            if ver != 1 or plen > 192:
                del buf[:1]
                continue
            total = plen + 10
            if len(buf) < total:
                break
            body = bytes(buf[2 : 8 + plen])
            (got_crc,) = struct.unpack_from("<H", buf, 8 + plen)
            if crc_hqx(body, 0xFFFF) != got_crc:
                del buf[:1]
                continue
            payload = bytes(buf[8 : 8 + plen])
            tail = bytes(buf[total:])
            return op, seq, payload, tail

        rem = deadline - time.perf_counter()
        if rem <= 0:
            raise TimeoutError(f"read timeout (buffered={len(buf)})")
        r, _, _ = select.select([fd], [], [], rem)
        if not r:
            raise TimeoutError(f"read select timeout (buffered={len(buf)})")
        chunk = os.read(fd, 4096)
        if chunk:
            buf.extend(chunk)


def drain_input(fd: int, quiet_s: float = 0.06):
    deadline = time.perf_counter() + quiet_s
    while True:
        rem = deadline - time.perf_counter()
        if rem <= 0:
            break
        r, _, _ = select.select([fd], [], [], rem)
        if not r:
            break
        try:
            data = os.read(fd, 16384)
            if data:
                deadline = time.perf_counter() + quiet_s
        except BlockingIOError:
            pass


class Bench:
    def __init__(self, fd):
        self.fd = fd
        self.seq = 0

    def request(self, op, payload=b""):
        self.seq = (self.seq + 1) & 65535
        frame = encode(op, self.seq, payload)
        deadline = time.monotonic() + 0.25
        while frame:
            if not select.select([], [self.fd], [], max(0, deadline - time.monotonic()))[1]:
                raise TimeoutError("write timeout")
            frame = frame[os.write(self.fd, frame):]
        reply = bytearray()
        needed = 8
        while len(reply) < needed:
            if not select.select([self.fd], [], [], max(0, deadline - time.monotonic()))[0]:
                raise TimeoutError("reply timeout")
            chunk = os.read(self.fd, needed - len(reply))
            if not chunk:
                raise OSError("disconnected")
            reply.extend(chunk)
            if len(reply) == 8:
                magic, version, code, seq, size = struct.unpack("<2sBBHH", reply)
                if magic != b"PX" or version != 1 or size > 192 or seq != self.seq:
                    raise ValueError("invalid response header")
                needed = size + 10
        if crc_hqx(reply[2:-2], 65535) != int.from_bytes(reply[-2:], "little"):
            raise ValueError("CRC mismatch")
        if code == 255:
            raise ValueError(f"device error {reply[8]}")
        if code != (op | 128):
            raise ValueError("unexpected response")
        return reply[8:-2]

    def command(self, line):
        op, *args = line.split()
        params = bytes(map(int, args))
        if op == "status":
            return dict(zip(["ms", "submitted", "dropped", "errors"],
                            struct.unpack("<4I", self.request(2))))
        if op == "scan":
            self.request(0x12, bytes(2))
            time.sleep(0.03)
            self.request(4)
            for _ in range(25):
                time.sleep(0.02)
                result = decode_map(self.request(3))
                if result["state"] != "running":
                    return result
            raise TimeoutError("scan timeout")
        if op == "off":
            self.request(0x12, bytes(2))
        elif op == "light" and len(params) == 1:
            self.request(0x11, params)
        elif op == "tune" and len(params) == 5:
            self.request(0x13, params)
        elif op == "pattern" and len(params) == 1:
            self.request(0x12, params + b"d")
        else:
            raise ValueError("status | off | light 10 | tune 22 100 95 90 1 | pattern 2 | scan")
        return {"ok": True}


@contextmanager
def raw_serial(port, *, lock_device=True, flush=False):
    lock = None
    if lock_device:
        lock_name = f"pixel-{os.getuid()}-{os.stat(port).st_rdev}.lock"
        lock = open(Path(tempfile.gettempdir()) / lock_name, "a")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        saved = termios.tcgetattr(fd)
        tty.setraw(fd)
        attrs = termios.tcgetattr(fd)
        attrs[2] |= termios.CLOCAL | termios.CREAD
        if hasattr(termios, "CRTSCTS"):
            attrs[2] &= ~termios.CRTSCTS
        attrs[4] = termios.B115200
        attrs[5] = termios.B115200
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        if flush:
            termios.tcflush(fd, termios.TCIOFLUSH)
        try:
            yield fd
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, saved)
    finally:
        os.close(fd)
        if lock is not None:
            lock.close()


@contextmanager
def connection(port):
    with raw_serial(port, lock_device=True, flush=False) as fd:
        yield Bench(fd)
