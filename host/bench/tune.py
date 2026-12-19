"""POSIX live calibration console for bench.bin. No third-party packages."""
import argparse
from contextlib import contextmanager
from binascii import crc_hqx
import fcntl
import json
import os
from pathlib import Path
import select
import tempfile
import struct
import sys
import termios
import time
import tty

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from shared.wire import encode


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


class Bench:
    def __init__(self, fd):
        self.fd = fd
        self.seq = 0

    def request(self, op, payload=b""):
        self.seq = (self.seq + 1) & 65535
        frame = encode(op, self.seq, payload)
        deadline = time.monotonic() + 0.25
        while frame:
            if not select.select([], [self.fd], [], max(0, deadline-time.monotonic()))[1]:
                raise TimeoutError("write timeout")
            frame = frame[os.write(self.fd, frame):]
        reply = bytearray()
        needed = 8
        while len(reply) < needed:
            if not select.select([self.fd], [], [], max(0, deadline-time.monotonic()))[0]:
                raise TimeoutError("reply timeout")
            chunk = os.read(self.fd, needed-len(reply))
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
            return dict(zip(["ms","submitted","dropped","errors"],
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
        elif op == "light" and len(params)==1:
            self.request(0x11, params)
        elif op == "tune" and len(params)==5:
            self.request(0x13, params)
        elif op == "pattern" and len(params)==1:
            self.request(0x12, params+b"d")
        else:
            raise ValueError("status | off | light 10 | tune 22 100 95 90 1 | pattern 2 | scan")
        return {"ok": True}


@contextmanager
def connection(port):
    lock_name = f"pixel-{os.getuid()}-{os.stat(port).st_rdev}.lock"
    lock = open(Path(tempfile.gettempdir()) / lock_name, "a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        saved = termios.tcgetattr(fd)
        tty.setraw(fd)
        try:
            yield Bench(fd)
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, saved)
    finally:
        os.close(fd)
        lock.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", help="explicit serial port, e.g. /dev/cu.usbmodem...")
    args = parser.parse_args()
    with connection(args.port) as link:
        try:
            print("status | light 10 | pattern 1..4 | tune 22 100 95 90 1 | scan | off | quit")
            for line in sys.stdin:
                if line.strip() == "quit":
                    break
                if not line.strip():
                    continue
                try:
                    print(json.dumps(link.command(line)), flush=True)
                except ValueError as exc:
                    print(exc, file=sys.stderr)
        finally:
            link.command("off")


if __name__ == "__main__":
    main()
