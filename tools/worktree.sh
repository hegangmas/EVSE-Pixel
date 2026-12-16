#!/bin/sh
set -eu
case "${1:-}" in
 A|B|C|D|E|F|G|H|I|J) ;;
 *) echo "Use sh tools/worktree.sh A (A-J)"; exit 1;;
esac
root=$(git rev-parse --show-toplevel)
dest="${WORKTREE_ROOT:-$HOME/.codex/worktrees}/evse-pixel-$1/EVSE-Pixel"
base="${PIXEL_BASE:-origin/task/G}"
if [ "$base" = origin/task/G ]; then git fetch origin task/G; fi
git merge-base --is-ancestor bc93fb3 "$base" || {
 echo "Missing integration contracts. Use origin/task/G." >&2; exit 1;
}
git worktree add --no-track -b "task/$1" "$dest" "$base"
for p in .tools .venv; do
 if [ -d "$root/$p" ]; then ln -s "$root/$p" "$dest/$p"; fi
done
echo "$dest"
