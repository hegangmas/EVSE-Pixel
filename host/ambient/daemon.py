"""Ambient daemon loop: poll sources, arbitrate, render 20 fps, push."""
from __future__ import annotations

import time
from typing import Callable, Optional

from .core import Arbiter, CrossFader, blend
from .render import NO_QUOTA, overlay_dispatch, overlay_quota, render_split
from .sources import AgentStateFileSource, ClockSource, SystemSource


_UNSET = object()


class AmbientDaemon:
    """Single-winner arbitration by default.

    Split-zone mode engages when both a left-zone source (Codex) and
    a right-zone source (Antigravity) are present: each zone renders
    its own state, waiting/error (from any source, decision events
    included) or a non-zone done takes over the full frame, and the
    cross-fade runs once on the composed frame.
    """

    def __init__(self, sources=None, clock=_UNSET,
                 send: Optional[Callable[[bytes], None]] = None,
                 fps: float = 20.0, poll_interval: float = 0.5):
        self.sources = sources if sources is not None else [
            AgentStateFileSource(), SystemSource()]
        self.arbiter = Arbiter(self.sources)
        self.clock = ClockSource() if clock is _UNSET else clock
        self.send = send
        self.fps = fps
        self.poll_interval = poll_interval
        self.fader = CrossFader()
        self.frames_sent = 0
        self._signals: list = []
        self._overlays: list = []
        self._paired_overlays: list = []
        self._next_poll = 0.0
        # Split-zone scene state (unused in single-winner mode).
        self._scene = None        # (key, render_fn)
        self._prev_scene = None
        self._scene_changed_at = 0.0
        self._zone_since = {"left": 0.0, "right": 0.0}
        self._zone_state = {"left": None, "right": None}

    # -- split-zone helpers -----------------------------------------
    def _zone_sources(self):
        left = next((s for s in self.sources
                     if getattr(s, "zone", None) == "left"), None)
        right = next((s for s in self.sources
                      if getattr(s, "zone", None) == "right"), None)
        return left, right

    def _split_quotas(self, paired_overlays):
        """(left_pct, right_pct): float, None=stale, NO_QUOTA=no data.

        A generic quota overlay (event inbox) fills whichever zone
        has no quota of its own; both zones if neither has one.
        """
        quotas = {"left": NO_QUOTA, "right": NO_QUOTA}
        generic = NO_QUOTA
        for src, overlay in paired_overlays:
            if "quota_pct" not in overlay:
                continue
            zone = getattr(src, "zone", None)
            if zone in quotas:
                quotas[zone] = overlay["quota_pct"]
            else:
                generic = overlay["quota_pct"]
        if generic is not NO_QUOTA:
            for zone in quotas:
                if quotas[zone] is NO_QUOTA:
                    quotas[zone] = generic
        return quotas["left"], quotas["right"]

    def _split_frame(self, paired, paired_overlays, now):
        """Composed split/takeover frame, cross-faded as one picture."""
        by_zone = {}
        others = []
        for src, sig in paired:
            zone = getattr(src, "zone", None)
            if zone in ("left", "right"):
                by_zone[zone] = sig if sig is not None \
                    and not sig.expired(now) else None
            elif sig is not None and not sig.expired(now):
                others.append(sig)
        left, right = by_zone.get("left"), by_zone.get("right")
        for zone, sig in (("left", left), ("right", right)):
            state = sig.state if sig is not None else "idle"
            if state != self._zone_state[zone]:
                self._zone_state[zone] = state
                self._zone_since[zone] = now
        left_q, right_q = self._split_quotas(paired_overlays)

        # Full-frame takeover: waiting/error from any source
        # (decision events included), or a non-zone done.  Zone
        # waiting/error is handled inside render_split; a non-zone
        # candidate must outrank it to win here.
        zone_take = [s for s in (left, right) if s is not None
                     and s.state in ("waiting_input", "error")]
        zone_rank = max(((s.priority, s.timestamp) for s in zone_take),
                        default=None)
        cands = [s for s in others if s.priority >= 80]
        winner = max(cands, key=lambda s: (s.priority, s.timestamp),
                     default=None)
        if winner is not None and (zone_rank is None or
                                   (winner.priority, winner.timestamp)
                                   >= zone_rank):
            key = ("full", winner.kind, winner.state)
            since = self._scene[2] if self._scene and \
                self._scene[0] == key else now

            def render(at, winner=winner, since=since):
                from .core import get_renderer
                fn = get_renderer(winner.state) or get_renderer("idle")
                frame = fn(max(0.0, at - since), winner.progress,
                           winner.payload)
                from .render import overlay_quota_split
                return overlay_quota_split(frame, left_q, right_q)
            scene = (key, render, since)
        else:
            key = ("split",
                   left.state if left else "idle",
                   right.state if right else "idle")
            ls, rs = self._zone_since["left"], self._zone_since["right"]

            def render(at, left=left, right=right, ls=ls, rs=rs):
                return render_split(
                    left, right,
                    left_t=max(0.0, at - ls), right_t=max(0.0, at - rs),
                    left_quota=left_q, right_quota=right_q)
            scene = (key, render, now)
        if self._scene is None or self._scene[0] != scene[0]:
            self._prev_scene = self._scene
            self._scene_changed_at = now
        self._scene = scene
        frame = scene[1](now)
        if self._prev_scene is not None:
            frac = (now - self._scene_changed_at) / 0.4
            if frac < 1.0:
                frame = blend(self._prev_scene[1](now), frame, frac)
            else:
                self._prev_scene = None
        return frame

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
            # Overlay channel: quota bar / dispatch sweep from sources
            # that provide overlay(now); never preempts state.
            self._overlays = []
            self._paired_overlays = []
            for src in self.sources:
                overlay = getattr(src, "overlay", None)
                if overlay is not None:
                    try:
                        result = overlay(now)
                    except Exception:
                        continue
                    self._overlays.append(result)
                    self._paired_overlays.append((src, result))
        left_src, right_src = self._zone_sources()
        if left_src is not None and right_src is not None:
            paired = list(zip(self.sources, self._signals))
            frame = self._split_frame(paired, self._paired_overlays, now)
        else:
            signal = self.arbiter.decide(self._signals, now)
            self.fader.update(signal, now)
            frame = self.fader.render(now)
            quota_pcts = [o["quota_pct"] for o in self._overlays
                          if "quota_pct" in o]
            if quota_pcts:
                known = [p for p in quota_pcts if p is not None]
                frame = overlay_quota(frame, min(known) if known else None)
        for o in self._overlays:
            if "dispatch_at" in o:
                frame = overlay_dispatch(
                    frame, now - o["dispatch_at"],
                    o.get("dispatch_kind", "dispatch"))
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
        while True:
            now = time.monotonic()
            if seconds > 0 and now - t0 >= seconds:
                break
            # Signal timestamps are wall-clock; render phase uses the
            # same clock so done-ttl/staleness line up.
            self.step(time.time())
            time.sleep(interval)
        return self.frames_sent
