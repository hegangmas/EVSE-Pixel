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


UNKNOWN_COLOUR = (120, 120, 120)  # grey: telemetry stale, not idle


def _frame(state: str, t: float, progress: float, payload: dict = None) -> bytes:
    buf = bytearray(192)
    base = STATES.get(state, UNKNOWN_COLOUR)
    payload = payload or {}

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
        # Decision backlog: one bright dot per queued decision
        # (payload backlog>1), along the inner top row.
        backlog = int(payload.get("backlog", 1) or 1)
        for i in range(min(backlog, 6) if backlog > 1 else 0):
            put(1 + i, 1, 1.0, (255, 240, 210))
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
    elif state == "unknown":  # grey slow breath, centre 2x2: distinct
        # from idle ember (warm, bottom rows) -- "we lost telemetry"
        s = 0.10 + 0.10 * (0.5 + 0.5 * math.sin(2 * math.pi * t / 4.0))
        for x in (3, 4):
            for y in (3, 4):
                put(x, y, s)
    return bytes(buf)


def overlay_quota(frame: bytes, remaining_pct) -> bytes:
    """Quota bar on the bottom row; never preempts the state picture.

    Width = remaining fraction of 8 px, colour green->yellow->red as
    the pool drains.  remaining_pct None (known but stale) draws two
    dim grey pixels: unknown, not zero and not full.
    """
    buf = bytearray(frame)
    if remaining_pct is None:
        for x in (0, 1):
            i = (7 * 8 + x) * 3
            buf[i:i + 3] = bytes((36, 36, 36))
        return bytes(buf)
    pct = max(0.0, min(100.0, float(remaining_pct)))
    width = int(round(pct / 100.0 * 8))
    if pct >= 50:      # green -> yellow
        u = (pct - 50) / 50.0
        colour = (int(255 * (1 - u)), 220, 40)
    else:              # yellow -> red
        u = pct / 50.0
        colour = (255, int(220 * u), 30)
    for x in range(8):
        i = (7 * 8 + x) * 3
        buf[i:i + 3] = bytes(colour if x < width else (12, 12, 12))
    return bytes(buf)


def overlay_dispatch(frame: bytes, age: float,
                     kind: str = "dispatch") -> bytes:
    """Transient sweep for a dispatch/receipt handoff event.

    A bright column crosses left->right over 0.8 s (receipt travels
    right->left); outside that window the frame is unchanged.
    """
    if age < 0 or age > 0.8:
        return frame
    pos = age / 0.8 * 7.0
    if kind == "receipt":
        pos = 7.0 - pos
    buf = bytearray(frame)
    for x in range(8):
        gain = max(0.0, 1.0 - abs(x - pos))
        if gain <= 0:
            continue
        for y in range(8):
            i = (y * 8 + x) * 3
            for c, v in enumerate((180, 220, 255)):
                buf[i + c] = max(buf[i + c], int(v * gain))
    return bytes(buf)


def render_state(state: str, t: float, progress: float = 0.0) -> bytes:
    return _frame(state, t, progress)


# --- Split-zone dual-agent rendering --------------------------------
# Left zone = Codex (sky blue), right zone = Antigravity (magenta),
# palette B chosen from the split preview.  Identity colour tints only
# thinking/idle/building; waiting (amber), error (red) and done (warm
# white) keep their state semantics and are never tinted.  Waiting or
# error in either zone takes over the full frame.
IDENTITY = {
    "codex": (50, 160, 255),
    "antigravity": (240, 80, 200),
}
LEFT_IDENTITY = IDENTITY["codex"]
RIGHT_IDENTITY = IDENTITY["antigravity"]

# Sentinel: this zone has no quota data at all (draw nothing), as
# opposed to None = quota known but stale (draw grey unknown).
NO_QUOTA = object()

# Split quota bar palette (preview v2): desaturated and dim so the bar
# stays background until it turns yellow/red.
_QUOTA_COLOURS = ((50, (70, 150, 95)), (20, (190, 140, 45)),
                  (0, (200, 55, 45)))


def _zone_pixels(buf: bytearray, x0: int, state: str, t: float,
                 progress: float, identity) -> None:
    """Render one 4-column zone (x0..x0+3) into buf in place."""
    def put(x, y, scale, colour):
        i = (y * 8 + x) * 3
        for c in range(3):
            buf[i + c] = max(0, min(255, int(round(colour[c] * scale))))

    if state == "thinking":  # upward flow, identity-tinted
        for y in range(8):
            row = 7 - y
            wave = 0.44 + 0.56 * (0.5 + 0.5 * math.sin(
                2 * math.pi * (row / 8.0 - t / 2.4)))
            for dx in range(4):
                edge = 0.55 if dx in (0, 3) else 1.0
                put(x0 + dx, y, wave * edge * 0.85, identity)
    elif state == "building":  # column height = progress, identity
        height = max(0.0, min(1.0, progress)) * 8.0
        for row in range(8):
            fill = max(0.0, min(1.0, height - row))
            if fill <= 0:
                continue
            shimmer = 0.85 + 0.15 * math.sin(2 * math.pi * t / 0.8)
            for dx in range(4):
                put(x0 + dx, 7 - row,
                    fill * shimmer * (1.0 if dx in (1, 2) else 0.5),
                    identity)
    elif state == "done":  # warm white fills the whole zone (not just
        # the centre, which read too dim at half width); surge then cap
        s = 0.55 + 0.45 * math.sin(2 * math.pi * t / 1.2) \
            if t < 3.0 else WARM_WHITE_CAP
        for dx in range(4):
            for y in range(7):
                put(x0 + dx, y,
                    s * (0.7 if dx in (0, 3) or y == 0 else 1.0),
                    STATES["done"])
    elif state == "unknown":  # grey breath, zone centre
        s = 0.10 + 0.10 * (0.5 + 0.5 * math.sin(2 * math.pi * t / 4.0))
        for dx in (1, 2):
            for y in (3, 4):
                put(x0 + dx, y, s, UNKNOWN_COLOUR)
    else:  # idle / None / anything else: identity ember, bottom rows
        s = 0.18 + 0.07 * (0.5 + 0.5 * math.sin(2 * math.pi * t / 6.0))
        for dx in range(4):
            put(x0 + dx, 7, s, identity)
            put(x0 + dx, 6, s * 0.4, identity)


def overlay_quota_split(frame: bytes, left_pct=NO_QUOTA,
                        right_pct=NO_QUOTA) -> bytes:
    """Per-zone quota bars on the bottom row, 4 cells each.

    Each side: a float pct, None for known-but-stale (dim grey), or
    NO_QUOTA for no data (leave the zone's bottom row untouched).
    Lit cells at ~0.56 strength, unlit track at ~0.06.
    """
    buf = bytearray(frame)
    for x0, pct in ((0, left_pct), (4, right_pct)):
        if pct is NO_QUOTA:
            continue
        if pct is None:
            for dx in range(4):
                i = (7 * 8 + x0 + dx) * 3
                buf[i:i + 3] = bytes((28, 28, 28)) if dx < 2 \
                    else bytes((8, 8, 8))
            continue
        pct = max(0.0, min(100.0, float(pct)))
        colour = next(c for floor, c in _QUOTA_COLOURS if pct > floor) \
            if pct > 0 else _QUOTA_COLOURS[-1][1]
        lit = pct / 100.0 * 4.0
        for dx in range(4):
            s = max(0.0, min(1.0, lit - dx))
            i = (7 * 8 + x0 + dx) * 3
            for c in range(3):
                buf[i + c] = int(round(colour[c] * (0.06 + 0.5 * s)))
    return bytes(buf)


def _takeover(left, right):
    """(signal, side) if either zone demands the full frame.

    error > waiting_input; same state, newest timestamp wins.
    """
    cands = [(sig, side) for sig, side in ((left, "left"), (right, "right"))
             if sig is not None and sig.state in ("waiting_input", "error")]
    if not cands:
        return None
    return max(cands, key=lambda p: (p[0].state == "error",
                                      p[0].timestamp))


def render_split(left, right, t: float = 0.0, left_t: float = None,
                 right_t: float = None, left_quota=NO_QUOTA,
                 right_quota=NO_QUOTA) -> bytes:
    """Compose the dual-agent split frame (pure function).

    left/right are Signal-like objects (state/progress/payload/
    timestamp) or None for an idle zone.  t is the shared phase;
    left_t/right_t override per zone (seconds in state).  Waiting or
    error in either zone renders that state full-frame instead.
    """
    lt = t if left_t is None else left_t
    rt = t if right_t is None else right_t
    take = _takeover(left, right)
    if take is not None:
        sig, side = take
        frame = _frame(sig.state, lt if side == "left" else rt,
                       sig.progress, sig.payload)
        return overlay_quota_split(frame, left_quota, right_quota)
    buf = bytearray(192)
    for sig, x0, phase, identity in (
            (left, 0, lt, LEFT_IDENTITY),
            (right, 4, rt, RIGHT_IDENTITY)):
        state = sig.state if sig is not None else "idle"
        progress = sig.progress if sig is not None else 0.0
        _zone_pixels(buf, x0, state, phase, progress, identity)
    # Centre seam: dim the two middle columns so zones read apart
    # through the frosted shell.
    for y in range(8):
        for x in (3, 4):
            i = (y * 8 + x) * 3
            for c in range(3):
                buf[i + c] = int(buf[i + c] * 0.25)
    # Session-count dots: up to 3 white dots per zone on the top row.
    for sig, x0 in ((left, 0), (right, 4)):
        if sig is None:
            continue
        try:
            n = int(sig.payload.get("sessions") or 0)
        except (TypeError, ValueError):
            n = 0
        for k in range(min(n, 3)):
            i = x0 + k
            buf[i * 3:i * 3 + 3] = bytes((255, 245, 220))
    return overlay_quota_split(bytes(buf), left_quota, right_quota)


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
            lambda t, p, payload, s=state: _frame(s, t, p, payload))
    register_renderer("unknown",
                      lambda t, p, payload: _frame("unknown", t, p, payload))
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
