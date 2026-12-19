"""Generate release manifests and package verified RevA OTA factory images."""
import argparse
import hashlib
import json
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.flash.dfu import validate_boot
from tools.ota import APP_BASE, APP_MAX_SIZE, APP_MIN_SIZE, BOARD, OTA_CAP_TAG, validate_app_image

BOOT_BASE = 0x08000000
BOOT_SIZE = 0x00004000
RAM_TOP = 0x20018000


def app_info(app):
    """Build a release manifest from a controlled OTA-capable app binary."""
    if not (APP_MIN_SIZE <= len(app) <= APP_MAX_SIZE):
        raise ValueError(f"App size {len(app)} out of range {APP_MIN_SIZE}..{APP_MAX_SIZE}")
    asp, apc = struct.unpack_from("<II", app, 0)
    if asp != RAM_TOP or not (apc & 1) or not (APP_BASE + 64 <= (apc & ~1) < APP_BASE + len(app)):
        raise ValueError(f"Invalid app vectors (must be linked at 0x08004000): SP=0x{asp:08X} PC=0x{apc:08X}")
    if OTA_CAP_TAG not in app:
        raise ValueError("App lacks RevA OTA capability tag")
    info = {
        "board": BOARD,
        "type": "ota-app",
        "base": f"0x{APP_BASE:08X}",
        "size": len(app),
        "crc32": f"0x{zlib.crc32(app) & 0xFFFFFFFF:08X}",
        "sha256": hashlib.sha256(app).hexdigest(),
        "sp": f"0x{asp:08X}",
        "pc": f"0x{apc:08X}",
    }
    return info


def package(boot_path, app_path, out_path, app_manifest=None, manifest_path=None, *, boot_manifest=None):
    if app_manifest is None:
        raise ValueError("App release manifest is required before packaging factory image")
    if isinstance(app_manifest, (str, Path)):
        app_manifest = json.loads(Path(app_manifest).read_text())

    boot = Path(boot_path).read_bytes()
    app = Path(app_path).read_bytes()
    boot_record = validate_boot(boot, boot_manifest)

    # Enforce identical app validation (board, type, base, size, SHA-256, CRC32, OTA tag).
    validate_app_image(app, app_manifest)
    asp, apc = struct.unpack_from("<II", app, 0)

    combined = boot + b"\xFF" * (BOOT_SIZE - len(boot)) + app
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(combined)

    manifest = {
        "board": BOARD,
        "type": "factory-ota-combined",
        "flash_base": f"0x{BOOT_BASE:08X}",
        "bootloader": boot_record,
        "app": {
            "base": f"0x{APP_BASE:08X}",
            "size": len(app),
            "crc32": f"0x{zlib.crc32(app) & 0xFFFFFFFF:08X}",
            "sha256": hashlib.sha256(app).hexdigest(),
            "sp": f"0x{asp:08X}",
            "pc": f"0x{apc:08X}",
        },
        "factory": {
            "file": out.name,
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
    for arg in ("boot", "boot-manifest", "app", "app-manifest", "out"):
        p.add_argument("--" + arg, required=True)
    p.add_argument("--manifest")
    args = p.parse_args()
    info = package(args.boot, args.app, args.out, args.app_manifest, args.manifest,
                   boot_manifest=args.boot_manifest)
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
