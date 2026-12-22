#!/bin/sh
# make check with the ambient light: blue building column while it
# runs (heartbeat keeps it alive past the 30 s staleness window),
# warm-white done / red error on exit. Exit code is make's own.
# Extra args pass through: tools/check-with-light.sh -j4
set -eu
cd "$(dirname "$0")/.."
exec python3 -m host.ambient wrap --state building --progress 0.5 \
    -- make check "$@"
