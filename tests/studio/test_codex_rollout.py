"""Codex rollout tail source: state mapping, staleness, tolerance."""
import json
import os
import time
from pathlib import Path

from host.ambient.codex import CodexRolloutSource, extract_event_types
from host.ambient.core import Arbiter, Signal

SECRET = "SECRET_MESSAGE_BODY_DO_NOT_STORE"


def _line(payload_type, envelope="event_msg", body=SECRET):
    return json.dumps({
        "timestamp": "2026-12-22T05:00:00Z",
        "type": envelope,
        "payload": {"type": payload_type, "message": body},
    }) + "\n"


class FakeCodex:
    def __init__(self, tmp_path):
        self.now = time.time()
        day = time.localtime(self.now)
        folder = tmp_path / "sessions" / time.strftime("%Y/%m/%d", day)
        folder.mkdir(parents=True)
        self.path = folder / "rollout-2026-12-22T13-00-00-abc.jsonl"
        self.path.write_text(_line("session_meta", envelope="session_meta"))
        self.folder = folder
        self.src = CodexRolloutSource(codex_home=tmp_path)

    def append(self, text):
        with open(self.path, "a") as f:
            f.write(text)
        os.utime(self.path, (self.now, self.now))

    def poll(self, advance=0.0):
        self.now += advance
        return self.src.poll(self.now)


def test_state_transitions(tmp_path):
    fx = FakeCodex(tmp_path)
    assert fx.poll() is None                      # only session_meta
    fx.append(_line("task_started"))
    assert fx.poll().state == "thinking"
    fx.append(_line("function_call", envelope="response_item"))
    assert fx.poll().state == "thinking"
    fx.append(_line("exec_approval_request"))
    assert fx.poll().state == "waiting_input"
    fx.append(_line("exec_approval_response"))
    assert fx.poll().state == "thinking"
    fx.append(_line("task_complete"))
    sig = fx.poll()
    assert sig.state == "done" and sig.ttl == 3.0
    assert sig.expired(fx.now + 3.1)              # then falls back idle


def test_error_and_unknown_and_corrupt(tmp_path):
    fx = FakeCodex(tmp_path)
    fx.append("not json at all {{{\n")
    fx.append(_line("some_future_event_xyz"))
    fx.append(_line("task_started"))
    assert fx.poll().state == "thinking"          # corrupt/unknown skipped
    fx.append(_line("stream_error"))
    sig = fx.poll()
    assert sig.state == "error" and sig.ttl == 60.0


def test_stale_thinking_degrades_waiting_persists(tmp_path):
    fx = FakeCodex(tmp_path)
    fx.append(_line("task_started"))
    assert fx.poll().state == "thinking"
    fx.append(_line("token_count"))               # activity refresh
    assert fx.poll(advance=100).state == "thinking"
    assert fx.poll(advance=121) is None           # stale -> idle
    fx.append(_line("exec_approval_request"))
    assert fx.poll().state == "waiting_input"
    assert fx.poll(advance=3600).state == "waiting_input"  # never stales


def test_file_switch_and_truncation(tmp_path):
    fx = FakeCodex(tmp_path)
    fx.append(_line("task_started"))
    assert fx.poll().state == "thinking"
    # New session file becomes newest.
    fx.now += 10
    new = fx.folder / "rollout-2026-12-22T13-10-00-def.jsonl"
    new.write_text(_line("task_started") + _line("task_complete"))
    os.utime(new, (fx.now, fx.now))
    assert fx.poll().state == "done"
    # Truncation of the active file is tolerated.
    new.write_text(_line("task_started"))
    os.utime(new, (fx.now, fx.now))
    assert fx.poll().state == "thinking"


def test_partial_line_buffered(tmp_path):
    fx = FakeCodex(tmp_path)
    line = _line("task_started")
    fx.append(line[:20])                          # no newline yet
    assert fx.poll() is None
    fx.append(line[20:])
    assert fx.poll().state == "thinking"


def test_body_never_stored(tmp_path):
    fx = FakeCodex(tmp_path)
    fx.append(_line("task_started"))
    sig = fx.poll()
    assert SECRET not in repr(sig)
    assert sig.payload == {}
    assert extract_event_types(_line("task_started").encode()) == \
        ["event_msg", "task_started"]


def test_priority_same_band_newest_wins(tmp_path):
    fx = FakeCodex(tmp_path)
    fx.append(_line("task_started"))
    codex_sig = fx.poll()
    agent_sig = Signal("agent", "thinking", timestamp=fx.now - 5)
    winner = Arbiter().decide([agent_sig, codex_sig], fx.now)
    assert winner.kind == "codex"                 # same band, newer wins
    agent_newer = Signal("agent", "waiting_input", timestamp=fx.now)
    winner = Arbiter().decide([agent_newer, codex_sig], fx.now)
    assert winner.state == "waiting_input"        # higher band wins


def test_turn_aborted_clears_and_item_completed_is_activity(tmp_path):
    fx = FakeCodex(tmp_path)
    fx.append(_line("task_started"))
    assert fx.poll().state == "thinking"
    fx.append(_line("item_completed"))
    assert fx.poll(advance=100).state == "thinking"  # clock refreshed
    fx.append(_line("turn_aborted"))
    assert fx.poll() is None                         # interrupt -> idle
    fx.append(_line("task_started") + _line("task_complete"))
    assert fx.poll().state == "done"
    fx.append(_line("item_completed"))
    assert fx.poll().state == "done"                 # no resurrection


def test_replayed_old_tail_does_not_relight(tmp_path):
    fx = FakeCodex(tmp_path)
    # Daemon starts hours after the last session finished / was left
    # waiting for an approval that will never come.
    fx.path.write_text(_line("task_started") + _line("task_complete"))
    os.utime(fx.path, (fx.now - 3600, fx.now - 3600))
    sig = fx.poll()
    assert sig is None or sig.expired(fx.now)         # no celebration
    fx2 = FakeCodex(tmp_path / "b")
    fx2.path.write_text(_line("exec_approval_request"))
    os.utime(fx2.path, (fx2.now - 3 * 3600, fx2.now - 3 * 3600))
    assert fx2.poll() is None                        # abandoned approval
    fx3 = FakeCodex(tmp_path / "c")
    fx3.path.write_text(_line("exec_approval_request"))
    os.utime(fx3.path, (fx3.now - 600, fx3.now - 600))
    assert fx3.poll().state == "waiting_input"       # recent: still waits


def test_codex_quota_extracts_rate_limits_and_staleness(tmp_path):
    from host.ambient.codex import CodexRolloutSource

    sessions = tmp_path / "sessions" / "2026" / "12" / "23"
    sessions.mkdir(parents=True)
    rollout = sessions / "rollout-test.jsonl"
    now = 1_800_000_000.0
    line = json.dumps({
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "rate_limits": {
                "primary": {"used_percent": 14.0, "window_minutes": 300,
                            "resets_at": now + 3600},
                "secondary": {"used_percent": 41.0, "window_minutes": 10080,
                              "resets_at": now + 86400},
            },
        },
    }) + "\n"
    rollout.write_text(line)
    # Disabled by default.
    src_off = CodexRolloutSource(codex_home=tmp_path)
    src_off.poll(now)
    assert src_off.overlay(now) == {}
    # Enabled with quota=True: takes tightest remaining (min(86, 59) = 59).
    src_on = CodexRolloutSource(codex_home=tmp_path, quota=True)
    src_on.poll(now)
    assert src_on.overlay(now) == {"quota_pct": 59.0}
    # After reset_time + grace with no new event -> unknown (None).
    assert src_on.overlay(now + 4000) == {"quota_pct": None}
