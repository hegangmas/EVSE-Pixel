"""Codex / ChatGPT desktop rollout tail source (opt-in, --codex).

The desktop app and CLI share ~/.codex (CODEX_HOME overrides); each
session appends JSON events to sessions/YYYY/MM/DD/rollout-*.jsonl.
We tail the most recently modified rollout and map *event type names
only* to light states. Message bodies are never parsed into objects,
stored, or logged: extraction is a regex over the two "type" fields
(envelope type + payload.type), everything else is discarded unread.

Event names below are reverse-engineered from observed rollout
formats, not an official API: a Codex upgrade may rename them, in
which case unknown events are ignored and the light simply stays
idle until this table is updated.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Optional

from .core import Signal

# --- Event-name -> light-state mapping (single place to update) ---
# Keys are payload.type values (event_msg / response_item payloads);
# envelope-level types are checked against the same table.
EVENT_STATE_MAP = {
    # Work in progress
    "task_started": "thinking",
    "turn_started": "thinking",
    "user_message": "thinking",
    "agent_reasoning": "thinking",
    "reasoning": "thinking",
    "agent_message": "thinking",
    "function_call": "thinking",
    "custom_tool_call": "thinking",
    "local_shell_call": "thinking",
    "web_search_call": "thinking",
    "tool_call": "thinking",
    "exec_command_begin": "thinking",
    "patch_apply_begin": "thinking",
    "mcp_tool_call_begin": "thinking",
    "web_search_begin": "thinking",
    "item_started": "thinking",
    # Approval granted/denied: work resumes
    "exec_approval_response": "thinking",
    "apply_patch_approval_response": "thinking",
    "approval_resolved": "thinking",
    # Waiting on the user (approval / input requests; name variants
    # differ across versions, hence the generous list)
    "exec_approval_request": "waiting_input",
    "apply_patch_approval_request": "waiting_input",
    "approval_request": "waiting_input",
    "permission_request": "waiting_input",
    "request_user_input": "waiting_input",
    "elicitation_request": "waiting_input",
    "guardian_approval_request": "waiting_input",
    # Turn finished
    "task_complete": "done",
    "turn_complete": "done",
    "turn_completed": "done",
    # Failures
    "error": "error",
    "stream_error": "error",
    "task_failed": "error",
    "turn_failed": "error",
    "fatal_error": "error",
}
# Activity-only events: refresh the staleness clock while thinking /
# waiting, never change state (token_count also fires after done;
# item_completed / *_end close out work but the turn may continue).
ACTIVITY_EVENTS = {"token_count", "agent_message_delta",
                   "reasoning_delta", "exec_command_output_delta",
                   "custom_tool_call_output", "function_call_output",
                   "item_completed", "exec_command_end",
                   "patch_apply_end", "mcp_tool_call_end",
                   "web_search_end"}
# Turn ended without completing (user interrupt / session shutdown):
# clear to idle instead of leaving thinking to stale out.
CLEAR_EVENTS = {"turn_aborted", "task_aborted", "shutdown_complete"}

DONE_TTL_S = 3.0        # done celebration window, then idle
ERROR_TTL_S = 60.0      # error stays visible, but not forever
STALE_S = 120.0         # thinking with no events this long -> idle
                        # (crash residue guard; waiting never stales,
                        #  it is waiting on the user by definition)
WAITING_REPLAY_MAX_S = 2 * 3600.0
                        # ...except a waiting state replayed from an
                        # old file tail at startup/switch: an approval
                        # abandoned hours ago must not light forever
TAIL_BYTES = 256 * 1024  # on first sight of a file, read only its tail

_TYPE_RE = re.compile(rb'"type"\s*:\s*"([A-Za-z0-9_]+)"')


def extract_event_types(line: bytes) -> list:
    """First two "type" values (envelope, payload); body never parsed."""
    return [m.decode("ascii", "ignore")
            for m in _TYPE_RE.findall(line)[:2]]


class CodexRolloutSource:
    """Tail the newest Codex rollout; same priority bands as the
    agent state-file source, so the arbiter's tie-break (newest
    timestamp wins) decides between them."""

    zone = "left"   # split-zone display: Codex owns the left half

    def __init__(self, codex_home=None):
        home = codex_home or os.environ.get("CODEX_HOME") \
            or Path.home() / ".codex"
        self.sessions_dir = Path(home) / "sessions"
        self._path: Optional[Path] = None
        self._offset = 0
        self._partial = b""
        self._state: Optional[str] = None
        self._state_since = 0.0
        self._last_event_at = 0.0

    # -- discovery -------------------------------------------------
    def _newest_rollout(self, now: float):
        """(path, mtime) of newest rollout across all YYYY/MM/DD dirs.

        Sessions are stored under their *creation* date, so resuming a
        thread created days ago keeps updating that older folder.
        """
        best, best_mtime = None, -1.0
        try:
            entries = self.sessions_dir.glob("*/*/*/rollout-*.jsonl")
        except OSError:
            return None
        for entry in entries:
            try:
                mtime = entry.stat().st_mtime
            except OSError:
                continue
            if mtime > best_mtime:
                best, best_mtime = entry, mtime
        return (best, best_mtime) if best is not None else None

    # -- tailing ---------------------------------------------------
    def _switch_to(self, path: Path) -> None:
        self._path = path
        self._partial = b""
        self._state = None
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        # Start near the tail so a long-lived session's current state
        # is picked up without replaying megabytes of history.
        self._offset = max(0, size - TAIL_BYTES)
        self._skip_partial = self._offset > 0

    def _read_new_lines(self) -> list:
        try:
            size = self._path.stat().st_size
        except OSError:
            return []
        if size < self._offset:      # truncated / rotated
            self._offset = 0
            self._partial = b""
            self._skip_partial = False
        if size == self._offset:
            return []
        try:
            with open(self._path, "rb") as f:
                f.seek(self._offset)
                chunk = f.read()
                self._offset = f.tell()
        except OSError:
            return []
        data = self._partial + chunk
        lines = data.split(b"\n")
        self._partial = lines.pop()  # incomplete last line, keep for later
        if getattr(self, "_skip_partial", False) and lines:
            lines = lines[1:]        # first line may start mid-record
            self._skip_partial = False
        return lines

    def _apply_line(self, line: bytes, now: float) -> None:
        if not line.strip():
            return
        types = extract_event_types(line)
        if not types:
            return  # corrupt / unknown line: skip
        # payload.type is the specific one; envelope type is fallback.
        event = types[-1]
        if event in CLEAR_EVENTS or types[0] in CLEAR_EVENTS:
            self._state = None
            self._last_event_at = now
            return
        if event in ACTIVITY_EVENTS:
            if self._state in ("thinking", "waiting_input"):
                self._last_event_at = now
            return
        state = EVENT_STATE_MAP.get(event) or EVENT_STATE_MAP.get(types[0])
        if state is None:
            return  # unknown event: ignore
        self._last_event_at = now
        if state != self._state:
            self._state = state
            self._state_since = now

    # -- StateSource protocol --------------------------------------
    def poll(self, now: float) -> Optional[Signal]:
        found = self._newest_rollout(now)
        if found is None:
            return None
        newest, mtime = found
        switched = newest != self._path
        if switched:
            self._switch_to(newest)
        for line in self._read_new_lines():
            self._apply_line(line, now)
        if switched and self._state is not None and mtime < now:
            # Tail replay: the state was entered around the file's
            # last write, not now. Backdate so done/error TTLs and
            # the thinking staleness guard judge its real age --
            # otherwise daemon start replays a stale celebration,
            # error, or abandoned approval as if it just happened.
            self._state_since = min(self._state_since, mtime)
            self._last_event_at = min(self._last_event_at, mtime)
            if (self._state == "waiting_input"
                    and now - mtime > WAITING_REPLAY_MAX_S):
                self._state = None
                return None
        if self._state is None:
            return None
        if self._state == "thinking" and now - self._last_event_at > STALE_S:
            self._state = None    # crashed / abandoned turn residue
            return None
        ttl = {"done": DONE_TTL_S, "error": ERROR_TTL_S}.get(self._state)
        return Signal("codex", self._state, ttl=ttl,
                      timestamp=self._state_since)
