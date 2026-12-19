"""Explicit RevA ROM DFU write with backup and readback. Never leaves DFU."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess

VID = "28e9:0189"
BASE = 0x08000000
BOOT_SIZE = 0x4000
APP_BASE = BASE + BOOT_SIZE
APP_MAX = 0x1C000
META_BASE = 0x0803C000
PAGE = 2048
# A larger bootloader can also have a reset vector above BASE+512.
# Only previously verified bare images may use the legacy rollback path.
LEGACY_DIGESTS = frozenset({
    "d38c44045502c102f9e5f9fbb35d08ec60920bbb13ed67e60a8522b7750f9620",
    "437d9f0575adccc1540218bf9c1a39ae3c69dfd1d8e5c5e4f9c129bd1ef539f4",
    "3a87082701ad30ca7e1ee5dad204bc546a3f5d6f594b0ce66fa5d45e3e551064",
})


def boot_info(boot):
    if not 64 < len(boot) <= BOOT_SIZE:
        raise ValueError("invalid bootloader length")
    sp, pc = struct.unpack_from("<II", boot)
    if sp != 0x20018000 or not pc & 1 or not BASE + 64 <= (pc & ~1) < BASE + len(boot):
        raise ValueError("bootloader reset vector outside actual image")
    return {"board": "RevA", "type": "ota-bootloader", "base": f"0x{BASE:08X}",
            "size": len(boot), "sha256": hashlib.sha256(boot).hexdigest(),
            "sp": f"0x{sp:08X}", "pc": f"0x{pc:08X}"}


def validate_boot(region, manifest, *, padded=False):
    if isinstance(manifest, (str, Path)):
        manifest = json.loads(Path(manifest).read_text())
    if not isinstance(manifest, dict):
        raise ValueError("independent bootloader manifest required")
    size = manifest.get("size")
    if type(size) is not int or not 64 < size <= BOOT_SIZE:
        raise ValueError("invalid bootloader manifest length")
    if len(region) != (BOOT_SIZE if padded else size) or region[size:] != b"\xff" * (len(region)-size):
        raise ValueError("bootloader length or padding mismatch")
    info = boot_info(region[:size])
    if any(manifest.get(k) != v for k, v in info.items()):
        raise ValueError("bootloader does not match release manifest")
    return info


def validate(data, digest, legacy=False, boot_manifest=None):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("unexpected SHA256")
    if legacy:
        if digest not in LEGACY_DIGESTS:
            raise ValueError("not an approved RevA rollback image")
        if not 512 < len(data) <= 256*1024:
            raise ValueError("unexpected legacy image size")
        sp, pc = struct.unpack_from("<II", data)
        # Legacy bare v0.3.0 must start below OTA_APP_BASE; rejects 0x08004000 OTA apps.
        if sp != 0x20018000 or not pc & 1 or not BASE+512 <= pc < min(APP_BASE, BASE+len(data)):
            raise ValueError("invalid legacy RevA vectors (must start below 0x08004000)")
        return
    # Default mode: strict OTA factory combined image (Bootloader@0x08000000 + App@0x08004000).
    if not BOOT_SIZE + 0x100 <= len(data) <= BOOT_SIZE + APP_MAX:
        raise ValueError("expected factory image (bootloader + app); single app must use tools/ota.py")
    validate_boot(data[:BOOT_SIZE], boot_manifest, padded=True)
    asp, apc = struct.unpack_from("<II", data, BOOT_SIZE)
    if asp != 0x20018000 or not (apc & 1) or not APP_BASE+64 <= apc < BASE+len(data):
        raise ValueError("invalid app vectors at 0x08004000")


def run(*args):
    return subprocess.run(["dfu-util", *args], check=True, timeout=120,
                          stdout=subprocess.PIPE, text=True).stdout


def identify(path, serial):
    if not re.fullmatch(r"[0-9]+-[0-9.]+", path) or not re.fullmatch(r"[A-Za-z0-9]+", serial):
        raise ValueError("invalid USB identity")
    targets = [line for line in run("-l").splitlines()
               if f"Found DFU: [{VID}]" in line and "alt=0," in line]
    if len(targets) != 1 or not all(token in targets[0] for token in
            (f'path="{path}"', f'serial="{serial}"', '@Internal Flash')):
        raise ValueError("expected one matching RevA DFU target")
    if not re.search(r'@Internal Flash\s*/0x08000000/\s*512\*002Kg"', targets[0]):
        raise ValueError("unrecognized ROM layout, inspect manually")


def flash(image, sha256, path, serial, archive, overwrite=False, legacy=False, boot_manifest=None):
    digest, directory = sha256, archive
    data = image.read_bytes()
    validate(data, digest, legacy=legacy, boot_manifest=boot_manifest)
    identify(path, serial)
    directory.mkdir(mode=0o700)
    source = directory/"image.bin"
    source.write_bytes(data)
    target = ("-d", VID, "-p", path, "-S", serial, "-a", "0")

    def read(name, length, base=BASE):
        out = directory/name
        run(*target, "-s", f"0x{base:08X}:{length}", "-U", str(out))
        result = out.read_bytes()
        if len(result) != length:
            raise IOError("incomplete readback")
        return result

    size = (len(data)+PAGE-1)//PAGE*PAGE
    old = read("before.bin", size)
    if not overwrite and old != b"\xff"*size:
        raise ValueError("nonblank pages saved, explicit --overwrite required")
    if not legacy:
        # Back up and clear residual OTA metadata so a stale PENDING flag cannot overwrite the fresh app.
        meta_old = read("meta_before.bin", PAGE, base=META_BASE)
        if meta_old != b"\xff"*PAGE:
            blank = directory/"meta_clear.bin"
            blank.write_bytes(b"\xff"*PAGE)
            run(*target, "-s", f"0x{META_BASE:08X}", "-D", str(blank))
            if read("meta_after.bin", PAGE, base=META_BASE) != b"\xff"*PAGE:
                raise IOError("failed to clear OTA metadata page at 0x0803C000")
    identify(path, serial)
    validate(source.read_bytes(), digest, legacy=legacy, boot_manifest=boot_manifest)
    run(*target, "-s", "0x08000000", "-D", str(source))
    if read("verify.bin", len(data)) != data:
        raise IOError("verification failed, stay in DFU")
    print("Verified", digest, "Release BOOT and press RESET once.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--boot-manifest", type=Path, help="Required for OTA factory images")
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--path", required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--legacy", action="store_true",
                        help="allow bare v0.3.0 image linked at 0x08000000 (rollback only)")
    parser.add_argument("--write", action="store_true", required=True)
    flash(**{k: v for k, v in vars(parser.parse_args()).items() if k != "write"})
