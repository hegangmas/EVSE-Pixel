#!/bin/sh
set -eu
case "${1:-}" in
 A|B|C|D|E|F|G|H|I|J) ;;
 *) echo "Use sh tools/worktree.sh A (A-J)"; exit 1;;
esac
root=$(git rev-parse --show-toplevel)
dest="$HOME/.codex/worktrees/evse-pixel-$1/EVSE-Pixel"
git worktree add -b "task/$1" "$dest" main
for p in .tools .venv; do
 if [ -d "$root/$p" ]; then ln -s "$root/$p" "$dest/$p"; fi
done
echo "$dest"
