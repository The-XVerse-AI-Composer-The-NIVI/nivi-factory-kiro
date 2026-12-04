#!/usr/bin/env bash
# Import a source tree that is NOT an ~/autoverse repo (e.g. an Android app delivered as a folder or zip, no git) into
# the try-out workspace as a local repo (v0.12): ~/xverse-tryout/<feature>/<rel>, no remote, push guard installed.
# The PO's source folder is only read. Its content becomes one baseline commit on the base branch; the factory works
# on nivi/<feature>. Secrets (keystores, keys, .env) stay in the working tree (the build may need them) but are
# excluded from git, so they never reach a commit, a patch, a delivery bundle or a brief.
#   tryout-import.sh <feature> <source dir> <rel path in the workspace, e.g. android/digital-cluster-app>
set -euo pipefail
. "$(dirname "$0")/nivi-git-lib.sh"
BASE_BRANCH=${BASE_BRANCH:-main}   # v0.26: a new local repo (no X-Verse branch name)
feature=${1:?feature}; src=$(cd "${2:?source dir}" && pwd); rel=${3:?rel path}
ws=$HOME/xverse-tryout/$feature; dst=$ws/$rel
case "$dst" in "$AV"*) echo "refusing: destination inside $AV"; exit 1;; esac
[ -e "$dst/.git" ] && { echo "exists: $dst ($(git -C "$dst" branch --show-current))"; exit 0; }
mkdir -p "$dst"
rsync -a --exclude '.git/' --exclude 'build/' --exclude '.gradle/' --exclude '__pycache__/' --exclude '.idea/' \
      --exclude 'local.properties' "$src/" "$dst/"
git -C "$dst" init -q -b "$BASE_BRANCH"
git -C "$dst" config user.name "NIVI Factory"; git -C "$dst" config user.email "nivi-factory@localhost"
SECRETS='*.keystore *.jks *.p12 *.pem *.key .env google-services.json'
for p in $SECRETS; do echo "$p" >> "$dst/.git/info/exclude"; done
git -C "$dst" add -A
git -C "$dst" commit -q -m "baseline: import of $src as given by the PO ($(date -I)) [NIVI $feature]"
git -C "$dst" checkout -q -b "nivi/$feature"
no_push_branch "$dst" "nivi/$feature"; install_push_guard "$dst"
kept=$(cd "$dst" && git ls-files --others --ignored --exclude-standard | grep -E '\.(keystore|jks|p12|pem|key)$' || true)
echo "$rel @ $(git -C "$dst" rev-parse --short HEAD) on nivi/$feature (local repo, base $BASE_BRANCH, no remote, push blocked)"
[ -n "$kept" ] && echo "secrets kept untracked (excluded from git): $(echo $kept)"
exit 0
