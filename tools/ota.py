"""Zero-button USB CDC OTA uploader for EVSE-Pixel RevA (v1 opcodes 0x20..0x24)."""
import argparse
import glob
import hashlib
import json
import struct
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from host.bench.tune import connection

BOARD = "RevA"
APP_BASE = 0x08004000
APP_MIN_SIZE = 0x00001000
APP_MAX_SIZE = 0x0001C000
CHUNK_SIZE = 180  # 4-byte offset + 180-byte data = 184 <= 192 v1 payload limit
OTA_CAP_TAG = struct.pack("<IIII", 0x544F5850, 0x41564552, APP_BASE, APP_MIN_SIZE)


def find_port(explicit=None):
    if explicit:
        return explicit
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    if len(ports) != 1:
        raise RuntimeError(f"Expected 1 /dev/cu.usbmodem* port, found {ports}; pass --port")
    return ports[0]


def validate_app_image(data, manifest=None):
    if not isinstance(manifest, dict):
        raise ValueError("Release manifest is required for OTA app validation")
    if not (APP_MIN_SIZE <= len(data) <= APP_MAX_SIZE):
        raise ValueError(f"App image size {len(data)} out of range {APP_MIN_SIZE}..{APP_MAX_SIZE}")
    sp, pc = struct.unpack_from("<II", data, 0)
    if not (0x20000000 < sp <= 0x20018000 and sp % 8 == 0):
        raise ValueError(f"Invalid initial SP: 0x{sp:08X}")
    if (pc & 1) == 0 or not (APP_BASE + 64 <= (pc & ~1) < APP_BASE + len(data)):
        raise ValueError(f"Invalid Reset PC: 0x{pc:08X} (expected in 0x{APP_BASE+64:08X}..0x{APP_BASE+len(data):08X})")
    if OTA_CAP_TAG not in data:
        raise ValueError("Image lacks RevA OTA capability tag (non-OTA or truncated image)")
    if manifest.get("board") != BOARD:
        raise ValueError(f"Unexpected board in manifest: {manifest.get('board')}")
    if manifest.get("type") not in ("ota-app", "factory-ota-combined"):
        raise ValueError(f"Unexpected image type in manifest: {manifest.get('type')}")
    app_info = manifest.get("app", manifest)
    if int(app_info["base"], 16) != APP_BASE:
        raise ValueError(f"Unexpected app base in manifest: {app_info['base']}")
    if int(app_info["size"]) != len(data):
        raise ValueError(f"Image size mismatch: {len(data)} != {app_info['size']}")
    actual_sha = hashlib.sha256(data).hexdigest()
    if app_info["sha256"] != actual_sha:
        raise ValueError(f"Image SHA-256 mismatch: {actual_sha} != {app_info['sha256']}")
    actual_crc = zlib.crc32(data) & 0xFFFFFFFF
    if int(app_info["crc32"], 16) != actual_crc:
        raise ValueError(f"Image CRC32 mismatch: 0x{actual_crc:08X} != {app_info['crc32']}")


def upload_ota(port, data, label="image"):
    crc = zlib.crc32(data) & 0xFFFFFFFF
    total = len(data)
    print(f"OTA {label}: {total} bytes, CRC32=0x{crc:08X}, port={port}", flush=True)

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
    p.add_argument("--manifest", required=True,
                   help="Release manifest JSON to verify board/type/base/size/SHA-256/CRC32")
    p.add_argument("--port", help="Explicit serial port (/dev/cu.usbmodem*)")
    p.add_argument("--no-wait", action="store_true", help="Do not wait for board to reboot")
    args = p.parse_args()
    data = Path(args.bin).read_bytes()
    manifest = json.loads(Path(args.manifest).read_text())
    validate_app_image(data, manifest=manifest)
    expected_crc = zlib.crc32(data) & 0xFFFFFFFF
    port = find_port(args.port)
    upload_ota(port, data, label=args.bin)
    if not args.no_wait:
        ok = wait_reconnect(port, len(data), expected_crc)
        if not ok:
            sys.exit(1)


if __name__ == "__main__":
    main()
