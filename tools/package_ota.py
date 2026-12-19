"""Package and verify a RevA OTA first-install factory image (Bootloader + App)."""
import argparse
import hashlib
import json
import struct
import zlib
from pathlib import Path

BOARD = "RevA"
BOOT_BASE = 0x08000000
BOOT_SIZE = 0x00004000
APP_BASE = 0x08004000
APP_MAX = 0x0001C000
RAM_TOP = 0x20018000


def package(boot_path, app_path, out_path, manifest_path=None):
    boot = Path(boot_path).read_bytes()
    app = Path(app_path).read_bytes()
    if not (64 <= len(boot) <= BOOT_SIZE):
        raise ValueError(f"Bootloader size {len(boot)} out of range 64..{BOOT_SIZE}")
    if not (0x100 <= len(app) <= APP_MAX):
        raise ValueError(f"App size {len(app)} out of range 256..{APP_MAX}")

    bsp, bpc = struct.unpack_from("<II", boot, 0)
    if bsp != RAM_TOP or not (bpc & 1) or not (BOOT_BASE + 64 <= bpc < APP_BASE):
        raise ValueError(f"Invalid bootloader vectors: SP=0x{bsp:08X} PC=0x{bpc:08X}")
    asp, apc = struct.unpack_from("<II", app, 0)
    if asp != RAM_TOP or not (apc & 1) or not (APP_BASE + 64 <= apc < APP_BASE + len(app)):
        raise ValueError(f"Invalid app vectors (must be linked at 0x08004000): SP=0x{asp:08X} PC=0x{apc:08X}")

    combined = boot + b"\xFF" * (BOOT_SIZE - len(boot)) + app
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(combined)

    manifest = {
        "board": BOARD,
        "type": "factory-ota-combined",
        "flash_base": f"0x{BOOT_BASE:08X}",
        "bootloader": {
            "base": f"0x{BOOT_BASE:08X}",
            "size": len(boot),
            "sha256": hashlib.sha256(boot).hexdigest(),
            "sp": f"0x{bsp:08X}",
            "pc": f"0x{bpc:08X}",
        },
        "app": {
            "base": f"0x{APP_BASE:08X}",
            "size": len(app),
            "crc32": f"0x{zlib.crc32(app) & 0xFFFFFFFF:08X}",
            "sha256": hashlib.sha256(app).hexdigest(),
            "sp": f"0x{asp:08X}",
            "pc": f"0x{apc:08X}",
        },
        "factory": {
            "file": str(out),
            "size": len(combined),
            "sha256": hashlib.sha256(combined).hexdigest(),
        },
        "erase_meta_recommended": "0x0803C000",
    }
    if manifest_path:
        Path(manifest_path).write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--boot", required=True)
    p.add_argument("--app", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--manifest")
    args = p.parse_args()
    info = package(args.boot, args.app, args.out, args.manifest)
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
