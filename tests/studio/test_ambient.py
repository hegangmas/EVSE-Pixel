"""Ambient daemon framework tests (offline, Mock only)."""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from host.ambient import AmbientDaemon, Arbiter, Signal  # noqa: E402
from host.ambient.core import CrossFader, blend  # noqa: E402
from host.ambient.render import STATES, night_modulate, render_state  # noqa: E402
from host.ambient.sources import (  # noqa: E402
    AgentStateFileSource, ClockSource, write_agent_state)

NOW = 1_700_000_000.0


def test_arbitration_priority_order():
    arb = Arbiter()
    sigs = [Signal("agent", s, timestamp=NOW) for s in
            ("idle", "system", "thinking", "done", "waiting_input", "error")]
    assert arb.decide(sigs, NOW).state == "error"
    assert arb.decide(sigs[:-1], NOW).state == "waiting_input"
    assert arb.decide(sigs[:-2], NOW).state == "done"
    assert arb.decide(sigs[:-3], NOW).state == "thinking"
    assert arb.decide(sigs[:2], NOW).state == "system"
    assert arb.decide([None], NOW) is None


def test_done_ttl_expires():
    arb = Arbiter()
    done = Signal("agent", "done", ttl=3.0, timestamp=NOW)
    idle = Signal("agent", "idle", timestamp=NOW)
    assert arb.decide([done, idle], NOW + 2.9).state == "done"
    assert arb.decide([done, idle], NOW + 3.1).state == "idle"


def test_state_file_fresh_stale_corrupt_missing(tmp_path):
    path = tmp_path / "agent-state.json"
    src = AgentStateFileSource(path)
    assert src.poll(NOW).state == "idle"                 # missing
    path.write_text("{not json")
    assert src.poll(NOW).state == "idle"                 # corrupt
    write_agent_state(path, "thinking", now=NOW)
    assert src.poll(NOW + 5).state == "thinking"         # fresh
    assert src.poll(NOW + 31).state == "idle"            # stale > 30 s
    write_agent_state(path, "done", now=NOW)
    sig = src.poll(NOW + 1)
    assert sig.state == "done" and sig.expired(NOW + 3.5)  # done time-boxed
    path.write_text(json.dumps(
        {"state": "bogus", "updated_at": NOW}))
    assert src.poll(NOW).state == "idle"                 # unknown state


def test_six_states_mutually_distinct():
    frames = {s: render_state(s, 0.7, progress=0.62) for s in STATES}
    assert all(len(f) == 192 for f in frames.values())
    assert len(set(frames.values())) == len(STATES)
    # urgency ordering: waiting must outshine idle in the periphery
    assert sum(frames["waiting_input"]) > sum(frames["idle"]) * 5


def test_crossfade_midpoint_between_frames():
    fader = CrossFader(fade_s=0.4)
    fader.update(Signal("agent", "idle", timestamp=1000.0), 1000.0)
    fader.render(1000.0)
    fader.update(Signal("agent", "error", timestamp=1001.0), 1001.0)
    mid = fader.render(1001.2)                        # halfway through fade
    a = render_state("idle", 1.2)
    b = render_state("error", 0.2)
    assert max(abs(x - y) for x, y in zip(mid, blend(a, b, 0.5))) <= 1
    assert mid != a and mid != b
    assert fader.render(1001.5) == render_state("error", 0.5)


def test_night_modulation_cap_and_warm_shift():
    frame = bytes([200, 200, 200] * 64)
    assert night_modulate(frame, 12.0) == frame          # daytime untouched
    night = night_modulate(frame, 2.0)
    assert max(night) <= 200 * 0.15 + 1                  # ~15% cap
    assert night[0] > night[1] > night[2]                # warm shift R>G>B
    ramp = night_modulate(frame, 22.25)                  # 30-min ramp midpoint
    assert max(night) < max(ramp) < 200


def test_mock_daemon_end_to_end(tmp_path):
    path = tmp_path / "agent-state.json"
    write_agent_state(path, "building", progress=0.5, now=time.time())
    sent = []
    daemon = AmbientDaemon(
        sources=[AgentStateFileSource(path)],
        clock=ClockSource(hour_fn=lambda: 12.0),
        send=sent.append)
    frames = daemon.run(seconds=0.55)
    assert frames >= 8 and len(sent) == frames           # ~20 fps
    assert all(len(f) == 192 for f in sent)
    assert sum(sent[-1]) > 0                             # building column lit
