"""Five-class event model, inbox ingestion, mapping, overlays."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from host.ambient import AmbientDaemon, Arbiter, Signal  # noqa: E402
from host.ambient.events import (  # noqa: E402
    EventStore, InboxEventSource, event_overlay, map_events,
    validate_event, write_event)
from host.ambient.render import (  # noqa: E402
    overlay_dispatch, overlay_quota, render_state)

NOW = 1_700_000_000.0


def _store(*events):
    store = EventStore()
    for ev in events:
        assert store.apply(ev, NOW), ev
    return store


def test_five_classes_ingest_and_map():
    store = _store(
        {"type": "quota", "role": "executor", "remaining_pct": 64.0,
         "burn_rate_pct_per_h": 7.5, "resets_at": "2026-12-09T14:00:00Z"},
        {"type": "session", "session_id": "S-01", "role": "executor",
         "status": "running"},
        {"type": "dispatch", "source": "hub", "target": "executor",
         "kind": "dispatch"},
        {"type": "task", "title": "Build CSV", "owner": "executor",
         "stage": "execute", "progress": 65},
        {"type": "decision", "question": "Ship it?",
         "options": ["Yes", "No"], "recommended": "Yes"},
    )
    sig = map_events(store, NOW)
    assert sig.state == "waiting_input"      # decision outranks all
    assert sig.payload["backlog"] == 1
    overlay = event_overlay(store, NOW + 0.2)
    assert overlay["quota_pct"] == 64.0
    assert overlay["dispatch_at"] == NOW


def test_decision_backlog_and_resolve():
    store = _store(
        {"type": "decision", "decision_id": "D1", "question": "A?"},
        {"type": "decision", "decision_id": "D2", "question": "B?"},
        {"type": "session", "session_id": "S", "status": "running"},
    )
    sig = map_events(store, NOW)
    assert sig.state == "waiting_input" and sig.payload["backlog"] == 2
    # Decisions never expire on their own.
    assert map_events(store, NOW + 86400).state == "waiting_input"
    store.apply({"type": "decision", "decision_id": "D1",
                 "status": "resolved"}, NOW)
    store.apply({"type": "decision", "question": "B?",
                 "status": "resolved"}, NOW)
    assert map_events(store, NOW).state == "thinking"  # session remains


def test_session_task_expiry_and_completion():
    store = _store(
        {"type": "session", "session_id": "S", "status": "running"},
        {"type": "task", "title": "T", "progress": 0.5},
    )
    assert map_events(store, NOW).state == "thinking"
    # Session heartbeat stale after 5 min -> task building shows.
    sig = map_events(store, NOW + 301)
    assert sig.state == "building" and sig.progress == 0.5
    # Task silence 1 h -> nothing.
    assert map_events(store, NOW + 3601) is None
    store.apply({"type": "task", "title": "T", "progress": 100}, NOW)
    assert map_events(store, NOW + 301) is None  # completed task removed
    store.apply({"type": "session", "session_id": "S",
                 "status": "idle"}, NOW)
    assert map_events(store, NOW) is None


def test_quota_stale_becomes_unknown_not_idle():
    store = _store({"type": "quota", "role": "hub",
                    "remaining_pct": 80.0})
    assert map_events(store, NOW) is None        # quota alone: overlay
    assert event_overlay(store, NOW)["quota_pct"] == 80.0
    sig = map_events(store, NOW + 151)           # known -> stale
    assert sig.state == "unknown" and sig.priority == 25
    assert event_overlay(store, NOW + 151)["quota_pct"] is None
    # Unknown outranks system backdrop, yields to agent work/typing.
    arb = Arbiter()
    assert arb.decide([sig, Signal("system", "system", timestamp=NOW)],
                      NOW + 151).state == "unknown"
    assert arb.decide([sig, Signal("agent", "thinking", timestamp=NOW)],
                      NOW + 151).state == "thinking"
    # Explicit unknown quota behaves the same.
    store2 = _store({"type": "quota", "role": "hub",
                     "remaining_pct": None})
    assert map_events(store2, NOW).state == "unknown"


def test_validation_rejects_garbage():
    assert validate_event({"type": "bogus"}, NOW) is None
    assert validate_event({"type": "quota", "remaining_pct": 150}, NOW) is None
    assert validate_event({"type": "session"}, NOW) is None
    assert validate_event("not a dict", NOW) is None
    ev = validate_event({"type": "task", "title": "x", "progress": 65,
                         "timestamp": "2023-11-14T22:13:20Z"}, NOW)
    assert ev.fields["progress"] == 0.65 and ev.timestamp == NOW


def test_inbox_ingest_archive_bad_json(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "a.json").write_text(json.dumps(
        {"type": "session", "session_id": "S", "status": "running"}))
    (inbox / "b.json").write_text(json.dumps([
        {"type": "quota", "role": "hub", "remaining_pct": 30.0},
        {"type": "nonsense"}]))
    (inbox / "c.json").write_text("{broken json")
    src = InboxEventSource(inbox)
    sig = src.poll(NOW)
    assert sig.state == "thinking"
    assert src.overlay(NOW)["quota_pct"] == 30.0
    assert list(inbox.glob("*.json")) == []              # all archived
    assert len(list((inbox / "processed").glob("*.json"))) == 3
    assert src.store.rejected == 2                       # nonsense + broken
    assert src.poll(NOW + 0.5).state == "thinking"       # throttled, cached


def test_emit_atomic_write_and_roundtrip(tmp_path):
    inbox = tmp_path / "inbox"
    dest = write_event(inbox, {"type": "decision", "question": "Go?"})
    assert dest.exists() and dest.suffix == ".json"
    assert not list(inbox.glob("*.tmp"))                 # no tmp residue
    src = InboxEventSource(inbox)
    assert src.poll(NOW).state == "waiting_input"
    try:
        write_event(inbox, {"type": "bogus"})
        raise AssertionError("invalid event accepted")
    except ValueError:
        pass


def test_quota_overlay_pixels():
    frame = bytes(192)
    full = overlay_quota(frame, 100.0)
    bottom = [full[(7 * 8 + x) * 3:(7 * 8 + x) * 3 + 3] for x in range(8)]
    assert all(px[1] > 200 and px[0] < 60 for px in bottom)   # green full
    half = overlay_quota(frame, 50.0)
    lit = [x for x in range(8)
           if sum(half[(7 * 8 + x) * 3:(7 * 8 + x) * 3 + 3]) > 100]
    assert lit == [0, 1, 2, 3]
    assert half[(7 * 8) * 3] > 200 and half[(7 * 8) * 3 + 1] > 200  # yellow
    low = overlay_quota(frame, 10.0)
    assert low[(7 * 8) * 3] == 255 and low[(7 * 8) * 3 + 1] < 60    # red
    unknown = overlay_quota(frame, None)
    assert unknown[(7 * 8) * 3:(7 * 8) * 3 + 3] == bytes((36, 36, 36))
    assert unknown[(7 * 8 + 4) * 3:(7 * 8 + 4) * 3 + 3] == bytes(3)
    # Rows above the bar untouched.
    assert overlay_quota(frame, 80.0)[:7 * 24] == bytes(7 * 24)


def test_dispatch_sweep_and_backlog_dots_and_unknown_render():
    frame = bytes(192)
    swept = overlay_dispatch(frame, 0.4)          # mid-sweep centre lit
    assert sum(swept) > 0
    assert overlay_dispatch(frame, 1.0) == frame  # animation over
    receipt = overlay_dispatch(frame, 0.0, "receipt")
    dispatch = overlay_dispatch(frame, 0.0, "dispatch")
    assert receipt != dispatch                    # opposite directions
    # Backlog dots only when >1; single decision frame unchanged.
    from host.ambient.render import _frame
    one = _frame("waiting_input", 0.4, 0.0, {"backlog": 1})
    assert one == render_state("waiting_input", 0.4)
    three = _frame("waiting_input", 0.4, 0.0, {"backlog": 3})
    dots = [x for x in range(1, 7)
            if three[(8 + x) * 3:(8 + x) * 3 + 3] == bytes((255, 240, 210))]
    assert dots == [1, 2, 3]
    # Unknown grey breath distinct from idle ember, centre-lit.
    unknown = render_state("unknown", 1.0)
    assert unknown != render_state("idle", 1.0)
    centre = unknown[(3 * 8 + 3) * 3:(3 * 8 + 3) * 3 + 3]
    assert centre[0] == centre[1] == centre[2] > 0      # grey
    assert sum(unknown[:24]) == 0                        # not a ring


def test_daemon_overlay_integration(tmp_path):
    inbox = tmp_path / "inbox"
    write_event(inbox, {"type": "quota", "role": "hub",
                        "remaining_pct": 100.0})
    daemon = AmbientDaemon(sources=[InboxEventSource(inbox)],
                           clock=None, send=lambda f: None)
    frame = daemon.step(NOW)
    # Idle ember picture with green quota bar along the bottom row.
    assert frame[(7 * 8) * 3 + 1] > 200
    assert len(frame) == 192
