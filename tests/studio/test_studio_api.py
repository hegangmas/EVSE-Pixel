"""Offline API and MockDevice tests for EVSE-Pixel Studio."""
import json
import threading
import time
import urllib.error
import urllib.request

import pytest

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
        httpd.shutdown()
        httpd.server_close()
        manager.close()
        thread.join(timeout=2.0)


def _req(url: str, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_static_pages_served(studio_url):
    with urllib.request.urlopen(f"{studio_url}/", timeout=2.0) as resp:
        assert resp.status == 200
        html = resp.read().decode("utf-8")
        assert "EVSE-Pixel Studio" in html
    with urllib.request.urlopen(f"{studio_url}/style.css", timeout=2.0) as resp:
        assert resp.status == 200
        assert "#f8f4ec" in resp.read().decode("utf-8")


def test_mock_device_lifecycle_and_controls(studio_url):
    code, ports = _req(f"{studio_url}/api/ports")
    assert code == 200
    assert any(p["port"] == "mock" for p in ports["ports"])

    # Unconnected control requests must fail cleanly with 409 Conflict
    code, err = _req(f"{studio_url}/api/brightness", {"percent": 20})
    assert code == 409 and "not connected" in err["error"]

    # Connect to MockDevice
    code, snap = _req(f"{studio_url}/api/connect", {"port": "mock"})
    assert code == 200
    assert snap["state"] == "mock"
    assert snap["port"] == "mock"

    # Set brightness & state
    code, snap = _req(f"{studio_url}/api/brightness", {"percent": 75})
    assert code == 200 and snap["brightness"] == 75

    code, snap = _req(f"{studio_url}/api/state", {"mode": 3, "progress": 42})
    assert code == 200 and snap["mode"] == 3 and snap["progress"] == 42

    # Invalid arguments rejected with 400
    code, _ = _req(f"{studio_url}/api/brightness", {"percent": 150})
    assert code == 400
    code, _ = _req(f"{studio_url}/api/frame", {"hex": "0011"})
    assert code == 400

    # Push 192B frame with keep-alive and verify it stays in streaming mode past 500ms timeout
    frame_hex = ("ff8833" * 64)
    code, res = _req(f"{studio_url}/api/frame", {"hex": frame_hex, "keep_alive": True})
    assert code == 200 and res["ok"] and res["streaming"]

    time.sleep(0.65)
    code, snap = _req(f"{studio_url}/api/status")
    assert code == 200 and snap["streaming"] and snap["telemetry"]["submitted"] > 0

    # Off exits streaming and zeroes firmware brightness; subsequent state/frame must restore brightness
    code, snap = _req(f"{studio_url}/api/off", {})
    assert code == 200 and snap["mode"] == 0 and not snap["streaming"]

    code, snap = _req(f"{studio_url}/api/state", {"mode": 1, "progress": 0})
    assert code == 200 and snap["mode"] == 1 and snap["brightness"] == 75

    code, snap = _req(f"{studio_url}/api/state", {"mode": 0, "progress": 0})
    assert code == 200 and snap["mode"] == 0

    code, res = _req(f"{studio_url}/api/frame", {"hex": frame_hex, "keep_alive": True})
    assert code == 200 and res["ok"] and res["streaming"]

    # Disconnect releases state
    code, snap = _req(f"{studio_url}/api/disconnect", {})
    assert code == 200 and snap["state"] == "disconnected"


def test_phase2_calibrate_scan_and_mock_ota(studio_url):
    code, presets = _req(f"{studio_url}/api/presets")
    assert code == 200 and "profiles" in presets and "E" in presets["profiles"]

    code, snap = _req(f"{studio_url}/api/connect", {"port": "mock"})
    assert code == 200 and snap["state"] == "mock"

    # Calibrate valid & invalid
    code, snap = _req(f"{studio_url}/api/calibrate", {"gamma10": 24, "gain": [100, 60, 40], "deghost": 1})
    assert code == 200 and snap["calibration"] == {"gamma10": 24, "gain": [100, 60, 40], "deghost": 1}

    code, _ = _req(f"{studio_url}/api/calibrate", {"gamma10": 35, "gain": [100, 100, 100], "deghost": 1})
    assert code == 400

    # Open/short scan
    code, scan = _req(f"{studio_url}/api/scan", {})
    assert code == 200 and scan == {"state": "done", "open": [], "short": []}

    # Local firmware listing + Mock OTA
    code, fw = _req(f"{studio_url}/api/firmware")
    assert code == 200 and isinstance(fw["items"], list)
    if fw["items"]:
        first_name = fw["items"][0]["name"]
        code, ota_res = _req(f"{studio_url}/api/ota", {"name": first_name})
        assert code == 200 and ota_res["ok"] and ota_res["mock"] is True

    code, _ = _req(f"{studio_url}/api/ota", {"name": "nonexistent.bin"})
    assert code == 400

    _req(f"{studio_url}/api/disconnect", {})
