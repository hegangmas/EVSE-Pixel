import os
import sys
import json
from pathlib import Path
import subprocess
import tty
import time
import select
import pytest
from host.bench.tune import Bench, decode_map
from shared.wire import encode


def test_virtual_serial(tmp_path):
    exe = tmp_path / "peer"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Ishared",
                    "tests/app_ota/peer.c", "firmware/services/protocol/protocol_v1.c",
                    "firmware/effects/registry.c",
                    "firmware/services/scheduler/app.c", "firmware/graphics/frame.c",
                    "-o", str(exe)], check=True)
    master, slave = os.openpty()
    tty.setraw(slave)
    peer = subprocess.Popen([exe], stdin=master, stdout=master, stderr=subprocess.PIPE)
    try:
        assert select.select([peer.stderr], [], [], 5)[0] and peer.stderr.read(1)==b"R"
        link = Bench(slave)
        broken = bytearray(encode(1,99))
        broken[-1] ^= 1
        os.write(slave, b"xx"+broken)
        assert link.request(1) == b""
        assert link.command("light 10")["ok"]
        assert link.command("pattern 2")["ok"]
        assert link.command("tune 22 80 100 90 0")["ok"]
        with pytest.raises(ValueError, match="device error 2"):
            link.command("tune 31 100 100 100 0")
        assert link.request(16,bytes(range(192))) == b""
        time.sleep(0.06)
        assert link.command("status")["submitted"] > 0
        assert link.command("scan") == {"state":"done","open":["D1.R"],"short":["D64.B"]}
        assert link.command("off")["ok"]
        cli = [sys.executable, "-m", "host.bench.pixel", "--port", os.ttyname(slave)]
        assert json.loads(subprocess.check_output(cli+["info"]))["protocol"] == 1
        out = subprocess.check_output(cli+["profile", "--duration", "0.03"])
        assert json.loads(out.splitlines()[-1])["delta"]["errors"] == 0
    finally:
        peer.terminate()
        peer.wait(timeout=3)
        os.close(master)
        os.close(slave)


def test_channel_order():
    rows = Path("shared/pixel_map.inc").read_text()
    for index, address in enumerate(int(x) for x in rows.split(",") if x.strip()):
        bits = bytearray(49)
        bits[0] = 2
        bits[1 + address//8] = 1 << (address%8)
        assert decode_map(bits)["open"] == [f"D{index//3+1}.{'RGB'[index%3]}"]
