"""Wrap a command so the ambient light tracks it (agent/build wrappers).

    python3 -m host.ambient wrap --state thinking -- gemini
    python3 -m host.ambient wrap --state building --progress 0.5 -- make check

While the command runs, the state file is refreshed every
``heartbeat_s`` seconds; without that heartbeat a build longer than
the 30 s staleness window would silently degrade to idle.  On exit
the wrapper writes the success/failure state and returns the child's
exit code unchanged (128+N when the child died from signal N, 127
when the command was not found).

Ctrl+C is left to the child: the wrapper ignores SIGINT while the
child runs, so an interactive agent that treats Ctrl+C as "cancel
this turn" keeps its light, and the wrapper only finishes when the
child actually exits.  SIGTERM to the wrapper is forwarded to the
child.  A child killed by SIGINT/SIGTERM maps to ``idle``, not
``error`` -- the user stopping something is not a failure.

One state file means one writer at a time.  Each wrapper stamps an
owner token into the file; if a newer wrapper (or a manual ``set``)
takes over, the older wrapper stops heartbeating and does not
clobber the final state.  Last starter wins.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import uuid
from pathlib import Path

from .sources import write_agent_state

HEARTBEAT_S = 10.0  # state file goes stale at 30 s; refresh well inside it


def _current_owner(path: Path):
    try:
        return json.loads(path.read_text()).get("owner")
    except Exception:
        return None


def run_wrapped(command, state_file, running_state="thinking",
                progress=0.0, success_state="done", failure_state="error",
                heartbeat_s=HEARTBEAT_S, popen=subprocess.Popen) -> int:
    """Run ``command`` (argv list) with light tracking; return its exit code."""
    if not command:
        raise ValueError("wrap needs a command after --")
    path = Path(state_file)
    owner = f"{os.getpid()}:{uuid.uuid4().hex[:8]}"
    write_agent_state(path, running_state, progress, owner=owner)

    stop = threading.Event()

    def heartbeat():
        while not stop.wait(heartbeat_s):
            if _current_owner(path) != owner:
                return  # superseded; stop fighting over the light
            write_agent_state(path, running_state, progress, owner=owner)

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        try:
            child = popen(command)
        except FileNotFoundError:
            _finish(path, owner, failure_state)
            return 127
        except PermissionError:
            _finish(path, owner, failure_state)
            return 126

        old_int = signal.signal(signal.SIGINT, signal.SIG_IGN)
        old_term = signal.getsignal(signal.SIGTERM)

        def _forward_term(signum, frame):
            if child.poll() is None:
                child.terminate()

        signal.signal(signal.SIGTERM, _forward_term)
        try:
            returncode = child.wait()
        finally:
            signal.signal(signal.SIGINT, old_int)
            signal.signal(signal.SIGTERM, old_term)
    finally:
        stop.set()
        thread.join(timeout=1.0)

    if returncode == 0:
        _finish(path, owner, success_state)
        return 0
    if returncode < 0:  # killed by signal
        signum = -returncode
        state = "idle" if signum in (signal.SIGINT, signal.SIGTERM) \
            else failure_state
        _finish(path, owner, state)
        return 128 + signum
    _finish(path, owner, failure_state)
    return returncode


def _finish(path: Path, owner: str, state: str) -> None:
    # Only the current owner writes the final state; a superseded
    # wrapper leaves the newer writer's light alone.
    if _current_owner(path) == owner:
        write_agent_state(path, state, owner=owner)
