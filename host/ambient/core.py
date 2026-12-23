"""Ambient daemon core: signals, priority arbitration, renderer registry.

A StateSource polls at low frequency and returns a Signal (or None).
The Arbiter picks the highest-priority live signal; the daemon renders
it at 20 fps through the renderer registry, cross-fading state changes.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol

# Priority bands: error > waiting > done (time-boxed) > active work
# > ambient dashboard > idle ember.
PRIORITY = {
    "error": 100,
    "waiting_input": 90,
    "done": 80,
    "thinking": 60,
    "building": 60,
    "typing": 40,   # covers system backdrop, yields to agent work
    "unknown": 25,  # telemetry known-then-stale; above backdrop
    "system": 20,
    "idle": 10,
}


@dataclass
class Signal:
    kind: str                      # source kind, e.g. "agent" / "system"
    state: str                     # renderer key, e.g. "thinking"
    priority: int = 0              # 0 -> derive from PRIORITY[state]
    progress: float = 0.0          # 0..1 where meaningful
    ttl: Optional[float] = None    # seconds from timestamp; None = until replaced
    timestamp: float = field(default_factory=time.time)
    payload: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.priority:
            self.priority = PRIORITY.get(self.state, 30)
        self.progress = max(0.0, min(1.0, self.progress))

    def expired(self, now: float) -> bool:
        return self.ttl is not None and now - self.timestamp > self.ttl


class StateSource(Protocol):
    """Low-frequency poll; return None when the source has nothing to say."""

    def poll(self, now: float) -> Optional[Signal]:
        ...


class Arbiter:
    """Pick the highest-priority unexpired signal; ties go to the newest."""

    def __init__(self, sources=()):
        self.sources = list(sources)

    def add(self, source: StateSource) -> None:
        self.sources.append(source)

    def decide(self, signals, now: float) -> Optional[Signal]:
        live = [s for s in signals if s is not None and not s.expired(now)]
        if not live:
            return None
        return max(live, key=lambda s: (s.priority, s.timestamp))


# Renderer registry: state -> pure fn(t_seconds_in_state, progress, payload)
Renderer = Callable[[float, float, dict], bytes]
_RENDERERS: dict[str, Renderer] = {}


def register_renderer(state: str, fn: Renderer) -> None:
    _RENDERERS[state] = fn


def get_renderer(state: str) -> Optional[Renderer]:
    return _RENDERERS.get(state)


def registered_states() -> list[str]:
    return sorted(_RENDERERS)


def blend(a: bytes, b: bytes, frac: float) -> bytes:
    """Cross-fade two 192-byte frames; frac 0 -> a, 1 -> b."""
    f = max(0.0, min(1.0, frac))
    return bytes(int(x + (y - x) * f + 0.5) for x, y in zip(a, b))


class CrossFader:
    """~400 ms cross-fade on state change (continuity principle).

    The previous signal keeps rendering during the fade so motion does
    not freeze; only the mix ratio moves.
    """

    def __init__(self, fade_s: float = 0.4):
        self.fade_s = fade_s
        self.current: Optional[Signal] = None
        self.previous: Optional[Signal] = None
        self.changed_at: float = 0.0
        self.state_since: float = 0.0
        self.prev_since: float = 0.0

    def update(self, signal: Optional[Signal], now: float) -> None:
        key = (signal.kind, signal.state) if signal else None
        cur = (self.current.kind, self.current.state) if self.current else None
        if key != cur:
            self.previous = self.current
            self.prev_since = self.state_since
            self.current = signal
            self.changed_at = now
            self.state_since = now
        elif signal is not None:
            self.current = signal  # refresh progress/payload, keep phase

    def render(self, now: float) -> bytes:
        frame = self._render_one(self.current, now, self.state_since)
        if self.previous is not None and self.fade_s > 0:
            frac = (now - self.changed_at) / self.fade_s
            if frac < 1.0:
                prev = self._render_one(self.previous, now, self.prev_since)
                return blend(prev, frame, frac)
            self.previous = None
        return frame

    @staticmethod
    def _render_one(signal: Optional[Signal], now: float, since: float) -> bytes:
        if signal is None:
            fn = get_renderer("idle")
            return fn(now, 0.0, {}) if fn else bytes(192)
        fn = get_renderer(signal.state) or get_renderer("idle")
        if fn is None:
            return bytes(192)
        return fn(max(0.0, now - since), signal.progress, signal.payload)
