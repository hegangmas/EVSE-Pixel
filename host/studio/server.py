"""Zero-dependency local HTTP + SSE server for EVSE-Pixel Studio."""
from __future__ import annotations
import argparse
import base64
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import queue
import sys
import threading
import webbrowser

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from host.lib.device_manager import DeviceManager, list_serial_ports
from host.studio.replay import ReplayEngine
from tools.package_ota import app_info

STATIC_DIR = Path(__file__).resolve().parent / "static"
PRESETS_PATH = ROOT / "host" / "bench" / "white-balance.json"
FIRMWARE_DIR = ROOT / "build" / "arm"


def load_presets() -> dict:
    if PRESETS_PATH.is_file():
        return json.loads(PRESETS_PATH.read_text(encoding="utf-8"))
    return {"recommended": "A", "profiles": {"A": [100, 100, 100]}, "aliases": {}}


def save_preset(name: str, gain: list[int]) -> dict:
    clean = name.strip()
    if not clean or len(clean) > 32:
        raise ValueError("preset name must be 1..32 characters")
    if len(gain) != 3 or not all(0 <= int(g) <= 100 for g in gain):
        raise ValueError("gain must be 3 integers in 0..100")
    cfg = load_presets()
    cfg.setdefault("profiles", {})[clean] = [int(g) for g in gain]
    PRESETS_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return cfg


def list_local_firmwares() -> list[dict]:
    items = []
    if not FIRMWARE_DIR.is_dir():
        return items
    for p in sorted(FIRMWARE_DIR.glob("*.bin")):
        try:
            data = p.read_bytes()
            info = app_info(data)
            items.append({
                "name": p.name,
                "size": info["size"],
                "crc32": info["crc32"],
                "mtime": int(p.stat().st_mtime),
            })
        except ValueError:
            continue
    return items


class StudioServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address, manager: DeviceManager):
        self.manager = manager
        self.replay = ReplayEngine(manager)
        super().__init__(server_address, StudioHandler)


class StudioHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send_json(self, status: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length > 300000:
            raise ValueError("request body too large")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON object expected")
        return data

    def _serve_static(self, rel_path: str):
        if rel_path in ("", "/"):
            rel_path = "/index.html"
        target = (STATIC_DIR / rel_path.lstrip("/")).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        ctype, _ = mimetypes.guess_type(str(target))
        if ctype is None:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/javascript":
            ctype += "; charset=utf-8"
        body = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _serve_sse(self):
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        q = self.server.manager.subscribe()
        try:
            snap = self.server.manager.get_snapshot()
            self._write_sse("connection", snap)
            # Replay keeps playing with the page closed; sync on (re)connect.
            self._write_sse("replay", self.server.replay.snapshot())
            while True:
                try:
                    event, data = q.get(timeout=15.0)
                    self._write_sse(event, data)
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.server.manager.unsubscribe(q)

    def _write_sse(self, event: str, data: dict):
        payload = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
        self.wfile.write(payload)
        self.wfile.flush()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/ports":
            self._send_json(HTTPStatus.OK, {"ports": list_serial_ports()})
            return
        if path == "/api/status":
            self._send_json(HTTPStatus.OK, self.server.manager.get_snapshot())
            return
        if path == "/api/presets":
            self._send_json(HTTPStatus.OK, load_presets())
            return
        if path == "/api/replay/sessions":
            self._send_json(HTTPStatus.OK, {"sessions": self.server.replay.list_sessions()})
            return
        if path == "/api/replay/session":
            from urllib.parse import parse_qs, urlparse
            session_id = parse_qs(urlparse(self.path).query).get("id", [""])[0]
            try:
                self._send_json(HTTPStatus.OK, self.server.replay.get_session_detail(session_id))
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        if path == "/api/replay/status":
            self._send_json(HTTPStatus.OK, self.server.replay.snapshot())
            return
        if path == "/api/firmware":
            self._send_json(HTTPStatus.OK, {"items": list_local_firmwares()})
            return
        if path == "/api/events":
            self._serve_sse()
            return
        self._serve_static(path)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        try:
            body = self._read_json()
            mgr = self.server.manager
            if path == "/api/connect":
                port = str(body.get("port", "")).strip()
                if not port:
                    raise ValueError("port is required")
                auto_reconnect = bool(body.get("auto_reconnect", False))
                snap = mgr.connect(port, auto_reconnect=auto_reconnect)
                self._send_json(HTTPStatus.OK, snap)
                return
            if path == "/api/disconnect":
                self._send_json(HTTPStatus.OK, mgr.disconnect())
                return
            if path == "/api/auto_reconnect":
                self._send_json(HTTPStatus.OK, mgr.set_auto_reconnect(bool(body.get("enabled", False))))
                return
            if path == "/api/state":
                mode = int(body["mode"])
                progress = int(body.get("progress", 0))
                self._send_json(HTTPStatus.OK, mgr.set_state(mode, progress))
                return
            if path == "/api/brightness":
                percent = int(body["percent"])
                self._send_json(HTTPStatus.OK, mgr.set_brightness(percent))
                return
            if path == "/api/frame":
                if "hex" in body:
                    rgb = bytes.fromhex(body["hex"])
                elif "b64" in body:
                    rgb = base64.b64decode(body["b64"])
                elif "rgb" in body and isinstance(body["rgb"], list):
                    rgb = bytes(int(v) & 0xFF for v in body["rgb"])
                else:
                    raise ValueError("expected hex, b64, or rgb list")
                keep_alive = bool(body.get("keep_alive", True))
                self._send_json(HTTPStatus.OK, mgr.send_frame(rgb, keep_alive=keep_alive))
                return
            if path == "/api/rotation":
                rotation = int(body["rotation"])
                if not 0 <= rotation <= 3:
                    raise ValueError("rotation must be 0..3")
                self._send_json(HTTPStatus.OK, mgr.send_rotation(rotation))
                return
            if path == "/api/off":
                self._send_json(HTTPStatus.OK, mgr.off())
                return
            if path == "/api/calibrate":
                gamma10 = int(body["gamma10"])
                gain = [int(v) for v in body["gain"]]
                deghost = int(body.get("deghost", 1))
                self._send_json(HTTPStatus.OK, mgr.calibrate(gamma10, gain, deghost))
                return
            if path == "/api/presets/save":
                name = str(body.get("name", ""))
                gain = [int(v) for v in body["gain"]]
                self._send_json(HTTPStatus.OK, save_preset(name, gain))
                return
            if path.startswith("/api/replay/"):
                replay = self.server.replay
                action = path.rsplit("/", 1)[-1]
                if action == "start":
                    speed = body.get("speed")
                    snap = replay.start(
                        str(body.get("session_id", "")),
                        speed=float(speed) if speed is not None else None,
                        loop=bool(body.get("loop", False)),
                    )
                elif action == "pause":
                    snap = replay.pause()
                elif action == "resume":
                    snap = replay.resume()
                elif action == "stop":
                    snap = replay.stop()
                elif action == "seek":
                    snap = replay.seek(float(body["position_s"]))
                elif action == "speed":
                    speed = body.get("speed")
                    snap = replay.set_speed(float(speed) if speed is not None else None)
                elif action == "loop":
                    snap = replay.set_loop(bool(body.get("loop", False)))
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown endpoint: {path}"})
                    return
                self._send_json(HTTPStatus.OK, snap)
                return
            if path == "/api/scan":
                self._send_json(HTTPStatus.OK, mgr.scan())
                return
            if path == "/api/ota":
                if "name" in body:
                    fname = Path(str(body["name"])).name
                    target = (FIRMWARE_DIR / fname).resolve()
                    if not str(target).startswith(str(FIRMWARE_DIR.resolve())) or not target.is_file():
                        raise ValueError(f"firmware not found: {fname}")
                    data = target.read_bytes()
                    manifest = app_info(data)
                    res = mgr.ota_flash(data, manifest=manifest, label=fname)
                elif "b64" in body:
                    data = base64.b64decode(body["b64"])
                    manifest = body.get("manifest")
                    label = str(body.get("label", "uploaded.bin"))
                    res = mgr.ota_flash(data, manifest=manifest, label=label)
                else:
                    raise ValueError("expected firmware name or b64 payload")
                self._send_json(HTTPStatus.OK, res)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown endpoint: {path}"})
        except (KeyError, ValueError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except RuntimeError as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
        except (OSError, TimeoutError) as exc:
            self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(exc)})


def create_server(host: str = "127.0.0.1", port: int = 8765):
    manager = DeviceManager()
    httpd = StudioServer((host, port), manager)
    return httpd, manager


def main(argv=None):
    p = argparse.ArgumentParser(description="EVSE-Pixel Studio local web console")
    p.add_argument("--port", type=int, default=8765, help="Local TCP port (default: 8765)")
    p.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    args = p.parse_args(argv)

    httpd, manager = create_server("127.0.0.1", args.port)
    actual_port = httpd.server_address[1]
    url = f"http://127.0.0.1:{actual_port}"
    print(f"EVSE-Pixel Studio running at {url} (Ctrl+C to quit)", flush=True)
    if not args.no_browser:
        threading.Timer(0.35, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...", flush=True)
    finally:
        httpd.replay.close()
        httpd.server_close()
        manager.close()


if __name__ == "__main__":
    main()
