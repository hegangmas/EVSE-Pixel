"""Split-zone dual-agent display: render_split + daemon arbitration."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from host.ambient import AmbientDaemon, Signal  # noqa: E402
from host.ambient.render import (  # noqa: E402
    NO_QUOTA, overlay_dispatch, overlay_quota_split, render_split,
    render_state)


def px(frame, x, y):
    i = (y * 8 + x) * 3
    return tuple(frame[i:i + 3])


def sig(kind, state, ts=100.0, **kw):
    return Signal(kind, state, timestamp=ts, **kw)


# --- render_split ---------------------------------------------------

def test_both_thinking_identity_tints():
    f = render_split(sig("codex", "thinking"),
                     sig("antigravity", "thinking"), t=0.9)
    left = px(f, 1, 3)
    right = px(f, 6, 3)
    assert left[2] > left[1] > left[0]          # sky blue dominant
    assert right[0] > right[1] and right[2] > right[1]  # magenta
    # seam columns (3, 4) are strictly dark and symmetric
    assert px(f, 3, 3) == (0, 0, 0)
    assert px(f, 4, 3) == (0, 0, 0)
    assert px(f, 0, 3) == px(f, 2, 3)
    assert px(f, 5, 3) == px(f, 7, 3)


def test_idle_zone_ember_tinted_and_none_ok():
    f = render_split(sig("codex", "thinking"), None, t=1.0)
    ember = px(f, 6, 7)
    assert ember[0] > ember[1]                  # magenta ember, dim
    assert sum(ember) < 140
    assert px(f, 6, 2) == (0, 0, 0)             # upper zone dark


def test_waiting_and_error_take_over_full_frame():
    f = render_split(sig("codex", "thinking"),
                     sig("antigravity", "waiting_input"), t=0.4)
    assert f == render_state("waiting_input", 0.4)
    f = render_split(sig("codex", "error"),
                     sig("antigravity", "thinking"), t=0.05)
    assert f == render_state("error", 0.05)


def test_takeover_priority_error_over_waiting_newest_same_state():
    f = render_split(sig("codex", "waiting_input", ts=200.0),
                     sig("antigravity", "error", ts=100.0), t=0.05)
    assert f == render_state("error", 0.05)     # error wins though older
    # same state: newest wins, its backlog dots show
    f = render_split(
        sig("codex", "waiting_input", ts=100.0, payload={"backlog": 1}),
        sig("antigravity", "waiting_input", ts=200.0,
            payload={"backlog": 3}), t=0.4)
    assert px(f, 3, 1) == (255, 240, 210)       # third backlog dot


def test_done_fills_zone_warm_not_tinted():
    f = render_split(sig("codex", "thinking"),
                     sig("antigravity", "done"), t=4.0)
    for x in (5, 6, 7):  # x=4 is the dimmed seam column
        r, g, b = px(f, x, 3)
        assert r > g > b                        # warm white, not magenta
        assert r > 40                           # filled, not centre-only
    assert px(f, 1, 3)[2] > px(f, 1, 3)[0]      # left still sky


def test_session_dots_capped_at_three():
    f = render_split(sig("codex", "thinking", payload={"sessions": 5}),
                     sig("antigravity", "thinking",
                         payload={"sessions": 2}), t=0.9)
    assert px(f, 0, 0) == px(f, 2, 0) == (255, 245, 220)
    assert px(f, 3, 0) == (0, 0, 0)             # seam stays dark
    assert px(f, 4, 0) == (0, 0, 0)             # seam stays dark
    assert px(f, 5, 0) == px(f, 6, 0) == (255, 245, 220)
    assert px(f, 7, 0) != (255, 245, 220)
    f = render_split(sig("codex", "thinking"),
                     sig("antigravity", "thinking"), t=0.9)
    assert px(f, 0, 0) != (255, 245, 220)       # no count, no dots


def test_quota_split_pixels():
    base = bytes(192)
    f = overlay_quota_split(base, 100.0, 25.0)
    assert px(f, 0, 7) == px(f, 3, 7)           # left full, uniform
    r, g, b = px(f, 0, 7)
    assert g > r and g < 110                    # dim desaturated green
    assert sum(px(f, 4, 7)) > sum(px(f, 7, 7))  # right mostly drained
    assert px(f, 4, 7)[0] > px(f, 4, 7)[1]     # yellow band at 25%
    f = overlay_quota_split(base, NO_QUOTA, None)
    assert px(f, 0, 7) == (0, 0, 0)             # no data: untouched
    assert px(f, 4, 7) == (28, 28, 28)          # stale: grey unknown
    f = overlay_quota_split(base, 10.0, NO_QUOTA)
    assert px(f, 0, 7)[0] > 2 * px(f, 0, 7)[1]  # red band under 20%


def test_dispatch_sweep_direction():
    base = render_split(sig("codex", "thinking"),
                        sig("antigravity", "thinking"), t=0.9)
    early = overlay_dispatch(base, 0.1, "dispatch")
    late = overlay_dispatch(base, 0.7, "dispatch")
    assert sum(px(early, 1, 4)) > sum(px(base, 1, 4))
    assert sum(px(late, 6, 4)) > sum(px(base, 6, 4))
    assert sum(px(late, 1, 4)) == sum(px(base, 1, 4))
    receipt = overlay_dispatch(base, 0.1, "receipt")
    assert sum(px(receipt, 6, 4)) > sum(px(base, 6, 4))  # reversed


# --- daemon arbitration ---------------------------------------------

class FakeSource:
    def __init__(self, signal=None, zone=None, overlay=None):
        self.signal = signal
        self.zone = zone
        self._overlay = overlay

    def poll(self, now):
        return self.signal

    def overlay(self, now):
        return self._overlay or {}


def split_daemon(left_sig, right_sig, extra=(), left_ov=None,
                 right_ov=None):
    sources = [FakeSource(left_sig, "left", left_ov),
               FakeSource(right_sig, "right", right_ov), *extra]
    return AmbientDaemon(sources=sources, clock=None, poll_interval=0.5)


def test_daemon_split_both_thinking():
    d = split_daemon(sig("codex", "thinking", ts=1000.0),
                     sig("antigravity", "thinking", ts=1000.0))
    f = d.step(1000.0)
    f = d.step(1000.9)                          # past cross-fade
    assert px(f, 1, 3)[2] > px(f, 1, 3)[0]
    assert px(f, 6, 3)[0] > px(f, 6, 3)[1]


def test_daemon_decision_waiting_takes_over_with_backlog():
    events = FakeSource(sig("events", "waiting_input", ts=1000.0,
                            payload={"backlog": 2}))
    d = split_daemon(sig("codex", "thinking", ts=1000.0),
                     sig("antigravity", "thinking", ts=1000.0),
                     extra=[events])
    d.step(1000.0)
    f = d.step(1000.4)                          # pulse peak phase
    assert px(f, 0, 0)[0] > 200                 # amber ring corner
    assert px(f, 2, 1) == (255, 240, 210)       # backlog dot 2


def test_daemon_quota_per_zone_and_generic_fills_missing():
    d = split_daemon(sig("codex", "thinking", ts=1000.0),
                     sig("antigravity", "thinking", ts=1000.0),
                     right_ov={"quota_pct": 38.0})
    d.step(1000.0)
    f = d.step(1001.0)
    assert px(f, 4, 7)[0] > px(f, 4, 7)[1]     # right yellow bar
    # generic inbox quota fills the left zone that has none
    inbox = FakeSource(None, overlay={"quota_pct": 90.0})
    d = split_daemon(sig("codex", "thinking", ts=1000.0),
                     sig("antigravity", "thinking", ts=1000.0),
                     extra=[inbox], right_ov={"quota_pct": 38.0})
    d.step(1000.0)
    f = d.step(1001.0)
    assert px(f, 0, 7)[1] > px(f, 0, 7)[0]     # left green from inbox
    assert px(f, 4, 7)[0] > px(f, 4, 7)[1]     # right keeps its own


def test_daemon_single_zone_source_keeps_full_frame():
    # Only Codex enabled: byte-identical to the pre-split renderer.
    d = AmbientDaemon(
        sources=[FakeSource(sig("codex", "thinking", ts=1000.0), "left")],
        clock=None, poll_interval=0.5)
    d.step(1000.0)
    f = d.step(1001.0)
    assert f == render_state("thinking", 1.0)
    d = AmbientDaemon(
        sources=[FakeSource(sig("antigravity", "thinking", ts=1000.0),
                            "right")],
        clock=None, poll_interval=0.5)
    d.step(1000.0)
    assert d.step(1001.0) == render_state("thinking", 1.0)


def test_daemon_takeover_returns_to_split():
    right = FakeSource(sig("antigravity", "waiting_input", ts=1000.0),
                       "right")
    d = AmbientDaemon(
        sources=[FakeSource(sig("codex", "thinking", ts=1000.0), "left"),
                 right],
        clock=None, poll_interval=0.5)
    d.step(1000.0)
    f = d.step(1000.4)                          # pulse peak phase
    assert px(f, 0, 0)[0] > 200                 # takeover amber
    right.signal = sig("antigravity", "thinking", ts=1002.0)
    d.step(1002.0)
    f = d.step(1003.0)
    assert px(f, 6, 3)[0] > px(f, 6, 3)[1]     # back to magenta zone
    assert px(f, 1, 3)[2] > px(f, 1, 3)[0]
