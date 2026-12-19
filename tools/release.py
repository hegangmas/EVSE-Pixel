"""Re-export release artifacts from linked ELFs even on an incremental build."""
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.flash.dfu import boot_info, validate
from tools.package_ota import app_info, package


def release(root):
    root = Path(root)
    # Stage the entire set before replacing any existing manifest. Never
    # generate a release identity from a potentially stale post-build .bin.
    with TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp)
        for name in ("bootloader", "matrix", "fireplace", "bench"):
            elf = root / (name + ".elf")
            binary = stage / (name + ".bin")
            subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", elf, binary], check=True)
            info = (boot_info if name == "bootloader" else app_info)(binary.read_bytes())
            binary.with_suffix(".json").write_text(json.dumps(info, indent=2) + "\n")
        factory = stage / "factory-matrix.bin"
        boot_manifest = stage / "bootloader.json"
        manifest = package(stage / "bootloader.bin", stage / "matrix.bin", factory,
                           stage / "matrix.json", factory.with_suffix(".json"),
                           boot_manifest=boot_manifest)
        validate(factory.read_bytes(), manifest["factory"]["sha256"], boot_manifest=boot_manifest)
        for artifact in sorted(stage.iterdir()):
            artifact.replace(root / artifact.name)


if __name__ == "__main__":
    release(sys.argv[1])
