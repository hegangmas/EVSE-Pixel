"""Built-in state sources: agent state file, system dashboard, clock."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

from .core import Signal
from .render import STATES, night_modulate

DEFAULT_STATE_FILE = Path.home() / ".evse-pixel" / "agent-state.json"
STALE_S = 30.0        # agent state older than this degrades to idle
DONE_TTL_S = 3.0      # done celebration is time-boxed


def write_agent_state(path, state: str, progress: float = 0.0,
                      now: Optional[float] = None,
                      owner: Optional[str] = None) -> None:
    """Atomically write the agent state file (for wrappers/hooks).

    ``owner`` is an optional writer token (see wrap.py): readers
    ignore it, wrappers use it to avoid clobbering each other.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"state": state, "progress": progress,
            "updated_at": time.time() if now is None else now}
    if owner is not None:
        data["owner"] = owner
    # Unique tmp name per writer: concurrent wrappers (last starter
    # wins) must not share one tmp file, or one writer's replace can
    # pull it out from under another's write.
    fd, tmp = tempfile.mkstemp(dir=path.parent,
                               prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(data))
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class AgentStateFileSource:
    """Reads ~/.evse-pixel/agent-state.json written by agent wrappers.

    Missing/corrupt/stale file degrades to idle; never raises.
    """

    def __init__(self, path=DEFAULT_STATE_FILE):
        self.path = Path(path)

    def poll(self, now: float) -> Optional[Signal]:
        try:
            data = json.loads(self.path.read_text())
            state = str(data["state"])
            updated = float(data["updated_at"])
            progress = float(data.get("progress", 0.0))
        except Exception:
            return Signal("agent", "idle", timestamp=now)
        if state not in STATES or now - updated > STALE_S:
            return Signal("agent", "idle", timestamp=now)
        ttl = DONE_TTL_S if state == "done" else None
        return Signal("agent", state, progress=progress, ttl=ttl,
                      timestamp=updated)


class SystemSource:
    """CPU/memory/thermal three-column dashboard as ambient backdrop.

    Samples host.mac_status subprocesses (ps, vm_stat, pmset) on a
    background daemon thread so poll() never stalls the 20 fps render
    loop. On non-macOS or any sampling failure it stays silent.
    """

    def __init__(self, sample_interval: float = 1.0, vivid: bool = True):
        self.sample_interval = sample_interval
        self.vivid = vivid
        self._total_mem = None
        self._smooth = None
        self._last: Optional[Signal] = None
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    def _sample_once(self, now: float) -> Optional[Signal]:
        try:
            from host import mac_status as ms
            if self._total_mem is None:
                self._total_mem = ms._read_total_mem_bytes()
            cpu = ms.read_cpu_pct()
            mem = ms.read_mem_pct(self._total_mem)
            therm = max(ms.read_thermal_raw(), min(100.0, 15.0 + cpu * 1.15))
        except Exception:
            return None
        if self._smooth is None:
            self._smooth = [cpu, mem, therm]
        else:
            for i, v in enumerate((cpu, mem, therm)):
                self._smooth[i] += (v - self._smooth[i]) * 0.4
        cpu_s, mem_s, therm_s = self._smooth
        from host import mac_status as ms
        payload = {
            "cpu": ms.map_cpu_display(cpu_s, self.vivid),
            "mem": ms.map_mem_display(mem_s, self.vivid),
            "therm": ms.map_therm_display(therm_s, self.vivid),
        }
        return Signal("system", "system", timestamp=now, payload=payload)

    def _worker(self) -> None:
        while True:
            sig = self._sample_once(time.time())
            with self._lock:
                self._last = sig
            time.sleep(self.sample_interval)

    def poll(self, now: float) -> Optional[Signal]:
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._worker, name="ambient-system", daemon=True)
            self._thread.start()
        with self._lock:
            return self._last


class ClockSource:
    """Day/night global modulation, not a picture of its own."""

    def __init__(self, hour_fn=None):
        self._hour_fn = hour_fn or (
            lambda: time.localtime().tm_hour + time.localtime().tm_min / 60.0)

    def modulate(self, frame: bytes, now: float) -> bytes:
        return night_modulate(frame, self._hour_fn())
