"""Offline tests for charging-session replay (phase 1, synthetic curves)."""
import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from host.studio.replay import (
    default_speed,
    generate_session,
    interpolate,
    preset_sessions,
    render_frame,
    session_duration,
    validate_session,
)
from host.studio.server import create_server


@pytest.fixture
def studio_url():
    httpd, manager = create_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        httpd.replay.close()
        httpd.shutdown()
        httpd.server_close()
        manager.close()
        thread.join(timeout=2.0)


def _req(url, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def _sample(state, soc=50.0, power=0.0):
    return {"t_s": 0.0, "state": state, "soc": soc,
            "power_kw": power, "energy_kwh": 0.0}


# ---- generator ----

def test_preset_sessions_shape():
    sessions = {s["id"]: s for s in preset_sessions()}
    assert set(sessions) == {"typical-night", "valley-wait", "mid-fault"}

    typical = sessions["typical-night"]
    assert typical["samples"][0]["soc"] == 32.0
    assert typical["samples"][-1]["soc"] == 90.0
    assert typical["samples"][-1]["state"] == "complete"
    hours = session_duration(typical) / 3600.0
    assert 5.0 < hours < 6.5
    types = [e["type"] for e in typical["events"]]
    assert types == ["plug_in", "charge_start", "taper_start", "charge_complete"]
    # SOC and energy are monotonic non-decreasing.
    socs = [s["soc"] for s in typical["samples"]]
    energies = [s["energy_kwh"] for s in typical["samples"]]
    assert socs == sorted(socs) and energies == sorted(energies)
    # Taper: power near the end of charging is well below the flat section.
    charging = [s for s in typical["samples"] if s["state"] == "charging"]
    assert max(s["power_kw"] for s in charging) > 6.5
    assert charging[-1]["power_kw"] < 3.0

    valley = sessions["valley-wait"]
    waiting = [s for s in valley["samples"] if s["state"] == "waiting"]
    # Last waiting sample is one step before charge_start replaces it.
    assert waiting and waiting[-1]["t_s"] - waiting[0]["t_s"] >= 3 * 3600 - 300
    assert all(s["power_kw"] == 0.0 for s in waiting)

    fault = sessions["mid-fault"]
    assert fault["samples"][-1]["state"] == "fault"
    fault_events = [e for e in fault["events"] if e["type"] == "fault"]
    assert len(fault_events) == 1 and fault_events[0]["fault_code"]
    charge_start = next(e["t_s"] for e in fault["events"]
                        if e["type"] == "charge_start")
    assert abs(fault_events[0]["t_s"] - charge_start - 3600) <= 60


def test_generate_session_validation():
    with pytest.raises(ValueError):
        generate_session("bad", start_soc=90.0, target_soc=80.0)
    with pytest.raises(ValueError):
        validate_session({"samples": [{"t_s": 0, "state": "bogus", "soc": 1,
                                        "power_kw": 0, "energy_kwh": 0}]})


def test_default_speed_is_about_sixty_seconds():
    for session in preset_sessions():
        speed = default_speed(session)
        assert abs(session_duration(session) / speed - 60.0) < 0.01


# ---- interpolation ----

def test_interpolate_lerps_and_steps_state():
    session = generate_session("t", start_soc=20.0, target_soc=80.0)
    first, last = session["samples"][0], session["samples"][-1]
    assert interpolate(session, -100)["soc"] == first["soc"]
    assert interpolate(session, 10 ** 9)["state"] == "complete"
    mid_t = session_duration(session) / 2
    mid = interpolate(session, mid_t)
    assert first["soc"] < mid["soc"] < last["soc"]
    # Just before charge_start the state is still plugged/waiting.
    start_t = next(e["t_s"] for e in session["events"]
                   if e["type"] == "charge_start")
    assert interpolate(session, start_t - 1)["state"] in ("plugged", "waiting")
    assert interpolate(session, start_t)["state"] == "charging"


# ---- rendering ----

def test_render_unplugged_is_black_and_soc_height():
    assert render_frame(_sample("unplugged", soc=80), 0.0) == bytes(192)
    assert render_frame(_sample("charging", soc=0, power=7), 0.0) == bytes(192)

    def lit_rows(frame):
        return {y for y in range(8)
                if any(frame[(y * 8 + x) * 3 + c] for x in range(8) for c in range(3))}

    half = render_frame(_sample("charging", soc=50, power=7), 0.0)
    assert lit_rows(half) == {4, 5, 6, 7}  # bottom half
    full = render_frame(_sample("charging", soc=100, power=7), 0.0)
    assert lit_rows(full) == set(range(8))
    # Sub-row: 56.25% = 4.5 rows, the partial row is dimmer than full rows.
    partial = render_frame(_sample("charging", soc=56.25, power=0), 0.0)
    row3 = max(partial[(3 * 8 + x) * 3 + 1] for x in range(8))
    row7 = max(partial[(7 * 8 + x) * 3 + 1] for x in range(8))
    assert 0 < row3 < row7


def test_render_power_controls_flow_speed():
    sample = _sample("charging", soc=60, power=7.0)
    a = render_frame(sample, 0.0, charger_kw=7.0)
    b = render_frame(sample, 0.6, charger_kw=7.0)  # quarter period later
    assert a != b
    still = _sample("charging", soc=60, power=0.0)
    assert render_frame(still, 0.0) == render_frame(still, 5.0)
    # Explicit integrated flow_phase decouples wave position from anim_t.
    p1 = render_frame(sample, 10.0, charger_kw=7.0, flow_phase=0.25)
    p2 = render_frame(sample, 99.0, charger_kw=7.0, flow_phase=0.25)
    assert p1 == p2


def test_render_state_colours_and_brightness_caps():
    def dominant(frame):
        totals = [sum(frame[i::3]) for i in range(3)]
        return totals.index(max(totals)), max(frame)

    plugged = render_frame(_sample("plugged", soc=40), 1.5)  # breath peak
    assert dominant(plugged)[0] == 0  # amber: red dominant
    waiting = render_frame(_sample("waiting", soc=40), 2.5)
    assert dominant(waiting)[0] == 2  # blue dominant
    fault = render_frame(_sample("fault", soc=40), 0.8)  # breath peak
    assert dominant(fault)[0] == 0
    assert dominant(fault)[1] > dominant(plugged)[1]

    # Complete: celebration is bright, steady warm white is capped low.
    celebrate = render_frame(_sample("complete", soc=90), 0.0, state_age_s=0.5)
    steady = render_frame(_sample("complete", soc=90), 0.0, state_age_s=999.0)
    assert max(celebrate) > max(steady)
    assert max(steady) <= 100  # WARM_WHITE_CAP keeps high-duty state cool
    # Warm white: R > G > B on the brightest pixel.
    idx = max(range(64), key=lambda i: sum(steady[i * 3:i * 3 + 3]))
    r, g, b = steady[idx * 3:idx * 3 + 3]
    assert r > g > b > 0


# ---- API ----

def test_replay_api_lifecycle(studio_url):
    code, data = _req(f"{studio_url}/api/replay/sessions")
    assert code == 200 and len(data["sessions"]) == 3
    typical = next(s for s in data["sessions"] if s["id"] == "typical-night")
    assert abs(typical["duration_s"] / typical["default_speed"] - 60.0) < 1.0

    code, detail = _req(f"{studio_url}/api/replay/session?id=typical-night")
    assert code == 200 and detail["samples"] and detail["events"]
    code, _ = _req(f"{studio_url}/api/replay/session?id=nope")
    assert code == 400

    # Preview-only without a connected device: start must not fail.
    code, snap = _req(f"{studio_url}/api/replay/start",
                      {"session_id": "typical-night"})
    assert code == 200 and snap["playing"] and snap["active"]
    assert abs(snap["duration_s"] / snap["speed"] - 60.0) < 1.0

    time.sleep(0.35)
    code, snap = _req(f"{studio_url}/api/replay/status")
    assert code == 200 and snap["position_s"] > 50  # ~366x for 0.35 s
    assert snap["frame_hex"] and len(snap["frame_hex"]) == 384

    code, snap = _req(f"{studio_url}/api/replay/pause", {})
    assert code == 200 and not snap["playing"]
    paused_at = snap["position_s"]
    time.sleep(0.25)
    code, snap = _req(f"{studio_url}/api/replay/status")
    assert snap["position_s"] == paused_at

    # Seek into charging and check semantics sync.
    code, snap = _req(f"{studio_url}/api/replay/seek", {"position_s": 7200})
    assert code == 200 and snap["state"] == "charging" and snap["soc"] > 32

    code, snap = _req(f"{studio_url}/api/replay/speed", {"speed": 1000})
    assert code == 200 and snap["speed"] == 1000
    code, _ = _req(f"{studio_url}/api/replay/speed", {"speed": -5})
    assert code == 400

    code, snap = _req(f"{studio_url}/api/replay/loop", {"loop": True})
    assert code == 200 and snap["loop"] is True

    code, snap = _req(f"{studio_url}/api/replay/resume", {})
    assert code == 200 and snap["playing"]

    code, snap = _req(f"{studio_url}/api/replay/stop", {})
    assert code == 200 and not snap["playing"] and snap["position_s"] == 0


def test_replay_with_mock_device(studio_url):
    code, snap = _req(f"{studio_url}/api/connect", {"port": "mock"})
    assert code == 200 and snap["state"] == "mock"
    code, snap = _req(f"{studio_url}/api/replay/start",
                      {"session_id": "mid-fault", "speed": 1000})
    assert code == 200 and snap["playing"]
    # Seek to the fault segment; frame must be red-dominant.
    code, detail = _req(f"{studio_url}/api/replay/session?id=mid-fault")
    fault_t = next(e["t_s"] for e in detail["events"] if e["type"] == "fault")
    _req(f"{studio_url}/api/replay/pause", {})
    code, snap = _req(f"{studio_url}/api/replay/seek",
                      {"position_s": fault_t + 60})
    assert code == 200 and snap["state"] == "fault" and snap["fault_code"]
    frame = bytes.fromhex(snap["frame_hex"])
    assert sum(frame[0::3]) > sum(frame[1::3])
    # Device is in semantic 0x15 mode (mode 6) when supported by firmware.
    assert snap["transport"] == "semantic"
    code, status = _req(f"{studio_url}/api/status")
    assert code == 200 and status["mode"] == 6
    _req(f"{studio_url}/api/replay/stop", {})
    _req(f"{studio_url}/api/disconnect", {})


def test_complete_replay_settles_to_warm_white(studio_url):
    code, snap = _req(f"{studio_url}/api/replay/start",
                      {"session_id": "typical-night", "speed": 1000})
    assert code == 200
    code, detail = _req(f"{studio_url}/api/replay/session?id=typical-night")
    assert code == 200
    complete_t = next(e["t_s"] for e in detail["events"]
                      if e["type"] == "charge_complete")
    # Tail must exceed 3 s even at default (~60 s) speed.
    assert (detail["duration_s"] - complete_t) / detail["default_speed"] > 3.0
    # Seek just before the end and let it finish while celebrating.
    _req(f"{studio_url}/api/replay/seek", {"position_s": detail["duration_s"] - 100})
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        _, snap = _req(f"{studio_url}/api/replay/status")
        if snap["finished"]:
            break
        time.sleep(0.05)
    assert snap["finished"] and snap["state"] == "complete"
    steady = render_frame(_sample("complete", soc=snap["soc"]), 0.0, state_age_s=999.0)
    frame = bytes.fromhex(snap["frame_hex"])
    assert max(frame) == max(steady)
