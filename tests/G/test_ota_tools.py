"""Negative and roundtrip tests for DFU factory packaging and OTA uploader."""
import hashlib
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
    out_p = tmp_path / "factory.bin"
    man_p = tmp_path / "manifest.json"
    boot_p.write_bytes(make_boot())
    app_p.write_bytes(make_app())

    info = package_ota.package(boot_p, app_p, out_p, man_p)
    assert info["board"] == "RevA"
    assert man_p.exists()
    factory = out_p.read_bytes()
    dfu.validate(factory, hashlib.sha256(factory).hexdigest())

    # Reject single app at base DFU entry
    app = app_p.read_bytes()
    with pytest.raises(ValueError):
        dfu.validate(app, hashlib.sha256(app).hexdigest())

    # Reject bare legacy v0.3.0 app at factory entry; allow only with legacy=True
    legacy = make_app(size=1024, pc=0x08000249)
    with pytest.raises(ValueError):
        dfu.validate(legacy, hashlib.sha256(legacy).hexdigest())
    dfu.validate(legacy, hashlib.sha256(legacy).hexdigest(), legacy=True)

    # Reject bad app vector in packager
    bad_app = tmp_path / "bad_app.bin"
    bad_app.write_bytes(legacy)
    with pytest.raises(ValueError):
        package_ota.package(boot_p, bad_app, tmp_path / "bad_factory.bin")


def test_ota_validate_negatives():
    # Legacy bare app (wrong base)
    with pytest.raises(ValueError):
        ota.validate_app_image(make_app(size=4096, pc=0x08000249))
    # Even (non-Thumb) reset vector
    with pytest.raises(ValueError):
        ota.validate_app_image(make_app(size=4096, pc=0x08004248))
    # Truncated
    with pytest.raises(ValueError):
        ota.validate_app_image(make_app(size=128, pc=0x08004041))
    # Oversized (> 112 KiB)
    with pytest.raises(ValueError):
        ota.validate_app_image(make_app(size=0x1C001, pc=0x08004249))
    # Wrong SP
    bad_sp = struct.pack("<II", 0x20020000, 0x08004249) + bytes(4088)
    with pytest.raises(ValueError):
        ota.validate_app_image(bad_sp)
    # Missing OTA capability tag (e.g., pixel.bin or truncated image)
    with pytest.raises(ValueError):
        ota.validate_app_image(make_app(size=4096, with_tag=False))
    with pytest.raises(ValueError):
        ota.validate_app_image(make_app(size=4096)[:2048])
    # Valid with matching manifest
    valid = make_app()
    ota.validate_app_image(valid)
    manifest = {
        "board": "RevA",
        "type": "ota-app",
        "base": "0x08004000",
        "size": len(valid),
        "sha256": hashlib.sha256(valid).hexdigest(),
        "crc32": f"0x{zlib.crc32(valid) & 0xFFFFFFFF:08X}",
    }
    ota.validate_app_image(valid, manifest=manifest)
    bad_manifest = dict(manifest, board="RevB")
    with pytest.raises(ValueError):
        ota.validate_app_image(valid, manifest=bad_manifest)
    bad_manifest = dict(manifest, sha256="0" * 64)
    with pytest.raises(ValueError):
        ota.validate_app_image(valid, manifest=bad_manifest)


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
