"""Zero-button USB CDC OTA uploader for EVSE-Pixel RevA (v1 opcodes 0x20..0x23)."""
import argparse
import glob
import struct
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from host.bench.tune import connection

APP_BASE = 0x08004000
APP_MAX_SIZE = 0x0001C000
CHUNK_SIZE = 180  # 4-byte offset + 180-byte data = 184 <= 192 v1 payload limit


def find_port(explicit=None):
    if explicit:
        return explicit
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    if len(ports) != 1:
        raise RuntimeError(f"Expected 1 /dev/cu.usbmodem* port, found {ports}; pass --port")
    return ports[0]


def validate_app_image(data):
    if not (0x100 <= len(data) <= APP_MAX_SIZE):
        raise ValueError(f"App image size {len(data)} out of range 256..{APP_MAX_SIZE}")
    sp, pc = struct.unpack_from("<II", data, 0)
    if not (0x20000000 < sp <= 0x20018000 and sp % 8 == 0):
        raise ValueError(f"Invalid initial SP: 0x{sp:08X}")
    if (pc & 1) == 0 or not (APP_BASE <= (pc & ~1) < APP_BASE + len(data)):
        raise ValueError(f"Invalid Reset PC: 0x{pc:08X} (expected in 0x{APP_BASE:08X}..0x{APP_BASE+len(data):08X})")


def upload_ota(port, image_path):
    data = Path(image_path).read_bytes()
    validate_app_image(data)
    crc = zlib.crc32(data) & 0xFFFFFFFF
    total = len(data)
    print(f"OTA {image_path}: {total} bytes, CRC32=0x{crc:08X}, port={port}", flush=True)

    t0 = time.monotonic()
    with connection(port) as dev:
        dev.request(0x20, struct.pack("<II", total, crc))
        off = 0
        last_pct = -1
        while off < total:
            chunk = data[off:off + CHUNK_SIZE]
            dev.request(0x21, struct.pack("<I", off) + chunk)
            off += len(chunk)
            pct = int(off * 100 // total)
            if pct >= last_pct + 10 or off == total:
                print(f"  {pct:3d}% ({off}/{total})", flush=True)
                last_pct = pct
        dev.request(0x22, b"")
    elapsed = time.monotonic() - t0
    print(f"Committed in {elapsed:.2f}s. Board is rebooting into new firmware...", flush=True)


def wait_reconnect(port, expected_size, expected_crc, timeout=6.0):
    deadline = time.monotonic() + timeout
    time.sleep(0.6)
    while time.monotonic() < deadline:
        try:
            with connection(port) as dev:
                dev.request(1)
                status = dev.command("status")
                resp = dev.request(0x24, struct.pack("<I", expected_size))
                if len(resp) != 12:
                    raise RuntimeError(f"unexpected OTA_INFO length: {len(resp)}")
                app_base, app_max, live_crc = struct.unpack("<III", resp)
                if app_base != APP_BASE or app_max != APP_MAX_SIZE:
                    raise RuntimeError(f"unexpected layout: base=0x{app_base:08X} max=0x{app_max:08X}")
                if live_crc != expected_crc:
                    raise RuntimeError(
                        f"version mismatch after reboot: device CRC32=0x{live_crc:08X}, "
                        f"expected 0x{expected_crc:08X}"
                    )
                print(
                    f"Verified live image! CRC32=0x{live_crc:08X}, status={status}",
                    flush=True,
                )
                return True
        except RuntimeError:
            raise
        except Exception:
            time.sleep(0.25)
    print("ERROR: board did not re-enumerate within timeout (transfer committed, boot unverified)",
          file=sys.stderr, flush=True)
    return False


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bin", help="App binary linked at 0x08004000")
    p.add_argument("--port", help="Explicit serial port (/dev/cu.usbmodem*)")
    p.add_argument("--no-wait", action="store_true", help="Do not wait for board to reboot")
    args = p.parse_args()
    data = Path(args.bin).read_bytes()
    validate_app_image(data)
    expected_crc = zlib.crc32(data) & 0xFFFFFFFF
    port = find_port(args.port)
    upload_ota(port, args.bin)
    if not args.no_wait:
        ok = wait_reconnect(port, len(data), expected_crc)
        if not ok:
            sys.exit(1)


if __name__ == "__main__":
    main()
