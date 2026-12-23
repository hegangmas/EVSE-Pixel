#!/usr/bin/env python3
"""CLI: python3 -m host.ambient [--mock] [--state-file PATH] [--seconds N]
        python3 -m host.ambient set <state> [--progress N] [--state-file PATH]
        python3 -m host.ambient wrap [--state S] [--done-state S] -- <cmd...>
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from host.ambient import AmbientDaemon  # noqa: E402
from host.ambient.render import STATES  # noqa: E402
from host.ambient.sources import (  # noqa: E402
    DEFAULT_STATE_FILE, AgentStateFileSource, ClockSource, SystemSource,
    write_agent_state)


def _run_daemon(args) -> int:
    sources = [AgentStateFileSource(args.state_file)]
    poll_interval = 0.5
    if args.codex or args.codex_quota:
        from host.ambient.codex import CodexRolloutSource
        sources.append(CodexRolloutSource(quota=args.codex_quota))
    if args.antigravity or args.antigravity_quota:
        from host.ambient.antigravity import AntigravitySource
        sources.append(AntigravitySource(quota=args.antigravity_quota))
    if args.inbox:
        from host.ambient.events import InboxEventSource
        sources.append(InboxEventSource(args.inbox_dir)
                       if args.inbox_dir else InboxEventSource())
    if args.typing:
        from host.ambient.typing import TypingSource
        typing = TypingSource()
        if typing.available:
            sources.append(typing)
            poll_interval = 0.1  # 10 Hz so fast bursts are not capped at 2 keys/s
        else:
            print("typing source unavailable on this platform; ignored")
    if not args.no_system:
        sources.append(SystemSource())
    clock_arg = None if args.no_night else ClockSource()
    if args.mock:
        count = [0]

        def send(frame):
            assert len(frame) == 192
            count[0] += 1

        daemon = AmbientDaemon(
            sources=sources, clock=clock_arg, send=send,
            poll_interval=poll_interval)
        frames = daemon.run(seconds=args.seconds or 2.0)
        print(f"mock: {frames} frames rendered")
        return 0

    from host.lib.serial_v1 import connection, find_port
    t0 = time.monotonic()
    while True:
        if args.seconds > 0 and time.monotonic() - t0 >= args.seconds:
            return 0
        try:
            port = find_port(args.port)
            print(f"ambient daemon -> {port} (Ctrl+C to stop)", flush=True)
            with connection(port) as dev:
                dev.request(0x13, bytes([22, 72, 72, 78, 1]))
                dev.request(0x11, bytes([max(0, min(100, args.brightness))]))
                daemon = AmbientDaemon(
                    sources=sources,
                    clock=clock_arg,
                    send=lambda f: dev.request(0x10, f),
                    poll_interval=poll_interval)
                remaining = 0.0
                if args.seconds > 0:
                    remaining = max(0.1, args.seconds - (time.monotonic() - t0))
                daemon.run(seconds=remaining)
            if args.seconds > 0:
                return 0
        except KeyboardInterrupt:
            print("\nStopped.")
            return 0
        except Exception as exc:  # board unplugged: wait and reconnect
            msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            print(f"\rWaiting for EVSE-Pixel ({msg})...   ", end="", flush=True)
            time.sleep(0.8)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="host.ambient", description=__doc__)
    sub = p.add_subparsers(dest="cmd")
    p.add_argument("--mock", action="store_true", help="offline render, no serial")
    p.add_argument("--port", help="explicit serial port")
    p.add_argument("--brightness", type=int, default=100)
    p.add_argument("--no-night", action="store_true",
                   help="disable 22:00-07:00 night dimming modulation")
    p.add_argument("--seconds", type=float, default=0.0,
                   help="run N seconds then exit (mock default 2)")
    p.add_argument("--codex", action="store_true",
                   help="Codex/ChatGPT desktop rollout tail source "
                        "(opt-in; reads event type names only, "
                        "never message bodies)")
    p.add_argument("--codex-quota", action="store_true",
                   help="also read numeric rate_limits from Codex "
                        "token_count events for the left quota bar "
                        "(implies --codex)")
    p.add_argument("--typing", action="store_true",
                   help="typing heatmap source (opt-in; rhythm only, "
                        "never key content)")
    p.add_argument("--antigravity", action="store_true",
                   help="Antigravity activity source (opt-in; reads "
                        "run-state metadata only, never bodies; "
                        "busy/idle only, no waiting/done)")
    p.add_argument("--antigravity-quota", action="store_true",
                   help="also poll `agy usage --json` once a minute "
                        "for the quota bar overlay (implies "
                        "--antigravity)")
    p.add_argument("--inbox", action="store_true",
                   help="five-class event inbox source (opt-in; "
                        "JSON drops in ~/.evse-pixel/inbox/)")
    p.add_argument("--inbox-dir", default=None,
                   help="inbox directory (default ~/.evse-pixel/inbox)")
    p.add_argument("--no-system", action="store_true",
                   help="disable CPU/mem/thermal backdrop source")
    p.add_argument("--state-file", default=str(DEFAULT_STATE_FILE))
    s = sub.add_parser("set", help="write agent state file (for wrappers/hooks)")
    s.add_argument("state", choices=sorted(STATES))
    s.add_argument("--progress", type=float, default=0.0)
    s.add_argument("--state-file", default=str(DEFAULT_STATE_FILE))
    e = sub.add_parser(
        "emit", help="write one telemetry event JSON into the inbox "
                     "(quota/session/dispatch/task/decision)")
    e.add_argument("json", help="event as a JSON object string")
    e.add_argument("--inbox-dir", default=None)
    w = sub.add_parser(
        "wrap", help="run a command with light tracking "
                     "(heartbeat + done/error on exit, exit code preserved)")
    w.add_argument("--state", choices=sorted(STATES), default="thinking",
                   help="state while the command runs (default thinking)")
    w.add_argument("--progress", type=float, default=0.0)
    w.add_argument("--done-state", choices=sorted(STATES), default="done",
                   help="state on exit code 0 (default done; "
                        "use idle for interactive sessions)")
    w.add_argument("--state-file", default=str(DEFAULT_STATE_FILE))
    w.add_argument("command", nargs=argparse.REMAINDER,
                   help="command to run, after --")
    args = p.parse_args(argv)
    if args.cmd == "set":
        write_agent_state(args.state_file, args.state, args.progress)
        print(f"{args.state} -> {args.state_file}")
        return 0
    if args.cmd == "emit":
        import json as _json
        from host.ambient.events import DEFAULT_INBOX_DIR, write_event
        try:
            raw = _json.loads(args.json)
            dest = write_event(args.inbox_dir or DEFAULT_INBOX_DIR, raw)
        except Exception as exc:
            print(f"emit: {exc}", file=sys.stderr)
            return 2
        print(f"event -> {dest}")
        return 0
    if args.cmd == "wrap":
        from host.ambient.wrap import run_wrapped
        command = args.command[1:] if args.command[:1] == ["--"] \
            else args.command
        if not command:
            w.error("wrap needs a command after --")
        code = run_wrapped(command, args.state_file,
                           running_state=args.state,
                           progress=args.progress,
                           success_state=args.done_state)
        if code == 127:
            print(f"wrap: command not found: {command[0]}", file=sys.stderr)
        return code
    return _run_daemon(args)


if __name__ == "__main__":
    raise SystemExit(main())
