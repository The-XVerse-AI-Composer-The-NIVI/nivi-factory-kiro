#!/usr/bin/env bash
# Create the try-out workspace of a feature (constitution v1.3): one git worktree per ~/autoverse repo, on the local
# branch nivi/<feature>, placed under ~/xverse-tryout/<feature>/ (never inside ~/autoverse). The history is the user's
# own repo (no clone, no duplicate); the user's folder and branch are never touched; nivi/* can never be pushed.
#   tryout-create.sh [--source autoverse|vnext] <feature> <repo-path-relative-to-autoverse | autoverse-root | xverse-studio | xverse-platform>...
# --source vnext (v0.22, request setting `source`): the repos come from the X-Verse vNext workspace (its pinned
# `autoverse` tree, plus `xverse-studio` and `xverse-platform`), branched from the exact commit each one is on (HEAD);
# the workspace checkouts themselves are never changed (constitution rule 1b).
set -euo pipefail
. "$(dirname "$0")/nivi-git-lib.sh"
BASE_BRANCH=${BASE_BRANCH:-HEAD}
SOURCE=vnext                     # v0.26 (P-003): the new X-Verse by default; --source autoverse is legacy
if [ "${1:-}" = "--source" ]; then SOURCE=${2:?autoverse|vnext}; shift 2; fi
if [ "$SOURCE" = vnext ]; then
  VWS=$(python3 "$(dirname "$0")/nivi_paths.py" vnext_ws)
  AV=$VWS/autoverse
  BASE_BRANCH=HEAD
  src_of() { case "$1" in autoverse-root) echo "$AV";; xverse-studio|xverse-platform) echo "$VWS/$1";; *) echo "$AV/$1";; esac; }
fi
feature=${1:?feature}; shift
ws=$HOME/xverse-tryout/$feature
case "$ws" in "$AV"*) echo "refusing: workspace inside $AV"; exit 1;; esac
mkdir -p "$ws"
for rel in "$@"; do
  src=$(src_of "$rel"); dst=$ws/$rel; br=nivi/$feature
  [ -e "$dst/.git" ] && { echo "exists: $dst"; continue; }
  mkdir -p "$(dirname "$dst")"
  if git -C "$src" show-ref --quiet --verify "refs/heads/$br"; then
    GIT_LFS_SKIP_SMUDGE=1 git -C "$src" worktree add --quiet "$dst" "$br"
  else
    base=$BASE_BRANCH; [ "$base" = HEAD ] && base=$(git -C "$src" rev-parse HEAD)
    GIT_LFS_SKIP_SMUDGE=1 git -C "$src" worktree add --quiet -b "$br" "$dst" "$base"
  fi
  no_push_branch "$src" "$br"
  install_push_guard "$src"
  git -C "$dst" lfs checkout >/dev/null 2>&1 || true
  echo "$rel @ $(git -C "$dst" rev-parse --short HEAD) on $br (worktree of $src, push blocked)"
done
