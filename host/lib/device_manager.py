"""Single-worker USB CDC v1 device manager with MockDevice and SSE pub/sub."""
from __future__ import annotations
from concurrent.futures import Future
import glob
import os
import queue
import struct
import sys
import threading
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from host.lib.serial_v1 import Bench, raw_serial
from tools.ota import APP_BASE, APP_MAX_SIZE, CHUNK_SIZE, validate_app_image
from tools.package_ota import app_info


def list_serial_ports():
    """Return available /dev/cu.usbmodem* ports with optional USB serial metadata on macOS."""
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    result = []
    for p in ports:
        label = os.path.basename(p)
        result.append({"port": p, "label": label, "kind": "usb"})
    result.append({"port": "mock", "label": "离线模拟器 (MockDevice)", "kind": "mock"})
    return result


class MockDevice:
    """Offline EVSE-Pixel simulator implementing core v1 commands."""

    def __init__(self):
        self.start = time.monotonic()
        self.mode = 0
        self.progress = 0
        self.brightness = 50
        self.calibration = {"gamma10": 22, "gain": [100, 100, 100], "deghost": 1}
        self.stream_frame = bytes(192)
        self.stream_at = 0.0
        self.submitted = 0
        self.dropped = 0
        self.errors = 0
        self._last_tick = self.start
        self._rem = 0.0

    def _advance(self):
        now = time.monotonic()
        dt = now - self._last_tick
        self._last_tick = now
        if self.mode == 5 and (now - self.stream_at) >= 0.5:
            self.mode = 0
        acc = self._rem + dt * 60.0
        frames = int(acc)
        self._rem = acc - frames
        self.submitted += frames

    def ping(self):
        self._advance()
        return True

    def status(self):
        self._advance()
        return {
            "ms": int((time.monotonic() - self.start) * 1000) & 0xFFFFFFFF,
            "submitted": self.submitted,
            "dropped": self.dropped,
            "errors": self.errors,
        }

    def set_state(self, mode: int, progress: int):
        if not (0 <= mode <= 4 and 0 <= progress <= 100):
            raise ValueError("invalid state or progress")
        self._advance()
        self.mode = mode
        self.progress = progress
        if mode == 0:
            self.brightness = 0

    def set_brightness(self, percent: int):
        if not (0 <= percent <= 100):
            raise ValueError("brightness must be 0..100")
        self._advance()
        self.brightness = percent

    def send_frame(self, rgb: bytes):
        if len(rgb) != 192:
            raise ValueError("frame must be 192 bytes")
        self._advance()
        self.stream_frame = bytes(rgb)
        self.stream_at = time.monotonic()
        self.mode = 5

    def send_charge_state(self, state: int, soc_x10: int, power_w: int, rated_w: int,
                          target_soc: int = 0, fault_level: int = 0, fault_code: int = 0,
                          eta_min: int = 0xFFFF, flags: int = 0):
        if not (0 <= state <= 5 and 0 <= soc_x10 <= 1000 and 0 <= target_soc <= 100 and 0 <= fault_level <= 3):
            raise ValueError("invalid charge state parameters")
        self._advance()
        self.mode = 6
        self.brightness = 100
        self.charge_state = {
            "state": state, "soc_x10": soc_x10, "power_w": power_w, "rated_w": rated_w,
            "target_soc": target_soc, "fault_level": fault_level, "fault_code": fault_code,
            "eta_min": eta_min, "flags": flags,
        }

    def calibrate(self, gamma10: int, gain: list[int], deghost: int):
        if not (10 <= gamma10 <= 30 and len(gain) == 3 and all(0 <= g <= 100 for g in gain) and deghost in (0, 1)):
            raise ValueError("invalid calibration parameters")
        self._advance()
        self.calibration = {"gamma10": gamma10, "gain": list(gain), "deghost": deghost}

    def send_rotation(self, rotation: int):
        if not 0 <= rotation <= 3:
            raise ValueError("rotation must be 0..3")
        self._advance()
        self.rotation = rotation

    def scan(self):
        self._advance()
        self.mode = 0
        self.brightness = 0
        return {"state": "done", "open": [], "short": []}


class RealDevice:
    """Wrapper around serial_v1.raw_serial + Bench owned exclusively by the worker thread."""

    def __init__(self, port: str):
        self.port = port
        self._cm = raw_serial(port, lock_device=True, flush=True)
        self._fd = self._cm.__enter__()
        self._bench = Bench(self._fd)

    def close(self):
        if self._cm is not None:
            try:
                self._cm.__exit__(None, None, None)
            finally:
                self._cm = None
                self._fd = None
                self._bench = None

    def ping(self):
        self._bench.request(0x01)
        return True

    def status(self):
        return self._bench.command("status")

    def set_state(self, mode: int, progress: int):
        if not (0 <= mode <= 4 and 0 <= progress <= 100):
            raise ValueError("invalid state or progress")
        self._bench.request(0x12, bytes([mode, progress]))

    def set_brightness(self, percent: int):
        if not (0 <= percent <= 100):
            raise ValueError("brightness must be 0..100")
        self._bench.request(0x11, bytes([percent]))

    def send_frame(self, rgb: bytes):
        if len(rgb) != 192:
            raise ValueError("frame must be 192 bytes")
        self._bench.request(0x10, rgb)

    def send_charge_state(self, state: int, soc_x10: int, power_w: int, rated_w: int,
                          target_soc: int = 0, fault_level: int = 0, fault_code: int = 0,
                          eta_min: int = 0xFFFF, flags: int = 0):
        if not (0 <= state <= 5 and 0 <= soc_x10 <= 1000 and 0 <= target_soc <= 100 and 0 <= fault_level <= 3):
            raise ValueError("invalid charge state parameters")
        payload = struct.pack(
            "<BHHHBBHHB",
            int(state), int(soc_x10), int(power_w), int(rated_w),
            int(target_soc), int(fault_level), int(fault_code),
            int(eta_min), int(flags),
        )
        self._bench.request(0x15, payload)

    def calibrate(self, gamma10: int, gain: list[int], deghost: int):
        if not (10 <= gamma10 <= 30 and len(gain) == 3 and all(0 <= g <= 100 for g in gain) and deghost in (0, 1)):
            raise ValueError("invalid calibration parameters")
        self._bench.request(0x13, bytes([gamma10, gain[0], gain[1], gain[2], deghost]))

    def send_rotation(self, rotation: int):
        if not 0 <= rotation <= 3:
            raise ValueError("rotation must be 0..3")
        self._bench.request(0x16, bytes([rotation]))

    def scan(self):
        return self._bench.command("scan")

    def request(self, op: int, payload: bytes = b""):
        return self._bench.request(op, payload)


class DeviceManager:
    """Serializes all device I/O on one worker thread with keep-alive, polling, and SSE."""

    KEEPALIVE_INTERVAL = 0.20
    POLL_INTERVAL = 0.50
    RECONNECT_INTERVAL = 1.00

    def __init__(self):
        self._cmd_q: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._subscribers_lock = threading.Lock()
        self._subscribers: list[queue.Queue] = []

        self._dev = None
        self._port: str | None = None
        self._conn_state: str = "disconnected"  # disconnected | online | mock
        self._auto_reconnect: bool = False
        self._last_error: str | None = None

        self._mode: int = 0
        self._progress: int = 0
        self._brightness: int = 50
        self._rotation: int = 0
        self._board_brightness_zero: bool = True
        self._calibration: dict = {"gamma10": 22, "gain": [100, 100, 100], "deghost": 1}
        self._last_scan: dict | None = None
        self._ota_busy: bool = False
        self._stream_frame: bytes | None = None
        self._keep_alive: bool = False
        self._last_frame_sent: float = 0.0
        self._last_poll: float = 0.0
        self._last_reconnect: float = 0.0

        self._prev_status: dict | None = None
        self._telemetry: dict = {
            "ms": 0,
            "submitted": 0,
            "dropped": 0,
            "errors": 0,
            "fps": 0.0,
        }

        self._thread = threading.Thread(target=self._run, name="pixel-device-worker", daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        self._cmd_q.put(None)
        self._thread.join(timeout=2.0)

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=64)
        with self._subscribers_lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue):
        with self._subscribers_lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _emit(self, event: str, data: dict):
        msg = (event, data)
        with self._subscribers_lock:
            dead = []
            for q in self._subscribers:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    try:
                        q.get_nowait()
                        q.put_nowait(msg)
                    except queue.Empty:
                        dead.append(q)
            for q in dead:
                self._subscribers.remove(q)

    def _snapshot(self) -> dict:
        return {
            "state": self._conn_state,
            "port": self._port,
            "auto_reconnect": self._auto_reconnect,
            "error": self._last_error,
            "mode": self._mode,
            "progress": self._progress,
            "brightness": self._brightness,
            "rotation": self._rotation,
            "calibration": dict(self._calibration),
            "last_scan": self._last_scan,
            "ota_busy": self._ota_busy,
            "streaming": self._keep_alive and self._stream_frame is not None,
            "telemetry": dict(self._telemetry),
        }

    def _call(self, fn, timeout: float = 3.0):
        fut: Future = Future()
        self._cmd_q.put((fn, fut))
        return fut.result(timeout=timeout)

    # ---- Public API (thread-safe) ----

    def emit_event(self, event: str, data: dict):
        """Publish an SSE event on the shared subscriber bus (e.g. replay)."""
        self._emit(event, data)

    def get_snapshot(self) -> dict:
        return self._call(self._snapshot)

    def connect(self, port: str, auto_reconnect: bool = False) -> dict:
        return self._call(lambda: self._do_connect(port, auto_reconnect))

    def disconnect(self) -> dict:
        return self._call(self._do_disconnect)

    def set_auto_reconnect(self, enabled: bool) -> dict:
        def _op():
            self._auto_reconnect = bool(enabled)
            snap = self._snapshot()
            self._emit("connection", snap)
            return snap
        return self._call(_op)

    def set_state(self, mode: int, progress: int) -> dict:
        return self._call(lambda: self._do_set_state(mode, progress))

    def set_brightness(self, percent: int) -> dict:
        return self._call(lambda: self._do_set_brightness(percent))

    def send_frame(self, rgb: bytes, keep_alive: bool = True) -> dict:
        return self._call(lambda: self._do_send_frame(rgb, keep_alive))

    def send_charge_state(self, state: int, soc_x10: int, power_w: int, rated_w: int,
                          target_soc: int = 0, fault_level: int = 0, fault_code: int = 0,
                          eta_min: int = 0xFFFF, flags: int = 0) -> dict:
        return self._call(lambda: self._do_send_charge_state(
            state, soc_x10, power_w, rated_w, target_soc, fault_level, fault_code, eta_min, flags
        ))

    def send_rotation(self, rotation: int) -> dict:
        return self._call(lambda: self._do_send_rotation(rotation))

    def off(self) -> dict:
        return self._call(self._do_off)

    def calibrate(self, gamma10: int, gain: list[int], deghost: int) -> dict:
        return self._call(lambda: self._do_calibrate(gamma10, gain, deghost))

    def scan(self) -> dict:
        return self._call(self._do_scan, timeout=5.0)

    def ota_flash(self, data: bytes, manifest: dict | None = None, label: str = "image") -> dict:
        return self._call(lambda: self._do_ota_flash(data, manifest, label), timeout=30.0)

    # ---- Worker-thread implementations ----

    def _close_dev(self):
        if isinstance(self._dev, RealDevice):
            try:
                self._dev.close()
            except Exception:
                pass
        self._dev = None

    def _handle_io_error(self, exc: Exception):
        self._close_dev()
        self._conn_state = "disconnected"
        self._last_error = str(exc)
        self._keep_alive = False
        self._prev_status = None
        self._telemetry["fps"] = 0.0
        self._emit("connection", self._snapshot())

    def _do_connect(self, port: str, auto_reconnect: bool = False) -> dict:
        self._close_dev()
        self._port = port
        self._auto_reconnect = bool(auto_reconnect)
        self._last_error = None
        self._prev_status = None
        self._keep_alive = False
        self._board_brightness_zero = True
        try:
            if port == "mock":
                self._dev = MockDevice()
                self._dev.ping()
                self._conn_state = "mock"
            else:
                dev = RealDevice(port)
                try:
                    dev.ping()
                except Exception:
                    dev.close()
                    raise
                self._dev = dev
                self._conn_state = "online"
            self._poll_status_once(force_emit=False)
            snap = self._snapshot()
            self._emit("connection", snap)
            return snap
        except Exception as exc:
            self._conn_state = "disconnected"
            self._last_error = str(exc)
            self._emit("connection", self._snapshot())
            raise

    def _do_disconnect(self) -> dict:
        self._close_dev()
        self._conn_state = "disconnected"
        self._auto_reconnect = False
        self._keep_alive = False
        self._last_error = None
        self._prev_status = None
        self._telemetry["fps"] = 0.0
        snap = self._snapshot()
        self._emit("connection", snap)
        return snap

    def _require_dev(self):
        if self._dev is None:
            raise RuntimeError("device not connected")
        return self._dev

    def _ensure_lit_brightness(self, dev):
        """Firmware resets app.brightness to 0 on STATE 0; restore UI brightness before lighting."""
        if self._board_brightness_zero and self._brightness > 0:
            dev.set_brightness(self._brightness)
            self._board_brightness_zero = False

    def _do_set_state(self, mode: int, progress: int) -> dict:
        dev = self._require_dev()
        try:
            if mode > 0:
                self._ensure_lit_brightness(dev)
            dev.set_state(mode, progress)
            if mode == 0:
                self._board_brightness_zero = True
        except (OSError, TimeoutError) as exc:
            self._handle_io_error(exc)
            raise
        self._mode = mode
        self._progress = progress
        self._keep_alive = False
        snap = self._snapshot()
        self._emit("connection", snap)
        return snap

    def _do_set_brightness(self, percent: int) -> dict:
        dev = self._require_dev()
        try:
            dev.set_brightness(percent)
        except (OSError, TimeoutError) as exc:
            self._handle_io_error(exc)
            raise
        self._brightness = percent
        self._board_brightness_zero = (percent == 0)
        snap = self._snapshot()
        self._emit("connection", snap)
        return snap

    def _do_send_frame(self, rgb: bytes, keep_alive: bool) -> dict:
        dev = self._require_dev()
        try:
            self._ensure_lit_brightness(dev)
            dev.send_frame(rgb)
        except (OSError, TimeoutError) as exc:
            self._handle_io_error(exc)
            raise
        self._stream_frame = bytes(rgb)
        self._keep_alive = bool(keep_alive)
        self._last_frame_sent = time.monotonic()
        self._mode = 5
        return {"ok": True, "streaming": self._keep_alive}

    def _do_send_charge_state(self, state: int, soc_x10: int, power_w: int, rated_w: int,
                              target_soc: int, fault_level: int, fault_code: int,
                              eta_min: int, flags: int) -> dict:
        dev = self._require_dev()
        try:
            dev.send_charge_state(
                state, soc_x10, power_w, rated_w, target_soc, fault_level, fault_code, eta_min, flags
            )
        except (OSError, TimeoutError) as exc:
            self._handle_io_error(exc)
            raise
        self._keep_alive = False
        self._board_brightness_zero = False
        self._mode = 6
        self._brightness = 100
        return {"ok": True, "semantic": True}

    def _do_send_rotation(self, rotation: int) -> dict:
        dev = self._require_dev()
        try:
            dev.send_rotation(rotation)
        except (OSError, TimeoutError) as exc:
            self._handle_io_error(exc)
            raise
        self._rotation = rotation
        snap = self._snapshot()
        self._emit("connection", snap)
        return snap

    def _do_off(self) -> dict:
        dev = self._require_dev()
        try:
            dev.set_state(0, 0)
            self._board_brightness_zero = True
        except (OSError, TimeoutError) as exc:
            self._handle_io_error(exc)
            raise
        self._mode = 0
        self._progress = 0
        self._keep_alive = False
        snap = self._snapshot()
        self._emit("connection", snap)
        return snap

    def _do_calibrate(self, gamma10: int, gain: list[int], deghost: int) -> dict:
        dev = self._require_dev()
        try:
            dev.calibrate(gamma10, gain, deghost)
        except (OSError, TimeoutError) as exc:
            self._handle_io_error(exc)
            raise
        self._calibration = {"gamma10": gamma10, "gain": [int(g) for g in gain], "deghost": deghost}
        snap = self._snapshot()
        self._emit("connection", snap)
        return snap

    def _do_scan(self) -> dict:
        dev = self._require_dev()
        self._keep_alive = False
        try:
            result = dev.scan()
            self._board_brightness_zero = True
            self._mode = 0
        except (OSError, TimeoutError) as exc:
            self._handle_io_error(exc)
            raise
        self._last_scan = result
        self._emit("connection", self._snapshot())
        return result

    def _do_ota_flash(self, data: bytes, manifest: dict | None, label: str) -> dict:
        dev = self._require_dev()
        if manifest is None:
            manifest = app_info(data)
        validate_app_image(data, manifest=manifest)
        expected_crc = zlib.crc32(data) & 0xFFFFFFFF
        total = len(data)

        self._ota_busy = True
        self._keep_alive = False
        self._emit("ota_progress", {
            "stage": "uploading",
            "percent": 0,
            "label": label,
            "message": f"开始刷写 {label} ({total} B)...",
        })
        try:
            if isinstance(dev, MockDevice):
                for pct in (25, 50, 75, 100):
                    time.sleep(0.05)
                    self._emit("ota_progress", {
                        "stage": "uploading",
                        "percent": pct,
                        "label": label,
                        "message": f"模拟上传 {pct}%",
                    })
                self._emit("ota_progress", {
                    "stage": "verified",
                    "percent": 100,
                    "label": label,
                    "crc32": f"0x{expected_crc:08X}",
                    "message": f"模拟 OTA 校验通过 (CRC32=0x{expected_crc:08X})",
                })
                return {"ok": True, "crc32": f"0x{expected_crc:08X}", "size": total, "mock": True}

            t0 = time.monotonic()
            dev.request(0x20, struct.pack("<II", total, expected_crc))
            off = 0
            last_pct = 0
            while off < total:
                chunk = data[off : off + CHUNK_SIZE]
                dev.request(0x21, struct.pack("<I", off) + chunk)
                off += len(chunk)
                pct = int(off * 100 // total)
                if pct >= last_pct + 5 or off == total:
                    last_pct = pct
                    self._emit("ota_progress", {
                        "stage": "uploading",
                        "percent": pct,
                        "label": label,
                        "message": f"上传中 {pct}% ({off}/{total} B)",
                    })
            dev.request(0x22, b"")
            elapsed = time.monotonic() - t0
            self._emit("ota_progress", {
                "stage": "rebooting",
                "percent": 100,
                "label": label,
                "message": f"提交完成 ({elapsed:.2f}s)，等待板子重启并校验...",
            })

            target_port = self._port
            self._close_dev()
            self._prev_status = None
            time.sleep(0.6)

            deadline = time.monotonic() + 7.0
            last_exc = None
            while time.monotonic() < deadline:
                candidate = target_port if (target_port and os.path.exists(target_port)) else None
                if not candidate:
                    found = sorted(glob.glob("/dev/cu.usbmodem*"))
                    candidate = found[0] if len(found) == 1 else None
                if not candidate:
                    time.sleep(0.2)
                    continue
                new_dev = None
                try:
                    new_dev = RealDevice(candidate)
                    new_dev.ping()
                    resp = new_dev.request(0x24, struct.pack("<I", total))
                    if len(resp) != 12:
                        raise RuntimeError(f"unexpected OTA_INFO length: {len(resp)}")
                    app_base, app_max, live_crc = struct.unpack("<III", resp)
                    if app_base != APP_BASE or app_max != APP_MAX_SIZE:
                        raise RuntimeError(f"unexpected layout: 0x{app_base:08X}")
                    if live_crc != expected_crc:
                        raise RuntimeError(f"CRC mismatch: got 0x{live_crc:08X}, want 0x{expected_crc:08X}")
                    self._dev = new_dev
                    self._port = candidate
                    self._conn_state = "online"
                    self._board_brightness_zero = True
                    self._last_error = None
                    self._poll_status_once(force_emit=False)
                    self._emit("connection", self._snapshot())
                    self._emit("ota_progress", {
                        "stage": "verified",
                        "percent": 100,
                        "label": label,
                        "crc32": f"0x{live_crc:08X}",
                        "elapsed_s": round(elapsed, 2),
                        "message": f"OTA 成功并校验通过！CRC32=0x{live_crc:08X} ({elapsed:.2f}s)",
                    })
                    return {"ok": True, "crc32": f"0x{live_crc:08X}", "size": total, "elapsed_s": round(elapsed, 2)}
                except RuntimeError:
                    if new_dev is not None:
                        new_dev.close()
                    raise
                except Exception as exc:
                    last_exc = exc
                    if new_dev is not None:
                        new_dev.close()
                    time.sleep(0.25)

            raise TimeoutError(f"板子重启后未在超时内重连: {last_exc}")
        except Exception as exc:
            self._emit("ota_progress", {
                "stage": "error",
                "percent": 0,
                "label": label,
                "message": f"OTA 失败: {exc}",
            })
            if not isinstance(dev, MockDevice) and self._dev is None:
                self._conn_state = "disconnected"
                self._last_error = str(exc)
                self._emit("connection", self._snapshot())
            raise
        finally:
            self._ota_busy = False

    def _poll_status_once(self, force_emit: bool = True):
        if self._dev is None:
            return
        try:
            st = self._dev.status()
        except (OSError, TimeoutError) as exc:
            self._handle_io_error(exc)
            return
        fps = self._telemetry["fps"]
        if self._prev_status is not None:
            dms = (st["ms"] - self._prev_status["ms"]) & 0xFFFFFFFF
            dsub = (st["submitted"] - self._prev_status["submitted"]) & 0xFFFFFFFF
            if 0 < dms < 60000:
                fps = round(dsub * 1000.0 / dms, 1)
        self._prev_status = st
        self._telemetry = {
            "ms": st["ms"],
            "submitted": st["submitted"],
            "dropped": st["dropped"],
            "errors": st["errors"],
            "fps": fps,
        }
        self._last_poll = time.monotonic()
        if force_emit:
            self._emit("status", dict(self._telemetry))

    def _run(self):
        while not self._stop.is_set():
            try:
                item = self._cmd_q.get(timeout=0.05)
            except queue.Empty:
                item = None

            if item is not None:
                fn, fut = item
                try:
                    res = fn()
                    fut.set_result(res)
                except Exception as exc:
                    fut.set_exception(exc)

            now = time.monotonic()
            if self._dev is not None:
                if (
                    self._keep_alive
                    and self._stream_frame is not None
                    and (now - self._last_frame_sent) >= self.KEEPALIVE_INTERVAL
                ):
                    try:
                        self._dev.send_frame(self._stream_frame)
                        self._last_frame_sent = now
                    except (OSError, TimeoutError) as exc:
                        self._handle_io_error(exc)
                        continue
                if (now - self._last_poll) >= self.POLL_INTERVAL:
                    self._poll_status_once(force_emit=True)
            elif self._auto_reconnect and self._port and (now - self._last_reconnect) >= self.RECONNECT_INTERVAL:
                self._last_reconnect = now
                try:
                    self._do_connect(self._port, auto_reconnect=True)
                except Exception:
                    pass
        self._close_dev()
