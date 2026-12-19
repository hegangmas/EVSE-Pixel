"""Exercise real ARM artifacts in isolation, without a USB connection."""
import hashlib
import json
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.flash.dfu import validate
from tools.ota import validate_app_image
from tools.package_ota import package
from tools.release import release


def reject(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError(f"{fn.__name__} accepted damaged input")


def check(root, tmp):
    names = ("bootloader", "matrix", "bench", "fireplace")
    for name in names:
        copyfile(root / (name + ".elf"), tmp / (name + ".elf"))
    release(tmp)
    original = {p: p.read_bytes() for p in tmp.iterdir() if p.suffix in (".json", ".bin")}
    boot = tmp / "bootloader.bin"
    for path in (boot, tmp / "factory-matrix.bin"):
        reject(validate, original[path], hashlib.sha256(original[path]).hexdigest(), legacy=True)
    bm = tmp / "bootloader.json"
    out = tmp / "invalid.bin"
    for name in names[1:]:
        app = tmp / (name + ".bin")
        am = json.loads(app.with_suffix(".json").read_text())
        for cut in (4, 128, 512, 2048):
            app.write_bytes(original[app][:-cut])
            reject(validate_app_image, app.read_bytes(), am)
            reject(package, boot, app, out, am, boot_manifest=bm)
            assert not out.exists()
    release(tmp)
    assert all(p.read_bytes() == data for p, data in original.items())
    app = tmp / "matrix.bin"
    for length in (64, len(original[boot]) - 4):
        short = original[boot][:length]
        boot.write_bytes(short)
        reject(package, boot, app, out, tmp / "matrix.json", boot_manifest=bm)
        assert not out.exists()
        image = short.ljust(0x4000, b"\xff") + original[app]
        reject(validate, image, hashlib.sha256(image).hexdigest(), boot_manifest=bm)
        release(tmp)
        assert all(p.read_bytes() == data for p, data in original.items())
    print("ELF re-export, 12 application truncations and 2 bootloader truncations passed")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        check(Path("build/arm"), Path(directory))
