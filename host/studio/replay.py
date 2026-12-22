"""Charging-session replay: synthetic sessions, interpolation, frame rendering, engine.

Phase 1 per docs/product/charging-session-replay.md: synthetic curves only,
host-side rendering pushed through DeviceManager.send_frame (FRAME 0x10),
no firmware or protocol changes. The session dict shape follows the product
doc section 3 schema so phase-2 CSV/real-log import can reuse it.
"""
from __future__ import annotations

import bisect
import math
import threading
import time

STATES = ("unplugged", "plugged", "waiting", "charging", "complete", "fault")
SPEED_PRESETS = (1, 10, 60, 360, 1000)
DEFAULT_PLAY_SECONDS = 60.0
TICK_INTERVAL = 0.05  # 20 fps device push; firmware stream timeout is 500 ms
EMIT_INTERVAL = 0.1  # 10 Hz SSE snapshots
SEMANTIC_INTERVAL = 1.0  # 1 Hz semantic 0x15 updates when firmware supports it
KEEPALIVE_INTERVAL = 2.0  # paused/finished semantic refresh; firmware stale at 10 s
FLAG_NIGHT = 1 << 0
# Stable numeric fault codes for the u16 protocol field. Session samples keep
# the human-readable string; unknown strings map to 1 (generic fault).
FAULT_CODE_MAP = {
    "E_CONNECTOR_TEMP": 0x0101,
    "E_OVERCURRENT": 0x0102,
    "E_GROUND": 0x0103,
    "E_COMM": 0x0104,
}

_STATE_TO_CODE = {
    "unplugged": 0,
    "plugged": 1,
    "waiting": 2,
    "charging": 3,
    "complete": 4,
    "fault": 5,
}

# Device profile aligned with firmware effect #7 (case 6, Flow):
# keep in sync with firmware/services/scheduler/app.c fx_cal[6] and app_select_effect().
REPLAY_BRIGHTNESS = 100
REPLAY_CALIBRATION = (22, (32, 100, 34), 1)  # (gamma10, gain RGB, deghost)


# --------------------------------------------------------------------------
# Session model
# --------------------------------------------------------------------------

def validate_session(session: dict) -> dict:
    """Validate a session dict against the doc schema; return it unchanged."""
    if not isinstance(session, dict):
        raise ValueError("session must be an object")
    samples = session.get("samples")
    if not samples or not isinstance(samples, list):
        raise ValueError("session.samples must be a non-empty list")
    prev_t = None
    for s in samples:
        for key in ("t_s", "state", "soc", "power_kw", "energy_kwh"):
            if key not in s:
                raise ValueError(f"sample missing {key}")
        if s["state"] not in STATES:
            raise ValueError(f"unknown state: {s['state']}")
        if prev_t is not None and s["t_s"] < prev_t:
            raise ValueError("samples must be sorted by t_s")
        if not 0.0 <= float(s["soc"]) <= 100.0:
            raise ValueError("soc must be 0..100")
        prev_t = s["t_s"]
    return session


def session_duration(session: dict) -> float:
    return float(session["samples"][-1]["t_s"])


def default_speed(session: dict) -> float:
    """Speed that plays the whole session in about DEFAULT_PLAY_SECONDS."""
    duration = session_duration(session)
    if duration <= 0:
        return 1.0
    return duration / DEFAULT_PLAY_SECONDS


def interpolate(session: dict, t_s: float) -> dict:
    """Interpolated sample at t_s. State/fault_code step, numerics lerp."""
    samples = session["samples"]
    t = max(float(samples[0]["t_s"]), min(float(t_s), float(samples[-1]["t_s"])))
    times = [float(s["t_s"]) for s in samples]
    idx = bisect.bisect_right(times, t) - 1
    idx = max(0, min(idx, len(samples) - 1))
    cur = samples[idx]
    if idx + 1 >= len(samples) or times[idx] == t:
        out = dict(cur)
        out["t_s"] = t
        return out
    nxt = samples[idx + 1]
    span = times[idx + 1] - times[idx]
    frac = (t - times[idx]) / span if span > 0 else 0.0
    out = dict(cur)
    out["t_s"] = t
    for key in ("soc", "power_kw", "energy_kwh"):
        out[key] = float(cur[key]) + (float(nxt[key]) - float(cur[key])) * frac
    # A state transition takes effect at its sample time, not before.
    return out


# --------------------------------------------------------------------------
# Synthetic session generator
# --------------------------------------------------------------------------

def generate_session(
    name: str,
    battery_kwh: float = 60.0,
    start_soc: float = 32.0,
    target_soc: float = 90.0,
    charger_kw: float = 7.0,
    wait_s: float = 0.0,
    taper_soc: float = 80.0,
    fault_after_charge_s: float | None = None,
    fault_code: str = "E_CONNECTOR_TEMP",
    sample_dt_s: float = 30.0,
    night: bool = False,
) -> dict:
    """Parameterised synthetic charging curve (doc section 6)."""
    if not 0 <= start_soc < target_soc <= 100:
        raise ValueError("need 0 <= start_soc < target_soc <= 100")
    if battery_kwh <= 0 or charger_kw <= 0:
        raise ValueError("battery_kwh and charger_kw must be positive")

    samples: list[dict] = []
    events: list[dict] = []

    def add(t, state, soc, power, energy, **extra):
        sample = {
            "t_s": round(float(t), 1),
            "state": state,
            "soc": round(float(soc), 3),
            "power_kw": round(float(power), 3),
            "energy_kwh": round(float(energy), 3),
        }
        sample.update(extra)
        if samples and samples[-1]["t_s"] == sample["t_s"]:
            samples[-1] = sample
        else:
            samples.append(sample)

    soc = float(start_soc)
    energy = 0.0
    t = 0.0
    events.append({"t_s": 0.0, "type": "plug_in"})
    add(t, "plugged", soc, 0.0, energy)

    plug_hold_s = 120.0
    t += plug_hold_s
    if wait_s > 0:
        add(t, "waiting", soc, 0.0, energy)
        events.append({"t_s": t, "type": "wait_start"})
        wait_end = t + wait_s
        while t < wait_end:
            t = min(wait_end, t + max(sample_dt_s, wait_s / 60.0))
            add(t, "waiting", soc, 0.0, energy)

    charge_start_t = t
    events.append({"t_s": t, "type": "charge_start"})
    add(t, "charging", soc, 0.0, energy)

    taper_announced = soc >= taper_soc
    fault_t = None
    while soc < target_soc:
        charge_elapsed = t - charge_start_t
        if fault_after_charge_s is not None and charge_elapsed >= fault_after_charge_s:
            fault_t = t
            break
        # Power: 60 s ramp-up, flat, then taper above taper_soc.
        ramp = min(1.0, charge_elapsed / 60.0)
        if soc <= taper_soc:
            taper_factor = 1.0
        else:
            span = max(1.0, target_soc - taper_soc)
            taper_factor = max(0.22, 1.0 - 0.78 * (soc - taper_soc) / span)
        power = charger_kw * 0.98 * ramp * taper_factor
        dt = sample_dt_s
        energy += power * dt / 3600.0
        soc = min(target_soc, soc + power * dt / 3600.0 / battery_kwh * 100.0)
        t += dt
        if not taper_announced and soc >= taper_soc:
            taper_announced = True
            events.append({"t_s": t, "type": "taper_start"})
        add(t, "charging", soc, power, energy)

    if fault_t is not None:
        events.append({"t_s": fault_t, "type": "fault", "fault_code": fault_code})
        add(fault_t, "fault", soc, 0.0, energy, fault_code=fault_code)
        # Hold the fault state so replay can dwell on it.
        hold_end = fault_t + 1800.0
        while t < hold_end:
            t = min(hold_end, t + 300.0)
            add(t, "fault", soc, 0.0, energy, fault_code=fault_code)
    else:
        events.append({"t_s": t, "type": "charge_complete"})
        add(t, "complete", soc, 0.0, energy)
        # Warm-white steady tail so the 3 s celebration finishes and settles
        # into steady warm white during default ~60 s replay.
        tail_end = t + 1800.0
        while t < tail_end:
            t = min(tail_end, t + 300.0)
            add(t, "complete", soc, 0.0, energy)

    return validate_session({
        "version": 1,
        "name": name,
        "source": "synthetic",
        "battery_kwh": battery_kwh,
        "charger_kw": charger_kw,
        "target_soc": target_soc,
        "night": bool(night),
        "samples": samples,
        "events": events,
    })


def preset_sessions() -> list[dict]:
    """The three phase-1 preset sessions from doc section 6."""
    return [
        dict(
            generate_session("典型一晚 · 7kW 家充", night=True),
            id="typical-night",
        ),
        dict(
            generate_session(
                "谷电预约 · 等待 3 小时",
                start_soc=41.0,
                target_soc=85.0,
                wait_s=3 * 3600.0,
                night=True,
            ),
            id="valley-wait",
        ),
        dict(
            generate_session(
                "中途故障 · 充电 1 小时后停机",
                start_soc=28.0,
                fault_after_charge_s=3600.0,
            ),
            id="mid-fault",
        ),
    ]


def session_metadata(session: dict) -> dict:
    samples = session["samples"]
    return {
        "id": session.get("id", session["name"]),
        "name": session["name"],
        "source": session.get("source", "synthetic"),
        "battery_kwh": session.get("battery_kwh"),
        "charger_kw": session.get("charger_kw"),
        "target_soc": session.get("target_soc"),
        "night": bool(session.get("night", False)),
        "duration_s": session_duration(session),
        "start_soc": samples[0]["soc"],
        "end_soc": samples[-1]["soc"],
        "default_speed": round(default_speed(session), 2),
        "events": session.get("events", []),
    }


def session_detail(session: dict, max_points: int = 400) -> dict:
    """Metadata plus downsampled samples for the frontend curves."""
    samples = session["samples"]
    step = max(1, math.ceil(len(samples) / max_points))
    points = samples[::step]
    if points[-1] is not samples[-1]:
        points = points + [samples[-1]]
    detail = session_metadata(session)
    detail["samples"] = [
        {
            "t_s": s["t_s"],
            "state": s["state"],
            "soc": s["soc"],
            "power_kw": s["power_kw"],
            "energy_kwh": s["energy_kwh"],
        }
        for s in points
    ]
    return detail


def semantic_payload(session: dict, sample: dict, position_s: float) -> dict:
    """Build 0x15 CHARGE_STATE kwargs from a session sample.

    target_soc comes from the session (0 = unknown), fault_code is the
    stable numeric mapping of the sample string, eta_min estimates minutes
    to charge start (waiting) or charge complete (charging) from session
    events, and the night flag mirrors the session night marker.
    """
    state = sample["state"]
    eta_min = 0xFFFF
    events = {e["type"]: float(e["t_s"]) for e in session.get("events", [])}
    if state == "waiting" and "charge_start" in events:
        eta_min = max(0, round((events["charge_start"] - position_s) / 60.0))
    elif state == "charging" and "charge_complete" in events:
        eta_min = max(0, round((events["charge_complete"] - position_s) / 60.0))
    elif state == "complete":
        eta_min = 0
    fault_level = 0
    fault_code = 0
    if state == "fault":
        fault_level = 2
        fault_code = FAULT_CODE_MAP.get(str(sample.get("fault_code") or ""), 1)
    target = session.get("target_soc")
    return {
        "state": _STATE_TO_CODE.get(state, 0),
        "soc_x10": max(0, min(1000, round(float(sample["soc"]) * 10.0))),
        "power_w": max(0, min(65535, round(float(sample["power_kw"]) * 1000.0))),
        "rated_w": max(0, min(65535,
                              round(float(session.get("charger_kw") or 7.0) * 1000.0))),
        "target_soc": int(target) if target is not None else 0,
        "fault_level": fault_level,
        "fault_code": fault_code,
        "eta_min": min(0xFFFF, eta_min),
        "flags": FLAG_NIGHT if session.get("night") else 0,
    }


# --------------------------------------------------------------------------
# Frame rendering (pure function)
# --------------------------------------------------------------------------

# Column geometry: x=2..5 main body, x=1/6 shoulders at reduced gain.
_COLUMN_GAIN = (0.0, 0.35, 1.0, 1.0, 1.0, 1.0, 0.35, 0.0)
WARM_WHITE = (255, 214, 170)
WARM_WHITE_CAP = 0.36  # steady-state brightness cap: high-duty, keep cool


def _breath(anim_t: float, period_s: float, lo: float, hi: float) -> float:
    phase = (anim_t % period_s) / period_s
    return lo + (hi - lo) * (0.5 - 0.5 * math.cos(2.0 * math.pi * phase))


def _mix(a, b, frac):
    return tuple(a[i] + (b[i] - a[i]) * frac for i in range(3))


def render_frame(sample: dict, anim_t: float, charger_kw: float = 7.0,
                 state_age_s: float = 999.0,
                 flow_phase: float | None = None,
                 target_soc: float = 0.0) -> bytes:
    """Render one 8x8 RGB frame (192 bytes, y/x/RGB) for an interpolated sample.

    Semantics (doc section 4): SOC = column fill height with sub-row
    brightness, power = upward flow speed, state = colour + rhythm.
    anim_t is a free-running animation clock in seconds; state_age_s is how
    long the current state has been active (drives the complete celebration).
    """
    state = sample["state"]
    soc = max(0.0, min(100.0, float(sample["soc"])))
    power = max(0.0, float(sample["power_kw"]))
    frame = bytearray(192)
    if state == "unplugged":
        return bytes(frame)

    fill_rows = soc / 100.0 * 8.0
    # Celebration: first ~3 s of complete, a bright surge sweeps the column.
    celebrating = state == "complete" and state_age_s < 3.0

    top_row = int(fill_rows - 1e-9) if fill_rows > 0 else -1
    target_row = -1
    if 0 < target_soc <= 100:
        target_row = min(7, int(target_soc * 8 - 1) // 100)
    for row_from_bottom in range(8):
        coverage = max(0.0, min(1.0, fill_rows - row_from_bottom))
        if celebrating:
            coverage = 1.0
        y = 7 - row_from_bottom
        if coverage <= 0.0:
            # Dim target-SOC tick on the unlit target row (charge_v2 parity).
            if row_from_bottom == target_row and state != "complete":
                for x in (1, 6):
                    idx = (y * 8 + x) * 3
                    frame[idx:idx + 3] = bytes((26, 26, 26))
            continue
        shoulder = 90.0 / 256.0

        if state == "charging":
            frac = min(1.0, power / charger_kw) if charger_kw > 0 else 0.0
            # Rated power -> 2.4 s flow period (matches firmware flow effect).
            # Prefer integrated flow_phase from the engine so power taper slows
            # the wave down smoothly instead of reversing/accelerating it.
            cycles = (anim_t * (frac / 2.4)) if flow_phase is None else flow_phase
            # Power-coupled wave amplitude (charge_v2 dual channel):
            # amp 24..72/256 and centre 1-amp as power goes 0 -> rated.
            amp = (24.0 + 48.0 * frac) / 256.0
            wave = (1.0 - amp) + amp * math.sin(
                2.0 * math.pi * (row_from_bottom / 8.0 - cycles))
            base = (26.0, 205.0, 88.0)
            crest = (150.0, 255.0, 196.0)
            colour = _mix(base, crest,
                          max(0.0, (wave - 220.0 / 256.0) / (36.0 / 256.0)))
            shoulder = min(140.0, 54.0 + 36.0 * frac + 24.0 * wave) / 256.0
            if soc > 80.0:  # trickle: fade in 25% warm shift across 80..85% SOC
                tint = min(1.0, (soc - 80.0) / 5.0) * 0.25
                colour = _mix(colour, (240.0, 170.0, 60.0), tint)
            level = coverage * wave
        elif state == "plugged":
            colour = (255.0, 158.0, 64.0)
            level = coverage * _breath(anim_t, 3.0, 0.12, 0.42)
        elif state == "waiting":
            colour = (64.0, 128.0, 255.0)
            level = coverage * _breath(anim_t, 5.0, 0.18, 0.5)
        elif state == "fault":
            colour = (255.0, 48.0, 40.0)
            level = coverage * _breath(anim_t, 1.6, 0.25, 0.95)
        elif state == "complete":
            if celebrating:
                surge = 0.55 + 0.45 * math.sin(
                    2.0 * math.pi * (row_from_bottom / 8.0 - state_age_s / 0.9))
                colour = _mix(WARM_WHITE, (255.0, 255.0, 240.0), 0.5)
                level = coverage * surge
            else:
                colour = WARM_WHITE
                level = coverage * WARM_WHITE_CAP
        else:  # pragma: no cover - validate_session guards states
            colour = (0.0, 0.0, 0.0)
            level = 0.0

        if row_from_bottom == top_row and not celebrating and state != "complete":
            level = level + (1.0 - level) * (28.0 / 256.0)  # meniscus lift
        for x in range(8):
            gain = shoulder if x in (1, 6) else _COLUMN_GAIN[x]
            if gain <= 0.0:
                continue
            idx = (y * 8 + x) * 3
            for c in range(3):
                frame[idx + c] = max(0, min(255, round(colour[c] * level * gain)))
    return bytes(frame)


# --------------------------------------------------------------------------
# Replay engine (backend thread; keeps playing when the page closes)
# --------------------------------------------------------------------------

class ReplayEngine:
    """Owns the replay clock. Pushes frames via DeviceManager.send_frame and
    emits SSE snapshots through the manager's subscriber bus."""

    def __init__(self, manager):
        self._manager = manager
        self._lock = threading.Lock()
        self._sessions = {s["id"]: s for s in preset_sessions()}
        self._session: dict | None = None
        self._playing = False
        self._finished = False
        self._position_s = 0.0
        self._speed: float | None = None  # None = default (~60 s total)
        self._loop = False
        self._anim_t = 0.0
        self._flow_phase = 0.0
        self._state_age_s = 999.0
        self._last_state: str | None = None
        self._last_frame = bytes(192)
        self._device_error: str | None = None
        self._use_semantic = False
        self._last_semantic_tx = 0.0
        self._aligned = False  # brightness/calibration/semantic probed on device
        self._active = False   # started and not stopped (keep-alive applies)
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name="pixel-replay", daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        self._thread.join(timeout=2.0)

    # ---- queries ----

    def list_sessions(self) -> list[dict]:
        return [session_metadata(s) for s in self._sessions.values()]

    def get_session_detail(self, session_id: str) -> dict:
        session = self._sessions.get(session_id)
        if session is None:
            raise ValueError(f"unknown session: {session_id}")
        return session_detail(session)

    def _effective_speed(self) -> float:
        if self._session is None:
            return 1.0
        return self._speed if self._speed else default_speed(self._session)

    def snapshot(self) -> dict:
        with self._lock:
            return self._snapshot_locked()

    def _snapshot_locked(self) -> dict:
        if self._session is None:
            return {
                "active": False,
                "playing": False,
                "finished": False,
                "session_id": None,
                "position_s": 0.0,
                "duration_s": 0.0,
                "speed": None,
                "default_speed": None,
                "loop": self._loop,
                "state": None,
                "soc": None,
                "power_kw": None,
                "energy_kwh": None,
                "fault_code": None,
                "frame_hex": self._last_frame.hex(),
                "device_error": self._device_error,
            }
        sample = interpolate(self._session, self._position_s)
        return {
            "active": True,
            "playing": self._playing,
            "finished": self._finished,
            "session_id": self._session["id"],
            "name": self._session["name"],
            "position_s": round(self._position_s, 1),
            "duration_s": session_duration(self._session),
            "speed": round(self._effective_speed(), 2),
            "default_speed": round(default_speed(self._session), 2),
            "loop": self._loop,
            "state": sample["state"],
            "soc": round(float(sample["soc"]), 1),
            "power_kw": round(float(sample["power_kw"]), 2),
            "energy_kwh": round(float(sample["energy_kwh"]), 2),
            "fault_code": sample.get("fault_code"),
            "frame_hex": self._last_frame.hex(),
            "device_error": self._device_error,
            "transport": "semantic" if self._use_semantic else "frame",
        }

    # ---- controls ----

    def start(self, session_id: str, speed: float | None = None,
              loop: bool = False) -> dict:
        session = self._sessions.get(session_id)
        if session is None:
            raise ValueError(f"unknown session: {session_id}")
        self._validate_speed(speed)
        with self._lock:
            self._session = session
            self._position_s = 0.0
            self._speed = speed
            self._loop = bool(loop)
            self._playing = True
            self._finished = False
            self._flow_phase = 0.0
            self._state_age_s = 999.0
            self._last_state = None
            self._device_error = None
            self._use_semantic = False
            self._last_semantic_tx = 0.0
            self._aligned = False
            self._active = True
            snap = self._snapshot_locked()
        self._ensure_aligned()
        self._push_frame()
        self._emit()
        return snap

    def pause(self) -> dict:
        with self._lock:
            self._playing = False
            snap = self._snapshot_locked()
        self._push_frame()
        self._emit()
        return snap

    def resume(self) -> dict:
        with self._lock:
            if self._session is None:
                raise ValueError("no replay session selected")
            if self._finished:
                self._position_s = 0.0
                self._finished = False
                self._state_age_s = 999.0
                self._last_state = None
            self._playing = True
            snap = self._snapshot_locked()
        self._emit()
        return snap

    def stop(self) -> dict:
        with self._lock:
            self._active = False
            self._aligned = False
            self._playing = False
            self._finished = False
            self._position_s = 0.0
            self._last_frame = bytes(192)
            snap = self._snapshot_locked()
        try:
            self._manager.off()
        except Exception:
            pass  # preview-only when no device is connected
        self._emit()
        return snap

    def seek(self, position_s: float) -> dict:
        with self._lock:
            if self._session is None:
                raise ValueError("no replay session selected")
            duration = session_duration(self._session)
            self._position_s = max(0.0, min(float(position_s), duration))
            self._finished = False
            # Scrubbing into a state should not replay its entry animation.
            self._state_age_s = 999.0
            self._last_state = None
            self._last_semantic_tx = 0.0
            snap = self._snapshot_locked()
        self._push_frame()
        self._emit()
        return snap

    def set_speed(self, speed: float | None) -> dict:
        self._validate_speed(speed)
        with self._lock:
            self._speed = speed
            snap = self._snapshot_locked()
        self._emit()
        return snap

    def set_loop(self, loop: bool) -> dict:
        with self._lock:
            self._loop = bool(loop)
            snap = self._snapshot_locked()
        self._emit()
        return snap

    @staticmethod
    def _validate_speed(speed):
        if speed is not None and not 0 < float(speed) <= 2000:
            raise ValueError("speed must be in (0, 2000] or null for default")

    # ---- internals ----

    def _emit(self):
        try:
            self._manager.emit_event("replay", self.snapshot())
        except Exception:
            pass

    def _apply_device_profile(self):
        """Align connected device brightness & calibration with firmware effect #7."""
        gamma10, gain, deghost = REPLAY_CALIBRATION
        try:
            self._manager.set_brightness(REPLAY_BRIGHTNESS)
            self._manager.calibrate(gamma10, list(gain), deghost)
            self._device_error = None
            return True
        except Exception as exc:  # not connected / IO error: preview only
            self._device_error = str(exc)
            return False

    def _ensure_aligned(self) -> bool:
        """Align brightness/calibration and probe 0x15 if not done yet.

        Called before every push so a board connected mid-replay (or after
        a disconnect/reconnect) gets aligned on the next frame instead of
        running with Studio defaults. A failed probe means old firmware:
        frame streaming still counts as aligned.
        """
        with self._lock:
            if self._aligned:
                return True
        if not self._apply_device_profile():
            return False
        self._probe_semantic()
        with self._lock:
            self._aligned = True
        return True

    def _device_connected(self) -> bool:
        try:
            return self._manager.get_snapshot().get("state") != "disconnected"
        except Exception:
            return True

    def _mark_disconnected(self, exc: Exception):
        with self._lock:
            self._aligned = False
        self._device_error = str(exc)

    def _probe_semantic(self):
        """Try opcode 0x15 once; fall back to FRAME streaming on old firmware."""
        with self._lock:
            if self._session is None:
                return
            sample = interpolate(self._session, self._position_s)
            payload = semantic_payload(self._session, sample, self._position_s)
        try:
            self._manager.send_charge_state(**payload)
            with self._lock:
                self._use_semantic = True
                self._last_semantic_tx = time.monotonic()
            self._device_error = None
        except Exception:
            with self._lock:
                self._use_semantic = False

    def _send_semantic(self, sample) -> bool:
        with self._lock:
            if self._session is None:
                return False
            payload = semantic_payload(self._session, sample, self._position_s)
        try:
            self._manager.send_charge_state(**payload)
        except Exception as exc:
            self._mark_disconnected(exc)
            return False
        with self._lock:
            self._last_semantic_tx = time.monotonic()
        self._device_error = None
        return True

    def _push_frame(self, force_semantic: bool = False):
        """Render preview frame; push either 0x15 semantic (~1 Hz) or 0x10 FRAME."""
        self._ensure_aligned()
        with self._lock:
            if self._session is None:
                return
            sample = interpolate(self._session, self._position_s)
            rated_kw = float(self._session.get("charger_kw") or 7.0)
            frame = render_frame(
                sample,
                self._anim_t,
                charger_kw=rated_kw,
                state_age_s=self._state_age_s,
                flow_phase=self._flow_phase,
                target_soc=float(self._session.get("target_soc") or 0.0),
            )
            self._last_frame = frame
            use_semantic = self._use_semantic
            last_tx = self._last_semantic_tx
        now = time.monotonic()
        if use_semantic:
            if force_semantic or now - last_tx >= SEMANTIC_INTERVAL:
                self._send_semantic(sample)
            return
        try:
            self._manager.send_frame(frame, keep_alive=True)
            self._device_error = None
        except Exception as exc:  # not connected / IO error: preview only
            self._mark_disconnected(exc)

    def _run(self):
        last_tick = time.monotonic()
        last_emit = 0.0
        while not self._stop.is_set():
            if getattr(self._manager, "_stop", None) is not None \
                    and self._manager._stop.is_set():
                break
            time.sleep(TICK_INTERVAL)
            now = time.monotonic()
            dt = now - last_tick
            last_tick = now

            advance = False
            with self._lock:
                if self._playing and self._session is not None:
                    advance = True
                    self._anim_t += dt
                    self._position_s += dt * self._effective_speed()
                    duration = session_duration(self._session)
                    if self._position_s >= duration:
                        if self._loop:
                            self._position_s = self._position_s % duration
                            self._state_age_s = 999.0
                            self._last_state = None
                        else:
                            self._position_s = duration
                            self._playing = False
                            self._finished = True
                    sample = interpolate(self._session, self._position_s)
                    if sample["state"] == "charging":
                        charger_kw = float(self._session.get("charger_kw") or 7.0)
                        frac = (
                            min(1.0, max(0.0, float(sample["power_kw"])) / charger_kw)
                            if charger_kw > 0 else 0.0
                        )
                        self._flow_phase = (self._flow_phase + dt * (frac / 2.4)) % 1.0
                    if self._finished and sample["state"] == "complete":
                        # Never freeze mid-celebration; settle on steady warm white.
                        self._last_state = "complete"
                        self._state_age_s = 999.0
                    elif sample["state"] != self._last_state:
                        self._last_state = sample["state"]
                        self._state_age_s = 0.0
                    else:
                        self._state_age_s += dt
            if advance:
                self._push_frame()
                if now - last_emit >= EMIT_INTERVAL or not self._playing:
                    last_emit = now
                    self._emit()
            else:
                # Paused/finished: refresh semantics every 2 s so the board
                # does not fall into the 10 s stale dim. _push_frame first
                # re-aligns if a board connected while paused; when no
                # device is connected the send fails quietly (preview only)
                # and alignment retries on the next keep-alive tick.
                with self._lock:
                    keepalive = (
                        self._active and self._session is not None
                        and now - self._last_semantic_tx >= KEEPALIVE_INTERVAL)
                if keepalive and self._device_connected():
                    self._push_frame(force_semantic=True)
