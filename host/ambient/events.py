"""Five-class telemetry event model + JSON drop-in inbox (opt-in, --inbox).

Event classes and inbox shape are inspired by TriBody-Agents
(github.com/AFangTeam/TriBody-Agents, MIT) -- quota / session /
dispatch / task / decision -- trimmed to what an 8x8 light can show.
This is our own implementation; only the event vocabulary and the
drop-in inbox idea are borrowed.

Any local script or agent hook writes a .json file (single object or
array) into ~/.evse-pixel/inbox/; the daemon ingests and archives it
to processed/.  `python3 -m host.ambient emit '<json>'` writes one
atomically.  Events carry no message bodies by design: quota numbers,
session ids, task titles and decision questions are the payload, and
only counts/progress ever reach the light.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .core import Signal

DEFAULT_INBOX_DIR = Path.home() / ".evse-pixel" / "inbox"

# Expiry policy (seconds).  Unknown beats fabricated: stale quota is
# shown as unknown, never extrapolated.
QUOTA_STALE_S = 150.0     # quota older than this -> unknown
SESSION_FRESH_S = 300.0   # running session needs a heartbeat within 5 min
TASK_STALE_S = 3600.0     # task progress kept until done or 1 h silence
DISPATCH_KEEP_S = 5.0     # dispatch is a transient animation event
PROCESSED_KEEP = 100      # archived inbox files retained

EVENT_TYPES = ("quota", "session", "dispatch", "task", "decision")


def _parse_ts(value, default: float) -> float:
    """Epoch float or ISO-8601 string -> epoch; anything else -> default."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        try:
            stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=dt.timezone.utc)
            return stamp.timestamp()
        except ValueError:
            pass
    return default


def _num(value):
    return float(value) if isinstance(value, (int, float)) \
        and not isinstance(value, bool) else None


@dataclass
class Event:
    kind: str
    timestamp: float
    source: str = "inbox"
    fields: dict = field(default_factory=dict)


def validate_event(raw, now: float) -> Optional[Event]:
    """Normalize one raw dict into an Event, or None if unusable."""
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("type", "")).lower().strip()
    if kind not in EVENT_TYPES:
        return None
    ts = _parse_ts(raw.get("timestamp", raw.get("ts")), now)
    source = str(raw.get("source", "inbox"))[:64]
    f = {}
    if kind == "quota":
        pct = _num(raw.get("remaining_pct"))
        if pct is not None and not 0.0 <= pct <= 100.0:
            return None
        f = {"role": str(raw.get("role", "default"))[:64],
             "remaining_pct": pct,  # None = explicitly unknown
             "burn_rate_pct_per_h": _num(raw.get("burn_rate_pct_per_h")),
             "resets_at": raw.get("resets_at")
             if isinstance(raw.get("resets_at"), str) else None}
    elif kind == "session":
        sid = str(raw.get("session_id", "")).strip()
        if not sid:
            return None
        f = {"session_id": sid[:128],
             "role": str(raw.get("role", "agent"))[:64],
             "status": str(raw.get("status", "running")).lower()}
    elif kind == "dispatch":
        f = {"from": str(raw.get("source_role", raw.get("from", "")))[:64],
             "to": str(raw.get("target", raw.get("to", "")))[:64],
             "dispatch_kind": str(raw.get("kind", "dispatch")).lower()}
        # NB: raw["source"] is the event origin; dispatch endpoints use
        # source_role/target to avoid colliding with it.
        if raw.get("source_role") is None and raw.get("from") is None \
                and isinstance(raw.get("source"), str) \
                and raw.get("target") is not None:
            f["from"] = str(raw["source"])[:64]  # TriBody-style spelling
    elif kind == "task":
        title = str(raw.get("title", "")).strip()
        if not title:
            return None
        prog = _num(raw.get("progress"))
        if prog is not None:
            prog = prog / 100.0 if prog > 1.0 else prog
            prog = max(0.0, min(1.0, prog))
        f = {"title": title[:128],
             "owner": str(raw.get("owner", "agent"))[:64],
             "stage": str(raw.get("stage", "execute")).lower(),
             "progress": prog}
    elif kind == "decision":
        status = str(raw.get("status", "open")).lower()
        question = str(raw.get("question", "")).strip()
        did = str(raw.get("decision_id", "")).strip()
        if status != "resolved" and not question:
            return None
        options = raw.get("options")
        f = {"question": question[:256], "decision_id": did[:128],
             "status": status,
             "options": [str(o)[:64] for o in options[:8]]
             if isinstance(options, list) else [],
             "recommended": str(raw["recommended"])[:64]
             if raw.get("recommended") is not None else None}
    return Event(kind, ts, source, f)


class EventStore:
    """In-memory event state with per-class expiry.  Pure, testable."""

    def __init__(self):
        self.quotas: dict[str, Event] = {}      # role -> latest quota
        self.sessions: dict[str, Event] = {}    # session_id -> latest
        self.tasks: dict[str, Event] = {}       # owner/title -> latest
        self.decisions: dict[str, Event] = {}   # id/question -> open only
        self.dispatches: list[Event] = []
        self.ingested = 0
        self.rejected = 0

    def apply(self, raw, now: float) -> bool:
        ev = validate_event(raw, now)
        if ev is None:
            self.rejected += 1
            return False
        self.ingested += 1
        f = ev.fields
        if ev.kind == "quota":
            self.quotas[f["role"]] = ev
        elif ev.kind == "session":
            if f["status"] in ("running", "active", "thinking"):
                self.sessions[f["session_id"]] = ev
            else:  # idle/done/error/...: session no longer running
                self.sessions.pop(f["session_id"], None)
        elif ev.kind == "dispatch":
            self.dispatches.append(ev)
            self.dispatches = self.dispatches[-16:]
        elif ev.kind == "task":
            key = f"{f['owner']}/{f['title']}"
            if f["stage"] in ("done", "complete", "completed") \
                    or (f["progress"] is not None and f["progress"] >= 1.0):
                self.tasks.pop(key, None)
            else:
                self.tasks[key] = ev
        elif ev.kind == "decision":
            key = f["decision_id"] or f["question"]
            if f["status"] == "resolved":
                self.decisions.pop(key, None)
                # Resolve by question text too (id may not be known).
                for k in [k for k, v in self.decisions.items()
                          if v.fields["question"] == f["question"]]:
                    self.decisions.pop(k, None)
            else:
                self.decisions[key] = ev  # unresolved: never expires
        return True

    # -- views ------------------------------------------------------
    def live_sessions(self, now: float) -> list[Event]:
        return [e for e in self.sessions.values()
                if now - e.timestamp <= SESSION_FRESH_S]

    def live_tasks(self, now: float) -> list[Event]:
        return [e for e in self.tasks.values()
                if now - e.timestamp <= TASK_STALE_S]

    def quota_view(self, now: float):
        """(known, min_remaining_pct|None).

        known=True once any quota event arrived; pct is the tightest
        fresh pool, or None when every reading is stale/unknown.
        """
        if not self.quotas:
            return False, None
        fresh = [e.fields["remaining_pct"] for e in self.quotas.values()
                 if now - e.timestamp <= QUOTA_STALE_S
                 and e.fields["remaining_pct"] is not None]
        return True, (min(fresh) if fresh else None)

    def recent_dispatch(self, now: float) -> Optional[Event]:
        live = [e for e in self.dispatches
                if 0 <= now - e.timestamp <= DISPATCH_KEEP_S]
        return live[-1] if live else None


# --- Event -> Signal mapping (the one table to update) -------------
# decision open      -> waiting_input (90), payload backlog = count
# session running    -> thinking (60), payload sessions = count
# task in progress   -> building (60), progress = task progress
# quota              -> overlay only, never preempts state
# dispatch           -> overlay sweep animation, never preempts state
# quota known+stale, nothing else live -> unknown (25, grey breath)
def map_events(store: EventStore, now: float) -> Optional[Signal]:
    if store.decisions:
        newest = max(e.timestamp for e in store.decisions.values())
        return Signal("events", "waiting_input", timestamp=newest,
                      payload={"backlog": len(store.decisions)})
    sessions = store.live_sessions(now)
    if sessions:
        return Signal("events", "thinking",
                      timestamp=max(e.timestamp for e in sessions),
                      payload={"sessions": len(sessions)})
    tasks = store.live_tasks(now)
    if tasks:
        latest = max(tasks, key=lambda e: e.timestamp)
        return Signal("events", "building",
                      progress=latest.fields["progress"] or 0.0,
                      timestamp=latest.timestamp,
                      payload={"stage": latest.fields["stage"]})
    known, pct = store.quota_view(now)
    if known and pct is None:
        # We once knew the quota and now we don't: say so (grey
        # unknown) instead of silently pretending idle.
        return Signal("events", "unknown", timestamp=now)
    return None


def event_overlay(store: EventStore, now: float) -> dict:
    """Non-preempting overlay info for the daemon render step."""
    known, pct = store.quota_view(now)
    overlay = {}
    if known:
        overlay["quota_pct"] = pct  # None -> grey unknown bar
    disp = store.recent_dispatch(now)
    if disp is not None:
        overlay["dispatch_at"] = disp.timestamp
        overlay["dispatch_kind"] = disp.fields["dispatch_kind"]
    return overlay


def write_event(inbox_dir, raw: dict) -> Path:
    """Atomically drop one event JSON into the inbox (emit helper)."""
    if validate_event(raw, time.time()) is None:
        raise ValueError(f"invalid event: {raw!r}")
    inbox = Path(inbox_dir)
    inbox.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=inbox, prefix=".emit-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(json.dumps(raw))
        dest = inbox / f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}.json"
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return dest


class InboxEventSource:
    """Polls ~/.evse-pixel/inbox/*.json, ingests, archives to processed/.

    Bad files are archived too (counted as rejected) so one corrupt
    drop cannot wedge the inbox; nothing here raises into the daemon.
    """

    def __init__(self, inbox_dir=DEFAULT_INBOX_DIR, store=None,
                 poll_interval: float = 1.0):
        self.inbox_dir = Path(inbox_dir)
        self.store = store or EventStore()
        self.poll_interval = poll_interval
        self._next_poll = 0.0

    def _ingest_files(self, now: float) -> None:
        try:
            files = sorted(self.inbox_dir.glob("*.json"))
        except OSError:
            return
        if not files:
            return
        processed = self.inbox_dir / "processed"
        for path in files:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                items = payload if isinstance(payload, list) else [payload]
                for item in items:
                    self.store.apply(item, now)
            except Exception:
                self.store.rejected += 1
            try:
                processed.mkdir(parents=True, exist_ok=True)
                dest = processed / f"{int(now)}-{uuid.uuid4().hex[:8]}-{path.name}"
                os.replace(path, dest)
            except OSError:
                pass
        try:
            archived = sorted(processed.glob("*.json"))
            for stale in archived[:-PROCESSED_KEEP]:
                stale.unlink(missing_ok=True)
        except OSError:
            pass

    def poll(self, now: float) -> Optional[Signal]:
        if now >= self._next_poll:
            self._next_poll = now + self.poll_interval
            try:
                self._ingest_files(now)
            except Exception:
                pass  # inbox trouble must never kill the daemon
        return map_events(self.store, now)

    def overlay(self, now: float) -> dict:
        return event_overlay(self.store, now)
