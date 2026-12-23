"""Unified ambient daemon: state sources -> arbitration -> 8x8 rendering.

See docs/product/ambient-daemon.md for architecture and extension points.
"""
from .core import (PRIORITY, Arbiter, CrossFader, Signal, StateSource,
                   get_renderer, register_renderer, registered_states)
from . import render as _render  # noqa: F401  (registers built-in renderers)
from .render import IDENTITY, NO_QUOTA, overlay_quota_split, render_split
from .daemon import AmbientDaemon
from .sources import (DEFAULT_STATE_FILE, AgentStateFileSource, ClockSource,
                      SystemSource, write_agent_state)
from .codex import CodexRolloutSource
from .antigravity import AntigravitySource
from .events import (DEFAULT_INBOX_DIR, EventStore, InboxEventSource,
                     write_event)

__all__ = [
    "PRIORITY", "Arbiter", "CrossFader", "Signal", "StateSource",
    "get_renderer", "register_renderer", "registered_states",
    "AmbientDaemon", "IDENTITY", "NO_QUOTA",
    "overlay_quota_split", "render_split", "DEFAULT_STATE_FILE", "AgentStateFileSource",
    "ClockSource", "SystemSource", "write_agent_state",
    "CodexRolloutSource", "AntigravitySource",
    "DEFAULT_INBOX_DIR", "EventStore", "InboxEventSource", "write_event",
]
