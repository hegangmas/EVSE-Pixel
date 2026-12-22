"""Ambient daemon loop: poll sources, arbitrate, render 20 fps, push."""
from __future__ import annotations

import time
from typing import Callable, Optional

from .core import Arbiter, CrossFader
from .sources import AgentStateFileSource, ClockSource, SystemSource


class AmbientDaemon:
    def __init__(self, sources=None, clock: Optional[ClockSource] = None,
                 send: Optional[Callable[[bytes], None]] = None,
                 fps: float = 20.0, poll_interval: float = 0.5):
        self.sources = sources if sources is not None else [
            AgentStateFileSource(), SystemSource()]
        self.arbiter = Arbiter(self.sources)
        self.clock = clock if clock is not None else ClockSource()
        self.send = send
        self.fps = fps
        self.poll_interval = poll_interval
        self.fader = CrossFader()
        self.frames_sent = 0
        self._signals: list = []
        self._next_poll = 0.0

    def step(self, now: float) -> bytes:
        """One frame: poll if due, arbitrate, render, modulate, send."""
        if now >= self._next_poll:
            self._signals = []
            for src in self.sources:
                try:
                    self._signals.append(src.poll(now))
                except Exception:
                    self._signals.append(None)  # a bad source never kills the loop
            self._next_poll = now + self.poll_interval
        signal = self.arbiter.decide(self._signals, now)
        self.fader.update(signal, now)
        frame = self.fader.render(now)
        if self.clock is not None:
            frame = self.clock.modulate(frame, now)
        if self.send is not None:
            self.send(frame)
            self.frames_sent += 1
        return frame

    def run(self, seconds: float = 0.0) -> int:
        """Run the loop; seconds=0 means forever. Returns frames sent."""
        t0 = time.monotonic()
        interval = 1.0 / self.fps
        try:
            while True:
                now = time.monotonic()
                if seconds > 0 and now - t0 >= seconds:
                    break
                # Signal timestamps are wall-clock; render phase uses the
                # same clock so done-ttl/staleness line up.
                self.step(time.time())
                time.sleep(interval)
        except KeyboardInterrupt:
            pass
        return self.frames_sent
