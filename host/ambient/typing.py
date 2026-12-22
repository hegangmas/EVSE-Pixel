"""Typing heatmap source: keystroke rhythm only, never key content.

Sampling uses CoreGraphics CGEventSourceSecondsSinceLastEventType,
which reports only how long ago the last key-down happened. No key
codes, no characters, no event tap: the heat model sees timestamps of
"a key was pressed" and nothing else. Opt-in via --typing.
"""
from __future__ import annotations

import math
import sys
from typing import Callable, Optional

from .core import Signal

# Heat model parameters.
HEAT_GAIN = 0.08        # heat added per detected keystroke
HEAT_TAU_S = 6.0        # exponential decay time constant, seconds
HEAT_THRESHOLD = 0.04   # below this the source stays silent (system shows)
# Steady state at r keys/s: heat = r * GAIN * TAU -> r = heat / 0.48.
# heat 1.0 ~= 2.1 keys/s sustained (~125 keys/min, fast typing).


class HeatModel:
    """Pure heat model: feed (now, seconds_since_last_key) samples.

    A new keystroke is detected when the idle interval resets
    (shrinks versus the previous sample by more than elapsed time
    explains). Heat rises per keystroke, decays exponentially,
    capped at 1.0.
    """

    def __init__(self, gain: float = HEAT_GAIN, tau: float = HEAT_TAU_S):
        self.gain = gain
        self.tau = tau
        self.heat = 0.0
        self.keys = 0
        self._last_now: Optional[float] = None
        self._last_idle: Optional[float] = None

    def update(self, now: float, idle_s: float) -> float:
        if self._last_now is not None:
            dt = max(0.0, now - self._last_now)
            self.heat *= math.exp(-dt / self.tau)
            # Expected idle if no key: last_idle + dt. A materially
            # smaller idle means at least one key landed; estimate the
            # count from how much idle time vanished is unreliable, so
            # count one per poll interval at most (poll ~0.5 s would
            # undercount bursts; daemon polls typing faster, see CLI).
            if idle_s < self._last_idle + dt - 0.02:
                self.keys += 1
                self.heat = min(1.0, self.heat + self.gain)
        self._last_now = now
        self._last_idle = idle_s
        return self.heat

    @property
    def rate_per_min(self) -> float:
        """Estimated sustained keystroke rate from current heat."""
        return self.heat / (self.gain * self.tau) * 60.0


def _macos_idle_sampler() -> Optional[Callable[[], float]]:
    """ctypes sampler for seconds since last key-down, or None."""
    if sys.platform != "darwin":
        return None
    try:
        import ctypes
        cg = ctypes.CDLL(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        fn = cg.CGEventSourceSecondsSinceLastEventType
        fn.restype = ctypes.c_double
        fn.argtypes = [ctypes.c_int32, ctypes.c_uint32]
    except Exception:
        return None
    HID_SYSTEM_STATE = 1   # kCGEventSourceStateHIDSystemState
    KEY_DOWN = 10          # kCGEventKeyDown

    def sample() -> float:
        return float(fn(HID_SYSTEM_STATE, KEY_DOWN))

    return sample


class TypingSource:
    """Signal(state="typing", progress=heat) while the user types.

    sampler: callable returning seconds since last key-down; injected
    in tests. Default: CoreGraphics on macOS, silent elsewhere.
    """

    def __init__(self, sampler: Optional[Callable[[], float]] = None,
                 model: Optional[HeatModel] = None):
        self._sampler = sampler if sampler is not None else _macos_idle_sampler()
        self.model = model or HeatModel()

    @property
    def available(self) -> bool:
        return self._sampler is not None

    def poll(self, now: float) -> Optional[Signal]:
        if self._sampler is None:
            return None
        try:
            idle = float(self._sampler())
        except Exception:
            return None
        heat = self.model.update(now, idle)
        if heat < HEAT_THRESHOLD:
            return None
        return Signal("typing", "typing", progress=heat, timestamp=now,
                      payload={"heat": heat,
                               "rate_per_min": self.model.rate_per_min})
