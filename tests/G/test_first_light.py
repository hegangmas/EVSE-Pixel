from hashlib import sha256
from pathlib import Path
import struct
import pytest
from host.bench import pixel
from tools.flash import dfu


def test_patterns():
    assert pixel.parse(["--port", "mock", "profile"]).profile == "warm-white-v1"
    for name, count in zip(pixel.TESTS, (4, 4, 192, 16, 2, 5)):
        frames = list(pixel.steps(name, "raw", 64))
        assert len(frames) == count and all(len(f[3]) == 192 for f in frames)
        if name == "single":
            assert frames[-1][3] == bytes(189)+pixel.WHITE
        if name == "waterfall":
            assert frames[63][3] == pixel.RGB["red"]*64
            assert frames[64][3] == pixel.RGB["green"]+bytes(189)
    assert [f[1] for f in frames] == list("ABCDE")
    with pytest.raises(SystemExit):
        pixel.parse(["--port", "mock", "matrix", "--duration", "nan"])


def test_interrupted():
    class Fake:
        command = [].append

        def request(self, op, data):
            raise TimeoutError

    log = Fake.command.__self__
    with pytest.raises(TimeoutError):
        pixel.execute(Fake(), pixel.parse(["--port", "mock", "profile"]))
    assert "tune 10 100 45 30 1" in log
    assert log[-3:] == ["off", "light 5", "tune 10 100 100 100 1"]


@pytest.mark.parametrize("case", ["pass", "multiple", "changed", "wrong", "short",
                                  "nonblank", "corrupt", "overwrite", "option"])
def test_dfu(tmp_path, monkeypatch, case):
    img = tmp_path/"bench.bin"
    data = struct.pack("<II", 0x20018000, 0x08000201)+bytes(700)
    img.write_bytes(data)
    lists, writes = [], []

    def mock(*args):
        if args == ("-l",):
            lists.append(1)
            line = ('Found DFU: [28e9:0189] path="1-2", alt=0, '
                    'name="@Internal Flash  /0x08000000/512*002Kg", serial="ABC"\n')
            if case == "multiple":
                return line*2
            if case == "option":
                return line.replace("alt=0", "alt=1")
            if case == "wrong" or (case == "changed" and len(lists) == 2):
                return line.replace("ABC", "XYZ")
            return line
        assert args[:9] == ("-d", dfu.VID, "-p", "1-2", "-S", "ABC", "-a", "0", "-s")
        if args[-2] == "-D":
            assert args[9] == "0x08000000"
            writes.append(Path(args[-1]).read_bytes())
        else:
            content = bytes(2048) if case in ("nonblank", "overwrite") else b"\xff"*2048
            if writes:
                content = bytes(len(data)) if case == "corrupt" else data
            Path(args[-1]).write_bytes(content[:1] if case == "short" else content)

    monkeypatch.setattr(dfu, "run", mock)
    args = (img, sha256(data).hexdigest(), "1-2", "ABC", tmp_path/"logs")
    if case in ("pass", "overwrite"):
        dfu.flash(*args, overwrite=case == "overwrite", legacy=True)
    else:
        with pytest.raises((ValueError, IOError)):
            dfu.flash(*args, legacy=True)
    assert writes == ([data] if case in ("pass", "overwrite", "corrupt") else [])


def test_image():
    for image in (bytes(256*1024+1), bytes(1024), bytes(8)):
        with pytest.raises(ValueError):
            dfu.validate(image, sha256(image).hexdigest())
    # Single app linked at 0x08004000 must be rejected by base DFU validator.
    single_app = struct.pack("<II", 0x20018000, 0x08004249)+bytes(19168)
    with pytest.raises(ValueError):
        dfu.validate(single_app, sha256(single_app).hexdigest())
    # Bare legacy image rejected in default factory mode, accepted only with legacy=True.
    legacy_app = struct.pack("<II", 0x20018000, 0x08000201)+bytes(700)
    with pytest.raises(ValueError):
        dfu.validate(legacy_app, sha256(legacy_app).hexdigest())
    dfu.validate(legacy_app, sha256(legacy_app).hexdigest(), legacy=True)
    # Valid factory combined image passes default mode.
    boot = struct.pack("<II", 0x20018000, 0x08000165)+bytes(876)
    factory = boot + b"\xff"*(0x4000-len(boot)) + single_app
    dfu.validate(factory, sha256(factory).hexdigest())
    with pytest.raises(ValueError):
        dfu.validate(legacy_app, "wrong", legacy=True)
