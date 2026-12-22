"""Typing heatmap: heat model, render density, arbitration, fake sampler."""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from host.ambient.core import Arbiter, Signal
from host.ambient.render import render_typing
from host.ambient.typing import HeatModel, TypingSource


def _feed(model, keys_at, until, step=0.1):
    """Simulate polls; idle = time since last key in keys_at."""
    t = 0.0
    heat = 0.0
    while t <= until:
        past = [k for k in keys_at if k <= t]
        idle = t - past[-1] if past else t + 100.0
        heat = model.update(t, idle)
        t += step
    return heat


def test_heat_rises_with_typing_and_caps():
    m = HeatModel()
    heat = _feed(m, [i * 0.25 for i in range(40)], until=10.0)
    assert heat > 0.7
    assert heat <= 1.0
    assert m.keys >= 30


def test_heat_decays_after_stop():
    m = HeatModel()
    hot = _feed(m, [i * 0.25 for i in range(20)], until=5.0)
    # No more keys: idle keeps growing.
    t = 5.1
    while t <= 17.0:
        heat = m.update(t, t - 4.75)
        t += 0.1
    assert heat < hot * math.exp(-12.0 / m.tau) * 1.5
    assert heat < 0.15


def test_slow_typing_stays_cool():
    m = HeatModel()
    heat = _feed(m, [0.0, 3.0, 6.0], until=6.5)
    assert heat < 0.2


def test_render_density_monotonic_in_heat():
    means = []
    for heat in (0.0, 0.25, 0.5, 0.75, 1.0):
        frames = [render_typing(t / 10.0, heat) for t in range(30)]
        means.append(sum(sum(f) for f in frames) / len(frames))
    assert means == sorted(means)
    assert means[-1] > means[0] * 3


def test_arbitration_typing_between_system_and_thinking():
    arb = Arbiter()
    typing = Signal("typing", "typing", progress=0.8, timestamp=10.0)
    system = Signal("system", "system", timestamp=10.0)
    thinking = Signal("agent", "thinking", timestamp=10.0)
    assert arb.decide([typing, system], 10.0).state == "typing"
    assert arb.decide([typing, thinking], 10.0).state == "thinking"


def test_fake_sampler_end_to_end():
    state = {"idle": 100.0}
    src = TypingSource(sampler=lambda: state["idle"])
    assert src.poll(0.0) is None          # no typing yet
    sig = None
    for i in range(1, 60):                # key every 0.25 s, poll 0.1 s
        t = i * 0.1
        state["idle"] = t % 0.25
        sig = src.poll(t) or sig
    assert sig is not None and sig.state == "typing"
    assert sig.progress > 0.5
    assert sig.payload["rate_per_min"] > 60


def test_unavailable_sampler_silent():
    src = TypingSource(sampler=None)
    if sys.platform != "darwin":
        assert not src.available
        assert src.poll(0.0) is None
