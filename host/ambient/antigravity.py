"""Antigravity activity source (opt-in, --antigravity).

Reads only run-state metadata from the local Antigravity desktop/CLI
SQLite indexes under ~/.gemini/antigravity{,-cli}: conversation id,
status, killed flag, timestamps, and -- to attribute a running turn
to Gemini vs Claude -- the model-name field inside the protobuf
generation metadata, located by walking field tags/lengths and
skipping bodies by offset.  Conversation bodies, titles and
credentials are never read; session ids never leave this module
(only counts reach the Signal payload).

The metadata layout (conversation_summaries columns, CASCADE run
status strings, protobuf field numbers for the model name) was
learned from TriBody-Agents (github.com/AFangTeam/TriBody-Agents,
MIT), which reverse-engineered the same local files; this is our
own implementation of that approach.  It is not an official API: an
Antigravity upgrade may change the schema, in which case reads fail
soft to "no signal" and the light simply yields to other sources.

Boundary: this source can only report busy/idle.  It cannot see
waiting-for-approval, done, or error -- pair it with hooks/inbox
events for those.  No active session means no signal (never a fake
idle that would preempt system/typing backdrops).

Optional quota (--antigravity-quota): runs `agy usage --json` at
most once a minute on a background thread and keeps only the
normalized remaining percentages (tightest of 5h/weekly per pool).
Missing CLI or unparsable output means quota unknown, never guessed.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Optional

from .core import Signal

FRESH_S = 300.0          # running record older than this is residue
SCAN_INTERVAL_S = 2.0    # SQLite scan throttle, decoupled from daemon poll
MAX_ACTIVE = 32
QUOTA_INTERVAL_S = 60.0
QUOTA_STALE_S = 150.0    # quota reading older than this -> unknown

_RUNNING = "CASCADE_RUN_STATUS_RUNNING"
_IDLE = "CASCADE_RUN_STATUS_IDLE"
_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_MODEL_RE = re.compile(rb"(gemini|claude)-[a-z0-9.-]{1,96}")
_ERRORS = (OSError, sqlite3.Error, ValueError, OverflowError)


def _open_readonly(path: Path) -> sqlite3.Connection:
    """Read-only open that never creates files in the provider's dir.

    With a live WAL present it must stay visible (plain mode=ro);
    without one, immutable=1 stops SQLite creating -wal/-shm.
    Symlinks are refused: metadata must be the real local files.
    """
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise ValueError("unavailable metadata file")
    wal = Path(str(path) + "-wal")
    shm = Path(str(path) + "-shm")
    if wal.is_symlink() or shm.is_symlink():
        raise ValueError("unavailable sqlite sidecars")
    uri = path.as_uri() + "?mode=ro" + ("" if wal.exists() else "&immutable=1")
    return sqlite3.connect(uri, uri=True, timeout=0.05)


# --- protobuf field walking (tags/lengths only, bodies skipped) ---
def _varint(read, pos: int, end: int):
    value = 0
    for shift in range(0, 70, 7):
        if pos >= end:
            break
        byte = read(pos, 1)[0]
        pos += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError("invalid protobuf varint")


def _field(read, span, number: int):
    """Locate field `number` in message span (start, end).

    Returns an int for varint fields, a (start, end) span for
    length-delimited fields, or None.  Only tags and lengths are
    read; field bodies are skipped by offset, never materialized.
    """
    if not isinstance(span, tuple):
        raise ValueError("expected nested message")
    pos, end = span
    for _ in range(64):
        if pos >= end or pos >= 8192:
            break
        tag, pos = _varint(read, pos, end)
        field, wire = divmod(tag, 8)
        if wire == 0:
            value, pos = _varint(read, pos, end)
            if field == number:
                return value
        elif wire == 2:
            size, pos = _varint(read, pos, end)
            if pos + size > end:
                raise ValueError("truncated metadata")
            if field == number:
                return pos, pos + size
            pos += size
        elif wire in (1, 5):
            pos += 8 if wire == 1 else 4
        else:
            raise ValueError("unsupported wire type")
    return None


def _model_prefix(read, size: int, last_input: int, generation: bool) -> str:
    """Extract only the gemini/claude prefix of the current turn's model.

    gen_metadata: field 2 = packed step indexes this generation
    produced (must all be after the last user input, else it is a
    previous turn's model), field 3 = planner message, its field 28
    = model name; compact form has no planner, name at field1.19.
    executor_metadata: field 3 = step index, field 10.1.28 = name.
    """
    root = (0, size)
    if generation:
        indexes = _field(read, root, 2)
        if not isinstance(indexes, tuple) \
                or not 0 < indexes[1] - indexes[0] <= 512:
            raise ValueError("missing generation step indexes")
        pos, end = indexes
        while pos < end:
            step, pos = _varint(read, pos, end)
            if step <= last_input:
                raise ValueError("previous generation")
        planner = _field(read, root, 3)
        if planner is not None:
            name = _field(read, planner, 28)
        elif size <= 8192:
            name = _field(read, _field(read, root, 1), 19)
        else:
            raise ValueError("unknown generation format")
    else:
        step = _field(read, root, 3)
        if not isinstance(step, int) or step < last_input:
            raise ValueError("previous executor")
        planner = _field(read, _field(read, root, 10), 1)
        name = _field(read, planner, 28)
    if not isinstance(name, tuple) or not 1 <= name[1] - name[0] <= 103:
        raise ValueError("missing model name")
    model = read(name[0], name[1] - name[0])
    if not _MODEL_RE.fullmatch(model):
        raise ValueError("unrecognized model")
    return model.split(b"-", 1)[0].decode("ascii")


def _parse_stamp(value) -> float:
    if not isinstance(value, str):
        raise ValueError("invalid timestamp")
    # Go timestamps may trim fractional seconds to 1-5 digits;
    # fromisoformat wants 3 or 6.
    value = re.sub(r"\.(\d{1,9})(?=Z|[+-])",
                   lambda m: "." + m[1][:6].ljust(6, "0"), value)
    stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("missing time zone")
    return stamp.timestamp()


def _session_model(directory: Path, sid: str, last_input: int) -> str:
    """gemini/claude prefix for one conversation, or raise."""
    if not _UUID_RE.fullmatch(sid):
        raise ValueError("invalid conversation id")
    path = directory / "conversations" / f"{sid}.db"
    with closing(_open_readonly(path)) as db:
        db.execute("BEGIN")  # one snapshot for index + metadata
        tables = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('steps','gen_metadata','executor_metadata')")}
        if "steps" in tables:
            # step_type 14 = user input; payload column never selected.
            latest = db.execute(
                "SELECT max(idx) FROM steps WHERE step_type = 14"
            ).fetchone()[0]
            if isinstance(latest, int):
                last_input = max(last_input, latest)
        for table in ("gen_metadata", "executor_metadata"):
            if table not in tables:
                continue
            row = db.execute(
                f"SELECT rowid, length(data), typeof(data) FROM {table} "
                "ORDER BY idx DESC LIMIT 1").fetchone()
            if not row:
                continue
            rowid, size, kind = row
            if kind != "blob" or not size:
                raise ValueError("invalid metadata blob")
            if hasattr(db, "blobopen"):
                with db.blobopen(table, "data", rowid, readonly=True) as blob:
                    return _model_prefix(
                        lambda pos, n: blob[pos:pos + n], size,
                        max(0, last_input), table == "gen_metadata")

            def read(pos, n, _t=table, _r=rowid):
                return db.execute(
                    f"SELECT substr(data, ?, ?) FROM {_t} WHERE rowid = ?",
                    (pos + 1, n, _r)).fetchone()[0]

            return _model_prefix(read, size, max(0, last_input),
                                 table == "gen_metadata")
    raise ValueError("no current metadata")


def collect_activity(home: Optional[Path] = None,
                     now: Optional[float] = None) -> dict:
    """Snapshot: {active, gemini, claude, unknown, latest}.

    Counts only -- no session ids or content in the result.
    """
    base = (Path.home() if home is None else Path(home)) / ".gemini"
    now = time.time() if now is None else now
    records: dict[str, tuple] = {}
    for name in ("antigravity", "antigravity-cli"):
        directory = base / name
        try:
            with closing(_open_readonly(
                    directory / "conversation_summaries.db")) as db:
                rows = db.execute(
                    "SELECT conversation_id, status, killed, "
                    "last_modified_time, last_user_input_step_index "
                    "FROM conversation_summaries WHERE status <> '' "
                    "ORDER BY (status=?) DESC, last_modified_time DESC "
                    "LIMIT 512", (_RUNNING,)).fetchall()
        except _ERRORS:
            continue
        for sid, status, killed, modified, last_input in rows:
            if not isinstance(sid, str):
                continue
            # Desktop mirrors CLI conversations and may report idle
            # mid-turn; the later (CLI) index wins on overlap.
            records.pop(sid, None)
            if status == _IDLE or killed == 1:
                continue
            if status != _RUNNING or killed != 0:
                continue
            try:
                if isinstance(modified, str) \
                        and modified.startswith("0001-01-01"):
                    # CLI reports year 0001 until a turn finishes;
                    # fall back to per-session file mtime for freshness.
                    if not _UUID_RE.fullmatch(sid):
                        continue
                    path = directory / "conversations" / f"{sid}.db"
                    wal = Path(str(path) + "-wal")
                    updated = max(path.stat().st_mtime,
                                  wal.stat().st_mtime if wal.is_file() else 0)
                else:
                    updated = _parse_stamp(modified)
            except _ERRORS:
                continue
            if -5 <= now - updated <= FRESH_S:
                records[sid] = (updated, directory,
                                last_input if isinstance(last_input, int) else -1)
    counts = {"gemini": 0, "claude": 0, "unknown": 0}
    latest = 0.0
    for sid, (updated, directory, last_input) in list(records.items())[:MAX_ACTIVE]:
        latest = max(latest, updated)
        try:
            counts[_session_model(directory, sid, last_input)] += 1
        except _ERRORS:
            counts["unknown"] += 1  # active but unattributed: say so
    active = sum(counts.values())
    return {"active": active, "latest": latest, **counts}


# --- optional quota via `agy usage --json` --------------------------
def parse_agy_usage(payload) -> dict:
    """{pool: remaining_pct} keeping the tighter 5h/weekly window.

    Structure (learned from TriBody-Agents): {status: SUCCESS,
    command: {data: {groups: [{name, buckets: [{id, window,
    remaining_fraction, reset_time}]}]}}}.  Anything unexpected
    yields {} (unknown), never a guessed number.
    """
    if not isinstance(payload, dict) or payload.get("status") != "SUCCESS":
        return {}
    command = payload.get("command")
    data = command.get("data") if isinstance(command, dict) else None
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list):
        return {}
    quotas: dict[str, float] = {}
    for group in groups:
        if not isinstance(group, dict) \
                or not isinstance(group.get("buckets"), list):
            continue
        name = str(group.get("name", "")).lower()
        for bucket in group["buckets"]:
            if not isinstance(bucket, dict):
                continue
            bid = str(bucket.get("id", "")).lower()
            if bid.startswith("gemini-") or "gemini" in name:
                pool = "gemini"
            elif bid.startswith(("3p-", "claude-")) or "claude" in name:
                pool = "claude_gpt"
            else:
                continue
            tag = str(bucket.get("window")
                      or bid.rsplit("-", 1)[-1]).lower()
            if tag not in ("5h", "hours", "weekly", "7d"):
                continue
            frac = bucket.get("remaining_fraction")
            if not isinstance(frac, (int, float)) \
                    or isinstance(frac, bool) or not 0 <= frac <= 1:
                continue
            pct = round(frac * 100.0, 1)
            if pool not in quotas or pct < quotas[pool]:
                quotas[pool] = pct
    return quotas


def fetch_agy_usage(timeout: float = 20.0) -> dict:
    """Run `agy usage --json`; {} on missing CLI / any failure."""
    binary = shutil.which("agy")
    if not binary:
        return {}
    try:
        proc = subprocess.run(
            [binary, "usage", "--json"], shell=False, timeout=timeout,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL)
        if proc.returncode:
            return {}
        return parse_agy_usage(json.loads(proc.stdout))
    except Exception:
        return {}


class AntigravitySource:
    """Busy -> thinking (agent band, newest wins vs Codex/wrap).

    Idle/absent/broken -> None, yielding to system/typing/idle.
    """

    zone = "right"  # split-zone display: Antigravity owns the right

    def __init__(self, home=None, quota: bool = False,
                 scan_interval: float = SCAN_INTERVAL_S,
                 quota_runner=None):
        self.home = Path(home) if home is not None else None
        self.quota_enabled = quota
        self.scan_interval = scan_interval
        self._quota_runner = quota_runner or fetch_agy_usage
        self._next_scan = 0.0
        self._snapshot = {"active": 0, "latest": 0.0,
                          "gemini": 0, "claude": 0, "unknown": 0}
        self._quota: dict = {}
        self._quota_at = 0.0
        self._quota_thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def _quota_worker(self) -> None:
        while True:
            try:
                quotas = self._quota_runner()
            except Exception:
                quotas = {}
            with self._lock:
                if quotas:
                    self._quota = quotas
                    self._quota_at = time.time()
            time.sleep(QUOTA_INTERVAL_S)

    def poll(self, now: float) -> Optional[Signal]:
        if self.quota_enabled and self._quota_thread is None:
            self._quota_thread = threading.Thread(
                target=self._quota_worker, name="ambient-agy-quota",
                daemon=True)
            self._quota_thread.start()
        if now >= self._next_scan:
            self._next_scan = now + self.scan_interval
            try:
                self._snapshot = collect_activity(self.home, now)
            except Exception:
                self._snapshot = {"active": 0, "latest": 0.0,
                                  "gemini": 0, "claude": 0, "unknown": 0}
        snap = self._snapshot
        if not snap["active"] or now - snap["latest"] > FRESH_S:
            return None
        return Signal(
            "antigravity", "thinking", timestamp=snap["latest"],
            payload={"sessions": snap["active"],
                     "gemini": snap["gemini"], "claude": snap["claude"],
                     "unknown": snap["unknown"]})

    def overlay(self, now: float) -> dict:
        """Quota bar overlay; stale reading -> grey unknown (None)."""
        if not self.quota_enabled:
            return {}
        with self._lock:
            quotas, at = dict(self._quota), self._quota_at
        if not quotas:
            return {}  # never read: draw nothing, claim nothing
        if now - at > QUOTA_STALE_S:
            return {"quota_pct": None}
        return {"quota_pct": min(quotas.values())}
