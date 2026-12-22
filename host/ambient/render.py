"""Pure-function renderers for ambient states (192-byte RGB frames).

Six agent states reuse the charging-light language: colour = state,
rhythm = urgency, column height = progress. The system dashboard
reuses host.mac_status rendering as the ambient/idle backdrop.
"""
from __future__ import annotations

import math

from .core import register_renderer

STATES = {
    "idle": (255, 170, 90),
    "thinking": (40, 200, 160),
    "waiting_input": (255, 160, 30),
    "done": (255, 214, 170),
    "error": (255, 40, 30),
    "building": (60, 140, 255),
}
WARM_WHITE_CAP = 0.36  # same cap as replay.py / charge complete


def _frame(state: str, t: float, progress: float) -> bytes:
    buf = bytearray(192)
    base = STATES[state]

    def put(x, y, scale, colour=base):
        i = (y * 8 + x) * 3
        for c in range(3):
            buf[i + c] = max(0, min(255, int(round(colour[c] * scale))))

    if state == "idle":  # ember: bottom two rows, 6 s breath, capped dim
        s = 0.18 + 0.07 * (0.5 + 0.5 * math.sin(2 * math.pi * t / 6.0))
        for x in range(1, 7):
            put(x, 7, s)
            put(x, 6, s * 0.4)
    elif state == "thinking":  # upward flow, 2.4 s cycle = firmware flow
        for y in range(8):
            row = 7 - y
            wave = 0.44 + 0.56 * (0.5 + 0.5 * math.sin(
                2 * math.pi * (row / 8.0 - t / 2.4)))
            for x in range(8):
                edge = 0.55 if x in (0, 7) else 1.0
                put(x, y, wave * edge * 0.85)
    elif state == "waiting_input":  # amber ring pulse, unmissable in periphery
        s = 0.25 + 0.75 * (0.5 + 0.5 * math.sin(2 * math.pi * t / 1.6)) ** 2
        for x in range(8):
            put(x, 0, s)
            put(x, 7, s)
        for y in range(8):
            put(0, y, s)
            put(7, y, s)
        for x in range(2, 6):
            for y in range(2, 6):
                put(x, y, s * 0.18)
    elif state == "done":  # 3 s surge then warm steady (charge-complete mirror)
        s = 0.55 + 0.45 * math.sin(2 * math.pi * t / 1.2) if t < 3.0 else WARM_WHITE_CAP
        for x in range(1, 7):
            for y in range(1, 7):
                put(x, y, s * (0.7 if x in (1, 6) or y in (1, 6) else 1.0))
    elif state == "error":  # red double-blink each 1.2 s, dark between
        phase = t % 1.2
        if phase < 0.15 or 0.3 < phase < 0.45:
            for x in range(8):
                for y in range(8):
                    put(x, y, 0.8 if 2 <= x <= 5 and 2 <= y <= 5 else 0.35)
    elif state == "building":  # column height = progress, crest shimmers
        height = max(0.0, min(1.0, progress)) * 8.0
        for row in range(8):
            fill = max(0.0, min(1.0, height - row))
            if fill <= 0:
                continue
            shimmer = 0.85 + 0.15 * math.sin(2 * math.pi * t / 0.8)
            for x in range(2, 6):
                put(x, 7 - row, fill * shimmer * (1.0 if x in (3, 4) else 0.5))
    return bytes(buf)


def render_state(state: str, t: float, progress: float = 0.0) -> bytes:
    return _frame(state, t, progress)


# Per-column rain parameters (speed factor, phase, activation order).
_RAIN = [(1.15, 0.0, 0), (0.85, 3.1, 4), (1.35, 1.7, 2), (1.0, 5.2, 6),
         (1.5, 0.9, 1), (0.75, 4.4, 7), (1.25, 2.6, 3), (0.95, 6.0, 5)]


def render_typing(t: float, heat: float) -> bytes:
    """Matrix rain whose density/speed/head brightness follow heat.

    heat 0: two sparse slow columns. heat 1: all eight columns, fast,
    bright cold-white-green heads, long emerald tails. Column gains
    rise monotonically with heat so mean brightness is monotonic.
    """
    heat = max(0.0, min(1.0, heat))
    buf = bytearray(192)
    speed = 1.2 + 4.3 * heat          # rows per second
    tail = 2.0 + 3.5 * heat           # tail length, rows
    head_gain = 0.35 + 0.65 * heat
    for x, (sfac, phase, order) in enumerate(_RAIN):
        # Column activates smoothly as heat passes its threshold.
        gain = max(0.0, min(1.0, (heat * 8.0 - order + 1.5) / 1.5))
        if gain <= 0.0:
            continue
        span = 8.0 + tail
        head = (t * speed * sfac + phase) % span - 1.0
        for y in range(8):
            dist = head - y
            if dist < -1.0 or dist >= tail:
                continue
            if dist < 0:  # sub-pixel leading edge
                env = (1.0 + dist) ** 2
                r, g, b = 165 * env, 255 * env, 195 * env
            else:
                u = math.exp(-3.0 * dist / tail)
                head_mix = max(0.0, 1.0 - dist / 1.4) ** 2
                r = 165 * head_mix * u + 8 * u
                g = 255 * u
                b = 195 * head_mix * u + 20 * u
            scale = gain * head_gain
            i = (y * 8 + x) * 3
            buf[i] = max(0, min(255, int(round(r * scale))))
            buf[i + 1] = max(0, min(255, int(round(g * scale))))
            buf[i + 2] = max(0, min(255, int(round(b * scale))))
    return bytes(buf)


def _system_frame(t: float, progress: float, payload: dict) -> bytes:
    from host.mac_status import render_dashboard
    return render_dashboard(
        payload.get("cpu", 0.0), payload.get("mem", 0.0),
        payload.get("therm", 0.0), t)


def register_all() -> None:
    for state in STATES:
        register_renderer(
            state,
            lambda t, p, payload, s=state: _frame(s, t, p))
    register_renderer("system", _system_frame)
    register_renderer("typing", lambda t, p, payload: render_typing(t, p))


register_all()


def night_modulate(frame: bytes, hour: float) -> bytes:
    """Global day/night modulation (v2 night semantics).

    Night (22:00-07:00) caps brightness at ~15% with a warm shift;
    30-minute ramps at both ends. Daytime returns the frame unchanged.
    """
    h = hour % 24.0
    # night amount 0..1
    if h >= 22.5 or h < 6.5:
        night = 1.0
    elif h >= 22.0:
        night = (h - 22.0) * 2.0
    elif h < 7.0:
        night = (7.0 - h) * 2.0
    else:
        night = 0.0
    if night <= 0.0:
        return frame
    cap = 1.0 - night * 0.85            # -> 0.15 at full night
    gains = (cap, cap * (1.0 - 0.15 * night), cap * (1.0 - 0.4 * night))
    return bytes(max(0, min(255, int(round(v * gains[i % 3]))))
                 for i, v in enumerate(frame))
