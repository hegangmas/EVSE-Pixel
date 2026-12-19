"""Explicit RevA ROM DFU write with backup and readback. Never leaves DFU."""
import argparse
import hashlib
from pathlib import Path
import re
import struct
import subprocess

VID = "28e9:0189"
BASE = 0x08000000
PAGE = 2048


def validate(data, digest):
    if not 512 < len(data) <= 256*1024 or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("unexpected image size or SHA256")
    sp, pc = struct.unpack_from("<II", data)
    if sp != 0x20018000 or not pc & 1 or not BASE+512 <= pc < BASE+len(data):
        raise ValueError("invalid RevA vectors")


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


def flash(image, sha256, path, serial, archive, overwrite=False):
    digest, directory = sha256, archive
    data = image.read_bytes()
    validate(data, digest)
    identify(path, serial)
    directory.mkdir(mode=0o700)
    source = directory/"image.bin"
    source.write_bytes(data)
    target = ("-d", VID, "-p", path, "-S", serial, "-a", "0")

    def read(name, length):
        out = directory/name
        run(*target, "-s", f"0x08000000:{length}", "-U", str(out))
        result = out.read_bytes()
        if len(result) != length:
            raise IOError("incomplete readback")
        return result

    size = (len(data)+PAGE-1)//PAGE*PAGE
    old = read("before.bin", size)
    if not overwrite and old != b"\xff"*size:
        raise ValueError("nonblank pages saved, explicit --overwrite required")
    identify(path, serial)
    validate(source.read_bytes(), digest)
    run(*target, "-s", "0x08000000", "-D", str(source))
    if read("verify.bin", len(data)) != data:
        raise IOError("verification failed, stay in DFU")
    print("Verified", digest, "Release BOOT and press RESET once.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--path", required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--write", action="store_true", required=True)
    flash(**{k: v for k, v in vars(parser.parse_args()).items() if k != "write"})
