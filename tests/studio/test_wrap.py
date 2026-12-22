"""Wrapper tests: heartbeat, exit-code passthrough, final states.

Offline only; child commands are sys.executable one-liners.
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from host.ambient.sources import write_agent_state  # noqa: E402
from host.ambient.wrap import run_wrapped  # noqa: E402

PY = sys.executable


def _state(path):
    return json.loads(path.read_text())


def test_success_writes_done_and_returns_zero(tmp_path):
    path = tmp_path / "agent-state.json"
    code = run_wrapped([PY, "-c", "pass"], path, running_state="building",
                       progress=0.5)
    assert code == 0
    assert _state(path)["state"] == "done"


def test_failure_preserves_exit_code_and_writes_error(tmp_path):
    path = tmp_path / "agent-state.json"
    code = run_wrapped([PY, "-c", "raise SystemExit(3)"], path)
    assert code == 3
    assert _state(path)["state"] == "error"


def test_done_state_idle_for_interactive_session(tmp_path):
    path = tmp_path / "agent-state.json"
    code = run_wrapped([PY, "-c", "pass"], path, success_state="idle")
    assert code == 0
    assert _state(path)["state"] == "idle"


def test_command_not_found_is_127_and_error(tmp_path):
    path = tmp_path / "agent-state.json"
    code = run_wrapped(["evse-pixel-no-such-command-xyz"], path)
    assert code == 127
    assert _state(path)["state"] == "error"


def test_heartbeat_refreshes_state_file(tmp_path):
    # Regression: the old doc example wrote building once, so any
    # build over the 30 s staleness window degraded to idle mid-run.
    path = tmp_path / "agent-state.json"
    seen = {}

    def child():
        time.sleep(0.35)
        seen.update(_state(path))
        seen["read_at"] = time.time()

    import threading
    t = threading.Thread(target=child)
    t.start()
    code = run_wrapped([PY, "-c", "import time; time.sleep(0.4)"], path,
                       running_state="building", heartbeat_s=0.1)
    t.join()
    assert code == 0
    assert seen["state"] == "building"
    # heartbeat (0.1 s) kept updated_at fresh 0.35 s into the run;
    # the initial write alone would be ~0.35 s old at read time
    assert seen["read_at"] - seen["updated_at"] < 0.2
    assert seen["owner"] == _state(path)["owner"]


def test_superseded_wrapper_does_not_clobber(tmp_path):
    # A newer writer takes over mid-run; the old wrapper must not
    # overwrite its state on exit.
    path = tmp_path / "agent-state.json"

    def takeover():
        time.sleep(0.15)
        write_agent_state(path, "waiting_input", owner="other:1")

    import threading
    t = threading.Thread(target=takeover)
    t.start()
    code = run_wrapped([PY, "-c", "import time; time.sleep(0.35)"], path,
                       heartbeat_s=0.05)
    t.join()
    assert code == 0
    assert _state(path)["state"] == "waiting_input"


def test_child_killed_by_sigterm_maps_to_idle_143(tmp_path):
    path = tmp_path / "agent-state.json"
    code = run_wrapped(
        [PY, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"],
        path)
    assert code == 143
    assert _state(path)["state"] == "idle"


def test_concurrent_writers_do_not_share_tmp_file(tmp_path):
    # Regression: all writers used one fixed .json.tmp name, so two
    # wrappers heartbeating at once could replace/unlink each
    # other's tmp file mid-write and raise.
    path = tmp_path / "agent-state.json"
    errors = []

    def hammer(owner):
        try:
            for _ in range(50):
                write_agent_state(path, "thinking", owner=owner)
        except Exception as e:  # noqa: BLE001 - collected for assert
            errors.append(e)

    import threading
    threads = [threading.Thread(target=hammer, args=(f"w{i}",))
               for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert _state(path)["state"] == "thinking"
    assert list(tmp_path.glob("*.tmp")) == []
