"""Negative and roundtrip tests for DFU factory packaging and OTA uploader."""
import hashlib
import json
import struct
import zlib
from pathlib import Path
import pytest
from tools.flash import dfu
from tools import ota, package_ota


def make_boot():
    return struct.pack("<II", 0x20018000, 0x08000165) + bytes(876)


def make_app(size=4096, pc=0x08004249, with_tag=True):
    body = bytearray(size - 8)
    if with_tag and size >= 4096:
        body[-len(ota.OTA_CAP_TAG):] = ota.OTA_CAP_TAG
    return struct.pack("<II", 0x20018000, pc) + bytes(body)


def test_package_and_dfu_separation(tmp_path):
    boot_p = tmp_path / "boot.bin"
    app_p = tmp_path / "app.bin"
    app_man_p = tmp_path / "app.json"
    out_p = tmp_path / "factory.bin"
    man_p = tmp_path / "manifest.json"
    boot_p.write_bytes(make_boot())
    app_p.write_bytes(make_app())

    boot_manifest = dfu.boot_info(make_boot())
    app_manifest = package_ota.app_info(make_app())
    app_man_p.write_text(json.dumps(app_manifest))
    assert app_manifest["type"] == "ota-app"

    # Missing app_manifest must be rejected
    with pytest.raises(ValueError, match="manifest"):
        package_ota.package(boot_p, app_p, out_p)

    info = package_ota.package(boot_p, app_p, out_p, app_manifest=app_man_p, boot_manifest=boot_manifest, manifest_path=man_p)
    assert info["board"] == "RevA"
    assert man_p.exists()
    factory = out_p.read_bytes()
    dfu.validate(factory, hashlib.sha256(factory).hexdigest(), boot_manifest=boot_manifest)

    # Reject single app at base DFU entry
    app = app_p.read_bytes()
    with pytest.raises(ValueError):
        dfu.validate(app, hashlib.sha256(app).hexdigest())

    # Reject bare legacy v0.3.0 app at factory entry; requires an approved legacy digest
    legacy = make_app(size=1024, pc=0x08000249, with_tag=False)
    with pytest.raises(ValueError):
        dfu.validate(legacy, hashlib.sha256(legacy).hexdigest())
    with pytest.raises(ValueError, match="approved"):
        dfu.validate(legacy, hashlib.sha256(legacy).hexdigest(), legacy=True)

    # Reject bad app vector or non-OTA app in emit/package
    bad_app = tmp_path / "bad_app.bin"
    bad_app.write_bytes(legacy)
    with pytest.raises(ValueError):
        package_ota.app_info(bad_app.read_bytes())
    with pytest.raises(ValueError):
        package_ota.package(boot_p, bad_app, tmp_path / "bad_factory.bin", app_manifest=app_manifest, boot_manifest=boot_manifest)

    # Reject truncated app even when OTA_CAP_TAG is still present inside the slice
    full_with_early_tag = bytearray(8192)
    struct.pack_into("<II", full_with_early_tag, 0, 0x20018000, 0x08004249)
    full_with_early_tag[512:512 + len(ota.OTA_CAP_TAG)] = ota.OTA_CAP_TAG
    full_p = tmp_path / "full.bin"
    full_p.write_bytes(bytes(full_with_early_tag))
    full_man = package_ota.app_info(full_p.read_bytes())
    for cut in (4, 128, 512, 2048):
        trunc = bytes(full_with_early_tag[:-cut])
        trunc_p = tmp_path / f"trunc_{cut}.bin"
        trunc_p.write_bytes(trunc)
        with pytest.raises(ValueError):
            ota.validate_app_image(trunc)
        with pytest.raises(ValueError):
            ota.validate_app_image(trunc, manifest=full_man)
        with pytest.raises(ValueError):
            package_ota.package(boot_p, trunc_p, tmp_path / "t.bin", app_manifest=full_man, boot_manifest=boot_manifest)

    # Reject non-OTA app (pixel.bin style)
    no_tag_p = tmp_path / "pixel.bin"
    no_tag_p.write_bytes(make_app(size=4096, with_tag=False))
    with pytest.raises(ValueError):
        package_ota.app_info(no_tag_p.read_bytes())
    with pytest.raises(ValueError):
        package_ota.package(boot_p, no_tag_p, tmp_path / "p.bin", app_manifest=app_manifest, boot_manifest=boot_manifest)


def test_ota_validate_negatives():
    valid = make_app()
    manifest = {
        "board": "RevA",
        "type": "ota-app",
        "base": "0x08004000",
        "size": len(valid),
        "sha256": hashlib.sha256(valid).hexdigest(),
        "crc32": f"0x{zlib.crc32(valid) & 0xFFFFFFFF:08X}",
    }
    # Omitting manifest must ALWAYS fail
    with pytest.raises(ValueError, match="manifest"):
        ota.validate_app_image(valid)
    # Legacy bare app (wrong base)
    with pytest.raises(ValueError):
        ota.validate_app_image(make_app(size=4096, pc=0x08000249), manifest)
    # Even (non-Thumb) reset vector
    with pytest.raises(ValueError):
        ota.validate_app_image(make_app(size=4096, pc=0x08004248), manifest)
    # Truncated
    with pytest.raises(ValueError):
        ota.validate_app_image(make_app(size=128, pc=0x08004041), manifest)
    # Oversized (> 112 KiB)
    with pytest.raises(ValueError):
        ota.validate_app_image(make_app(size=0x1C001, pc=0x08004249), manifest)
    # Wrong SP
    bad_sp = struct.pack("<II", 0x20020000, 0x08004249) + bytes(4088)
    with pytest.raises(ValueError):
        ota.validate_app_image(bad_sp, manifest)
    # Missing OTA capability tag
    with pytest.raises(ValueError):
        ota.validate_app_image(make_app(size=4096, with_tag=False), manifest)
    # Valid with matching manifest
    ota.validate_app_image(valid, manifest=manifest)
    with pytest.raises(ValueError):
        ota.validate_app_image(valid, manifest=dict(manifest, board="RevB"))
    with pytest.raises(ValueError):
        ota.validate_app_image(valid, manifest=dict(manifest, sha256="0" * 64))


def test_ota_wait_reconnect_checks_crc_and_timeout(monkeypatch):
    data = make_app(size=1024)
    good_crc = zlib.crc32(data) & 0xFFFFFFFF

    class FakeDev:
        def __init__(self, crc):
            self.crc = crc
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def command(self, name):
            return {"ms": 100, "submitted": 5, "dropped": 0, "errors": 0}
        def request(self, op, payload=b""):
            if op == 1:
                return b""
            if op == 0x24:
                return struct.pack("<III", 0x08004000, 0x0001C000, self.crc)
            raise AssertionError(op)

    monkeypatch.setattr(ota.time, "sleep", lambda s: None)
    monkeypatch.setattr(ota, "connection", lambda p: FakeDev(good_crc))
    assert ota.wait_reconnect("/dev/mock", len(data), good_crc, timeout=1.0) is True

    monkeypatch.setattr(ota, "connection", lambda p: FakeDev(good_crc ^ 1))
    with pytest.raises(RuntimeError, match="mismatch"):
        ota.wait_reconnect("/dev/mock", len(data), good_crc, timeout=1.0)

    def offline(p):
        raise OSError("not enumerated")
    monkeypatch.setattr(ota, "connection", offline)
    assert ota.wait_reconnect("/dev/mock", len(data), good_crc, timeout=0.0) is False


def test_boot_manifest_and_actual_entry(tmp_path):
    boot, app = make_boot(), make_app()
    bm, am = dfu.boot_info(boot), package_ota.app_info(app)
    b, a, out = (tmp_path / n for n in ("boot", "app", "factory"))
    a.write_bytes(app)
    with pytest.raises(ValueError, match="reset vector"):
        dfu.boot_info(boot[:128])
    for data, manifest in [(boot, None), (boot, dict(bm, board="RevB")),
                           (boot[:64], bm), (boot[:-4], bm),
                           (boot[:-1] + b"X", bm), (boot + b"X", bm)]:
        b.write_bytes(data)
        with pytest.raises(ValueError):
            package_ota.package(b, a, out, am, boot_manifest=manifest)
        assert not out.exists()
        factory = data.ljust(0x4000, b"\xff") + app
        with pytest.raises(ValueError):
            dfu.validate(factory, hashlib.sha256(factory).hexdigest(), boot_manifest=manifest)
