#!/usr/bin/env bash
# One-off (factory 0.11, constitution v1.3): turn the try-out clones of a feature into worktrees of the ~/autoverse repos.
# Every tryout/<x> branch of the clone becomes the local branch nivi/<x> in the ~/autoverse repo (same commits, push
# blocked); the clone is moved to <ws>/.clones-old/<repo> and a worktree takes its place on the same branch.
#   migrate-to-worktrees.sh <feature> <repo-rel>...
set -euo pipefail
. "$(dirname "$0")/nivi-git-lib.sh"
feature=${1:?feature}; shift
ws=$HOME/xverse-tryout/$feature
for rel in "$@"; do
  d=$ws/$rel; src=$(src_of "$rel"); old=$ws/.clones-old/$rel
  [ -d "$d/.git" ] || { echo "$rel: not a clone (already migrated?)"; continue; }
  [ -z "$(git -C "$d" status --porcelain --untracked-files=no)" ] || { echo "$rel: clone has uncommitted changes, skipped"; exit 1; }
  cur=$(git -C "$d" branch --show-current); head=$(git -C "$d" rev-parse HEAD)
  for b in $(git -C "$d" for-each-ref --format='%(refname:short)' 'refs/heads/tryout/*'); do
    nb=nivi/${b#tryout/}
    git -C "$src" show-ref --quiet --verify "refs/heads/$nb" && { echo "$rel: $nb already exists in $src"; exit 1; }
    git -C "$src" fetch --quiet --no-tags "$d" "refs/heads/$b:refs/heads/$nb"
    no_push_branch "$src" "$nb"
  done
  install_push_guard "$src"
  mkdir -p "$(dirname "$old")"; mv "$d" "$old"
  GIT_LFS_SKIP_SMUDGE=1 git -C "$src" worktree add --quiet "$d" "nivi/${cur#tryout/}"
  git -C "$d" lfs checkout >/dev/null 2>&1 || true
  [ "$(git -C "$d" rev-parse HEAD)" = "$head" ] || { echo "$rel: HEAD mismatch after migration"; exit 1; }
  echo "$rel: worktree of $src on nivi/${cur#tryout/} @ ${head:0:7}; branches: $(git -C "$src" for-each-ref --format='%(refname:short)' 'refs/heads/nivi/*' | tr '\n' ' ')"
done
