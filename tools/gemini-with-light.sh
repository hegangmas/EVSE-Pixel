#!/bin/sh
# Gemini CLI with the ambient light: mint thinking flow for the whole
# session, back to idle when you quit (ending a session is not a
# "done" celebration), red error if it crashes. Ctrl+C stays
# Gemini's own (cancel turn); the wrapper only ends when Gemini does.
# Note: this tracks the session, not individual turns -- waiting for
# your input still shows thinking until Gemini exposes a hook.
# Extra args pass through: tools/gemini-with-light.sh --model ...
set -eu
cd "$(dirname "$0")/.."
exec python3 -m host.ambient wrap --state thinking --done-state idle \
    -- gemini "$@"
