#!/usr/bin/env bash
# Golden guard: proves the factory left no trace in the deployed X-Verse baseline.
# It does NOT require ~/autoverse to be unchanged (the user works there); it checks
# that nothing the factory could do happened there. v1.2: working-tree edits and local nivi/* branches are
# allowed; v1.3 adds local commits on nivi/* and worktrees under ~/xverse-tryout (see traces()).
#   golden-guard.sh snapshot <file>   record the deployed image tags -> IDs (+ running containers, informational)
#   golden-guard.sh check <file>      every deployed tag still has its recorded ID, no factory traces
# You may start or stop your deployed stack at any time; only a retagged or rebuilt
# deployed image, or a factory trace in ~/autoverse, fails the guard.
set -euo pipefail
NP="python3 -c 'import sys; sys.path.insert(0, \"$(dirname "$(readlink -f "$0")")\"); import nivi_paths as n; print(getattr(n, sys.argv[1]))'"
AV=${AUTOVERSE:-$(eval "$NP AUTOVERSE")}      # v0.20: config.yaml paths (portable), env AUTOVERSE wins
mode=${1:?snapshot|check}; snap=${2:?snapshot file}

state() {
  echo "# images"
  { docker ps --format '{{.Image}}'; grep -h '^image ' "$snap" 2>/dev/null | awk '{print $2}'; } | sort -u |
  while read -r img; do
    [ -n "$img" ] || continue
    case $img in xverse-tryout/*) continue ;; esac
    echo "image $img $(docker image inspect --format '{{.Id}}' "$img" 2>/dev/null)"
  done
  echo "# containers (informational)"
  docker ps --format 'container {{.Names}} {{.Image}}' | sort
}

images_unchanged() {   # a tag that was recorded with an ID must still have that ID (or be untagged by the user)
  local bad=0
  while read -r _ img id; do
    [ -n "${id:-}" ] || continue
    now=$(docker image inspect --format '{{.Id}}' "$img" 2>/dev/null || true)
    if [ -n "$now" ] && [ "$now" != "$id" ]; then echo "CHANGED: $img $id -> $now"; bad=1; fi
  done < <(grep '^image ' "$snap")
  return $bad
}

traces() {
  # v1.3: allowed = local nivi/* branches with factory commits, worktrees under ~/xverse-tryout, the NIVI push guard.
  # Traces = factory commits on any other branch or tag, tryout/* branches, worktrees elsewhere, a nivi/* branch
  # without the push block, nivi/* branches without the push guard hook.
  local bad=0 TRY
  TRY=$(eval "$NP TRYOUT")
  for g in "$AV/.git" $(find "$AV" -mindepth 2 -maxdepth 3 -name .git -not -path "$AV/xverse-kb/*"); do
    local r=${g%/.git} other nivi
    if git -C "$r" --no-optional-locks for-each-ref --format='%(refname)' 'refs/heads/tryout/*' | grep -q .; then
      echo "TRACE: tryout branch in $r"; bad=1; fi
    other=$(git -C "$r" --no-optional-locks for-each-ref --format='%(refname)' refs/heads refs/tags | grep -v '^refs/heads/nivi/' || true)
    if [ -n "$other" ] && [ -n "$(git -C "$r" --no-optional-locks log -1 --format=%h --author='nivi-factory@localhost' --author='nivi@local' $other 2>/dev/null)" ]; then
      echo "TRACE: factory commit on a non-nivi branch or tag in $r"; bad=1; fi
    local rr tt
    rr=$(readlink -f "$r"); tt=$(readlink -f "$TRY")   # v0.28.3: git prints real paths (the workspace may be a symlink)
    while read -r wt; do
      wt=$(readlink -f "$wt" 2>/dev/null || echo "$wt")
      case "$wt" in "$r"|"$rr"|"$TRY"/*|"$tt"/*) ;; *) echo "TRACE: worktree outside ~/xverse-tryout: $wt"; bad=1 ;; esac
    done < <(git -C "$r" --no-optional-locks worktree list --porcelain | sed -n 's/^worktree //p')
    nivi=$(git -C "$r" --no-optional-locks for-each-ref --format='%(refname:short)' 'refs/heads/nivi/*')
    for b in $nivi; do
      [ "$(git -C "$r" config "branch.$b.pushRemote" || true)" = nivi-no-push ] || { echo "TRACE: $b in $r can be pushed"; bad=1; }
    done
    if [ -n "$nivi" ] && ! grep -qs "NIVI push guard" "$g/hooks/pre-push"; then
      echo "TRACE: nivi branches in $r without the push guard hook"; bad=1; fi
  done
  return $bad
}

case $mode in
  snapshot) state > "$snap"; echo "snapshot written: $snap" ;;
  check)
    images_unchanged && echo "deployed images: unchanged" || { echo "GOLDEN GUARD FAIL: a deployed image was retagged or rebuilt"; exit 1; }
    if docker ps --format '{{.Names}}' | grep -Eq '^(xvt-|xverse-tryout)'; then echo "note: try-out containers running"; fi
    traces && echo "no factory traces in $AV" || { echo "GOLDEN GUARD FAIL"; exit 1; }
    echo "GOLDEN GUARD PASS" ;;
  *) echo "usage: $0 snapshot|check <file>"; exit 2 ;;
esac
