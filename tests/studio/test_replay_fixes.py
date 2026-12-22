"""Regression tests: semantic keep-alive, payload fields, mid-replay
connect alignment, and display rotation API/mapping."""
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from host.lib.device_manager import DeviceManager
from host.studio.replay import ReplayEngine, preset_sessions, semantic_payload

ROOT = Path(__file__).resolve().parents[2]


class FakeManager:
    def __init__(self, connected=True):
        self.connected = connected
        self.brightness_calls = 0
        self.calibrate_calls = 0
        self.semantic = []
        self.frames = 0

    def _require(self):
        if not self.connected:
            raise RuntimeError("not connected")

    def emit_event(self, event, data):
        pass

    def get_snapshot(self):
        return {"state": "mock" if self.connected else "disconnected"}

    def set_brightness(self, percent):
        self._require()
        self.brightness_calls += 1

    def calibrate(self, gamma10, gain, deghost):
        self._require()
        self.calibrate_calls += 1

    def send_charge_state(self, **kwargs):
        self._require()
        self.semantic.append(kwargs)

    def send_frame(self, frame, keep_alive=True):
        self._require()
        self.frames += 1

    def off(self):
        self._require()


def _wait_for(pred, timeout=4.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.05)
    return pred()


# ---- payload fields ----

def test_semantic_payload_real_fields():
    sessions = {s["id"]: s for s in preset_sessions()}
    valley = sessions["valley-wait"]
    payload = semantic_payload(
        valley, {"state": "waiting", "soc": 41.0, "power_kw": 0.0}, 1000.0)
    assert payload["target_soc"] == 85          # session target, not hardcoded 90
    assert payload["flags"] & 1                 # night session
    assert 0 < payload["eta_min"] < 0xFFFF      # minutes to charge start

    fault = sessions["mid-fault"]
    payload = semantic_payload(
        fault,
        {"state": "fault", "soc": 55.0, "power_kw": 0.0,
         "fault_code": "E_CONNECTOR_TEMP"},
        5000.0)
    assert payload["fault_level"] == 2
    assert payload["fault_code"] == 0x0101      # stable numeric mapping
    assert payload["flags"] == 0                # not a night session

    typical = sessions["typical-night"]
    payload = semantic_payload(
        typical, {"state": "charging", "soc": 56.0, "power_kw": 6.86}, 7200.0)
    assert payload["target_soc"] == 90
    assert payload["flags"] & 1
    assert 0 < payload["eta_min"] < 0xFFFF      # minutes to complete


# ---- keep-alive ----

def test_paused_semantic_keepalive_and_disconnect():
    mgr = FakeManager(connected=True)
    engine = ReplayEngine(mgr)
    try:
        engine.start("typical-night", speed=1000)
        engine.pause()
        sent = len(mgr.semantic)
        assert sent >= 1
        # Paused: semantics refresh every 2 s (firmware stale at 10 s).
        assert _wait_for(lambda: len(mgr.semantic) > sent, timeout=3.5)
        # Disconnected: no further semantic sends.
        mgr.connected = False
        time.sleep(0.2)
        sent = len(mgr.semantic)
        time.sleep(2.4)
        assert len(mgr.semantic) == sent
    finally:
        engine.close()


# ---- mid-replay connect alignment ----

def test_mid_replay_connect_aligns():
    mgr = FakeManager(connected=False)
    engine = ReplayEngine(mgr)
    try:
        engine.start("typical-night", speed=1000)
        engine.pause()
        assert mgr.brightness_calls == 0
        mgr.connected = True  # board connects while paused
        assert _wait_for(lambda: mgr.brightness_calls >= 1
                         and mgr.calibrate_calls >= 1
                         and len(mgr.semantic) >= 1, timeout=3.5)
        assert engine.snapshot()["transport"] == "semantic"
    finally:
        engine.close()


def test_disconnect_reconnect_realigns():
    mgr = FakeManager(connected=True)
    engine = ReplayEngine(mgr)
    try:
        engine.start("typical-night", speed=1000)
        assert mgr.brightness_calls >= 1
        mgr.connected = False
        # Next 1 Hz semantic send fails and clears the aligned flag.
        time.sleep(1.4)
        mgr.connected = True
        before = mgr.brightness_calls
        assert _wait_for(lambda: mgr.brightness_calls > before, timeout=3.5)
    finally:
        engine.close()


# ---- rotation ----

def test_rotation_api_on_mock():
    mgr = DeviceManager()
    try:
        mgr.connect("mock")
        snap = mgr.send_rotation(1)
        assert snap["rotation"] == 1
        with pytest.raises(Exception):
            mgr.send_rotation(4)
    finally:
        mgr.close()


def test_rotation_mapping_four_directions(tmp_path):
    cc = shutil.which("cc")
    if cc is None:
        pytest.skip("host C compiler (cc) not available")
    harness = tmp_path / "rot.c"
    binary = tmp_path / "rot"
    harness.write_text(r"""
#include <assert.h>
#include <string.h>
#include "rotate.h"
int main(void) {
    Frame src, dst;
    memset(&src, 0, sizeof src);
    src.rgb[0][0][0] = 10;  /* top-left */
    src.rgb[0][7][0] = 20;  /* top-right */
    src.rgb[7][7][0] = 30;  /* bottom-right */
    src.rgb[7][0][0] = 40;  /* bottom-left */
    rotate_frame(&src, &dst, 1); /* 90 CW: TL -> TR */
    assert(dst.rgb[0][7][0] == 10 && dst.rgb[7][7][0] == 20);
    assert(dst.rgb[7][0][0] == 30 && dst.rgb[0][0][0] == 40);
    rotate_frame(&src, &dst, 2); /* 180: TL -> BR */
    assert(dst.rgb[7][7][0] == 10 && dst.rgb[0][0][0] == 30);
    rotate_frame(&src, &dst, 3); /* 270 CW: TL -> BL */
    assert(dst.rgb[7][0][0] == 10 && dst.rgb[0][0][0] == 20);
    /* Four quarter turns return to the original frame. */
    Frame a = src, b;
    for (int i = 0; i < 4; i++) { rotate_frame(&a, &b, 1); a = b; }
    assert(memcmp(&a, &src, sizeof src) == 0);
    return 0;
}
""", encoding="utf-8")
    subprocess.run(
        [cc, "-std=c11", "-Wall", "-Wextra", "-Werror",
         f"-I{ROOT / 'shared'}",
         f"-I{ROOT / 'firmware' / 'services' / 'scheduler'}",
         str(harness), "-o", str(binary)],
        check=True)
    subprocess.run([str(binary)], check=True)
