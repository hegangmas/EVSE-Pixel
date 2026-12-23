"""Antigravity activity source: synthetic SQLite fixtures, privacy."""
import datetime as dt
import sqlite3
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from host.ambient.antigravity import (  # noqa: E402
    AntigravitySource, collect_activity, parse_agy_usage)

NOW = 1_700_000_000.0
SECRET = "SECRET-CONVERSATION-BODY"


def _varint(n):
    out = bytearray()
    while True:
        b = n & 127
        n >>= 7
        out.append(b | (128 if n else 0))
        if not n:
            return bytes(out)


def _field(num, payload: bytes):
    return _varint(num * 8 + 2) + _varint(len(payload)) + payload


def _vfield(num, value):
    return _varint(num * 8) + _varint(value)


def _gen_metadata(model: bytes, step_indexes):
    planner = _field(28, model)
    return (_field(2, b"".join(_varint(i) for i in step_indexes))
            + _field(3, planner))


def _executor_metadata(model: bytes, step):
    return _vfield(3, step) + _field(10, _field(1, _field(28, model)))


def _iso(ts):
    return dt.datetime.fromtimestamp(
        ts, dt.timezone.utc).isoformat().replace("+00:00", "Z")


class FakeAntigravity:
    """Builds ~/.gemini/antigravity{,-cli} under tmp_path."""

    def __init__(self, tmp_path):
        self.home = tmp_path
        self.rows = {"antigravity": [], "antigravity-cli": []}

    def add(self, status="CASCADE_RUN_STATUS_RUNNING", killed=0,
            modified=NOW, model=b"gemini-2.5-pro", where="antigravity",
            last_input=5, metadata="gen", sid=None, body=SECRET):
        sid = sid or str(uuid.uuid4())
        self.rows[where].append(
            (sid, status, killed, _iso(modified), last_input))
        conv = self.home / ".gemini" / where / "conversations"
        conv.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(conv / f"{sid}.db")
        db.execute("CREATE TABLE steps (idx INTEGER, step_type INTEGER, "
                   "payload TEXT)")
        db.execute("INSERT INTO steps VALUES (5, 14, ?)", (body,))
        db.execute("INSERT INTO steps VALUES (6, 15, ?)", (body,))
        if metadata == "gen":
            db.execute("CREATE TABLE gen_metadata (idx INTEGER, data BLOB)")
            db.execute("INSERT INTO gen_metadata VALUES (0, ?)",
                       (_gen_metadata(model, [6, 7]),))
        elif metadata == "executor":
            db.execute("CREATE TABLE executor_metadata "
                       "(idx INTEGER, data BLOB)")
            db.execute("INSERT INTO executor_metadata VALUES (0, ?)",
                       (_executor_metadata(model, 6),))
        elif metadata == "stale-gen":
            db.execute("CREATE TABLE gen_metadata (idx INTEGER, data BLOB)")
            db.execute("INSERT INTO gen_metadata VALUES (0, ?)",
                       (_gen_metadata(model, [3]),))  # previous turn
        db.commit()
        db.close()
        return sid

    def build(self):
        for where, rows in self.rows.items():
            if not rows:
                continue
            directory = self.home / ".gemini" / where
            directory.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(directory / "conversation_summaries.db")
            db.execute("CREATE TABLE conversation_summaries "
                       "(conversation_id TEXT, status TEXT, killed INTEGER, "
                       "last_modified_time TEXT, "
                       "last_user_input_step_index INTEGER, title TEXT)")
            db.executemany(
                "INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?)",
                [r + (SECRET,) for r in rows])
            db.commit()
            db.close()
        return AntigravitySource(home=self.home)


def test_running_fresh_is_thinking_with_counts(tmp_path):
    fx = FakeAntigravity(tmp_path)
    fx.add(model=b"gemini-2.5-pro")
    fx.add(model=b"claude-sonnet-4", metadata="executor")
    src = fx.build()
    sig = src.poll(NOW + 10)
    assert sig.state == "thinking" and sig.kind == "antigravity"
    assert sig.payload == {"sessions": 2, "gemini": 1,
                           "claude": 1, "unknown": 0}
    assert sig.priority == 60  # same agent band as Codex/wrap


def test_idle_killed_stale_yield_no_signal(tmp_path):
    fx = FakeAntigravity(tmp_path)
    fx.add(status="CASCADE_RUN_STATUS_IDLE")
    fx.add(killed=1)
    fx.add(modified=NOW - 301)               # running but stale residue
    fx.add(status="CASCADE_RUN_STATUS_ERROR")
    src = fx.build()
    assert src.poll(NOW) is None             # never fake idle


def test_unknown_model_counted_not_attributed(tmp_path):
    fx = FakeAntigravity(tmp_path)
    fx.add(model=b"someother-1.0")
    fx.add(metadata="stale-gen")             # previous turn's model
    fx.add(metadata=None)                    # no metadata tables
    src = fx.build()
    sig = src.poll(NOW)
    assert sig.state == "thinking"
    assert sig.payload["unknown"] == 3
    assert sig.payload["gemini"] == 0 and sig.payload["claude"] == 0


def test_missing_and_corrupt_dirs_degrade(tmp_path):
    assert AntigravitySource(home=tmp_path).poll(NOW) is None
    directory = tmp_path / ".gemini" / "antigravity"
    directory.mkdir(parents=True)
    (directory / "conversation_summaries.db").write_bytes(b"not sqlite")
    assert AntigravitySource(home=tmp_path).poll(NOW) is None
    assert collect_activity(tmp_path, NOW)["active"] == 0


def test_cli_index_wins_over_desktop_mirror(tmp_path):
    fx = FakeAntigravity(tmp_path)
    sid = fx.add(where="antigravity")        # desktop says running...
    fx.rows["antigravity-cli"].append(
        (sid, "CASCADE_RUN_STATUS_IDLE", 0, _iso(NOW), 5))
    src = fx.build()                          # ...CLI says idle: idle wins
    assert src.poll(NOW) is None


def test_scan_throttled(tmp_path):
    fx = FakeAntigravity(tmp_path)
    fx.add()
    src = fx.build()
    assert src.poll(NOW).state == "thinking"
    # Remove the DB; within scan interval the cached snapshot serves.
    (tmp_path / ".gemini" / "antigravity"
     / "conversation_summaries.db").unlink()
    assert src.poll(NOW + 1).state == "thinking"
    assert src.poll(NOW + 3) is None         # rescanned, gone


def test_privacy_no_body_title_or_session_id(tmp_path):
    fx = FakeAntigravity(tmp_path)
    sid = fx.add()
    src = fx.build()
    sig = src.poll(NOW)
    blob = repr(sig)
    assert SECRET not in blob and sid not in blob
    assert SECRET not in repr(collect_activity(tmp_path, NOW))


def test_parse_agy_usage_tightest_window():
    payload = {"status": "SUCCESS", "command": {"data": {"groups": [
        {"name": "Gemini", "buckets": [
            {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0.8},
            {"id": "gemini-weekly", "window": "weekly",
             "remaining_fraction": 0.35}]},
        {"name": "Claude", "buckets": [
            {"id": "3p-5h", "remaining_fraction": 0.5},
            {"id": "3p-7d", "remaining_fraction": 0.9},
            {"id": "bogus", "remaining_fraction": 0.1}]},
    ]}}}
    assert parse_agy_usage(payload) == {"gemini": 35.0, "claude_gpt": 50.0}
    assert parse_agy_usage({"status": "FAIL"}) == {}
    assert parse_agy_usage(None) == {}
    assert parse_agy_usage({"status": "SUCCESS"}) == {}


def test_quota_overlay_fresh_and_stale(tmp_path):
    src = AntigravitySource(home=tmp_path, quota=True,
                            quota_runner=lambda: {"gemini": 42.0})
    assert src.overlay(NOW) == {}            # never read: claim nothing
    src._quota = {"gemini": 42.0, "claude_gpt": 70.0}
    src._quota_at = NOW
    assert src.overlay(NOW + 10) == {"quota_pct": 42.0}   # tightest pool
    assert src.overlay(NOW + 151) == {"quota_pct": None}  # stale unknown
    assert AntigravitySource(home=tmp_path).overlay(NOW) == {}  # opt-in
