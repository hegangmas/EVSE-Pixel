"""Golden-frame parity test: firmware flow.c vs Studio replay.render_frame().

Compiles firmware/effects/flow.c and fx_util.c with host cc and compares
all 192 RGB channels against host.studio.replay.render_frame at semantically
equivalent points (firmware uses a compressed 70 s loop; replay uses real
session time).

Measured channel diffs (0..255 scale) are printed when run with `-s` and
checked against MAX_DIFF_LIMIT = 8 (expected small delta from fx_wave_i8
smooth-triangle approximation of sin and fixed-point Q8 rounding).
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from host.studio.replay import (
    REPLAY_BRIGHTNESS,
    REPLAY_CALIBRATION,
    render_frame,
)
from host.studio.server import create_server

ROOT = Path(__file__).resolve().parents[2]
MAX_DIFF_LIMIT = 8

_HARNESS_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include "flow.h"

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    uint32_t ms = (uint32_t)strtoul(argv[1], NULL, 10);
    Frame f;
    flow_render(&f, ms);
    fwrite(f.rgb, 1, 192, stdout);
    return 0;
}
"""


@pytest.fixture(scope="module")
def flow_bin(tmp_path_factory):
    cc = shutil.which("cc")
    if cc is None:
        pytest.skip("host C compiler (cc) not available")
    out_dir = tmp_path_factory.mktemp("flow_golden")
    harness = out_dir / "harness.c"
    binary = out_dir / "flow_golden"
    harness.write_text(_HARNESS_C, encoding="utf-8")
    subprocess.run(
        [
            cc,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{ROOT / 'shared'}",
            f"-I{ROOT / 'firmware' / 'effects'}",
            str(ROOT / "firmware" / "effects" / "flow.c"),
            str(ROOT / "firmware" / "effects" / "fx_util.c"),
            str(harness),
            "-o",
            str(binary),
        ],
        check=True,
    )
    return binary


def _fw_frame(flow_bin: Path, elapsed_ms: int) -> bytes:
    proc = subprocess.run(
        [str(flow_bin), str(elapsed_ms)],
        check=True,
        capture_output=True,
    )
    assert len(proc.stdout) == 192
    return proc.stdout


def _diff_stats(a: bytes, b: bytes) -> tuple[int, float]:
    diffs = [abs(x - y) for x, y in zip(a, b)]
    return max(diffs), sum(diffs) / len(diffs)


def _fw_charging_phase(t_ms: int) -> float:
    """Exact sub-step phase (in cycles) matching firmware flow.c integer integral."""
    t_plug_end = 2000
    t_flat_end = 41000
    t_trickle_end = 57000
    rated_period_ms = 2400
    p_full_q8 = 251
    p_min_q8 = 56
    if t_ms < t_flat_end:
        dt = t_ms - t_plug_end
        return ((dt * p_full_q8 * 256) // rated_period_ms) / 65536.0
    flat_end_ph_q8 = ((t_flat_end - t_plug_end) * p_full_q8 * 256) // rated_period_ms
    dt = t_ms - t_flat_end
    span = t_trickle_end - t_flat_end
    u_q10 = (dt * 1024) // span
    avg_p_q8 = p_full_q8 - (((p_full_q8 - p_min_q8) * u_q10) >> 11)
    return (flat_end_ph_q8 + (dt * avg_p_q8 * 256) // rated_period_ms) / 65536.0


def _fw_soc(t_ms: int) -> float:
    if t_ms < 2000:
        return 32.0
    if t_ms < 41000:
        return (((32 * 256) + ((t_ms - 2000) * (48 * 256)) // 39000)) / 256.0
    if t_ms < 57000:
        dt = t_ms - 41000
        span = 16000
        u_q10 = (dt * 1024) // span
        avg_p_q8 = 251 - (((251 - 56) * u_q10) >> 11)
        soc_q8 = (80 * 256) + (((dt * (10 * 256)) // span) * avg_p_q8) // 154
        return min(90.0, soc_q8 / 256.0)
    return 90.0


@pytest.mark.parametrize(
    "name,t_ms,state,power_kw,anim_t,state_age_s,use_flow_phase",
    [
        ("plugged", 1500, "plugged", 0.0, 1.5, 1.5, False),
        ("charging_mid", 21500, "charging", 6.86, 0.0, 19.5, True),
        ("trickle", 49000, "charging", 3.5, 0.0, 47.0, True),
        ("celebrate", 58000, "complete", 0.0, 0.0, 1.0, False),
        ("steady_warm", 65000, "complete", 0.0, 0.0, 999.0, False),
    ],
)
def test_flow_c_matches_replay_render_frame(
    flow_bin: Path,
    name: str,
    t_ms: int,
    state: str,
    power_kw: float,
    anim_t: float,
    state_age_s: float,
    use_flow_phase: bool,
):
    soc = _fw_soc(t_ms)
    sample = {
        "t_s": 0.0,
        "state": state,
        "soc": soc,
        "power_kw": power_kw,
        "energy_kwh": 0.0,
    }
    phase = _fw_charging_phase(t_ms) if use_flow_phase else None
    fw = _fw_frame(flow_bin, t_ms)
    py = render_frame(
        sample,
        anim_t=anim_t,
        charger_kw=7.0,
        state_age_s=state_age_s,
        flow_phase=phase,
    )
    max_diff, mean_diff = _diff_stats(fw, py)
    print(f"\n[golden:{name}] t={t_ms}ms soc={soc:.2f}% max_diff={max_diff} mean_diff={mean_diff:.3f}")
    assert max_diff <= MAX_DIFF_LIMIT, (
        f"{name}: max channel diff {max_diff} > {MAX_DIFF_LIMIT} (mean={mean_diff:.3f})"
    )


def test_replay_start_applies_firmware_profile_on_mock():
    import threading
    import json
    import urllib.request

    httpd, manager = create_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"

        def post(path, body):
            req = urllib.request.Request(
                base + path,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                return json.loads(resp.read().decode("utf-8"))

        post("/api/connect", {"port": "mock"})
        # Default mock brightness is 50 and calibration is (22, [100,100,100], 1).
        snap = post("/api/replay/start", {"session_id": "typical-night"})
        assert snap["playing"] is True
        with urllib.request.urlopen(base + "/api/status", timeout=2.0) as resp:
            status = json.loads(resp.read().decode("utf-8"))
        assert status["brightness"] == REPLAY_BRIGHTNESS
        assert status["calibration"] == {
            "gamma10": REPLAY_CALIBRATION[0],
            "gain": list(REPLAY_CALIBRATION[1]),
            "deghost": REPLAY_CALIBRATION[2],
        }
        post("/api/replay/stop", {})
        post("/api/disconnect", {})
    finally:
        httpd.replay.close()
        httpd.shutdown()
        httpd.server_close()
        manager.close()
        thread.join(timeout=2.0)
