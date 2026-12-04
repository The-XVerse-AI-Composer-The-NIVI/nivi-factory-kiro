#!/usr/bin/env bash
# Shared helpers for the v1.3 workspace (constitution §1): worktrees of the ~/autoverse repos on local nivi/* branches.
# Source it; it defines functions only.
AV=${AUTOVERSE:-$HOME/autoverse}
NO_PUSH=nivi-no-push            # non-existent remote: branch.<nivi/*>.pushRemote

# install_push_guard <repo>: a pre-push hook that refuses every nivi/* ref, then runs the repo's previous hook
# (kept as pre-push.user, e.g. the Git LFS hook) with the same arguments and input.
install_push_guard() {
  local repo=$1 hooks
  hooks=$(git -C "$repo" rev-parse --git-common-dir)/hooks
  case "$hooks" in /*) ;; *) hooks=$repo/$hooks ;; esac
  mkdir -p "$hooks"
  if [ -f "$hooks/pre-push" ] && ! grep -q "NIVI push guard" "$hooks/pre-push"; then
    mv "$hooks/pre-push" "$hooks/pre-push.user"
  fi
  cat > "$hooks/pre-push" <<'EOF'
#!/bin/sh
# NIVI push guard (constitution v1.3): factory branches and refs never leave this PC.
in=$(cat)
if printf '%s\n' "$in" | awk '{print $1; print $3}' | grep -qE '^refs/(heads/nivi/|nivi/)'; then
  echo >&2 "NIVI push guard: refusing to push nivi/* (local factory work). Push your own branches only."
  exit 1
fi
h=$(dirname "$0")/pre-push.user
[ -x "$h" ] && { printf '%s\n' "$in" | "$h" "$@"; exit $?; }
exit 0
EOF
  chmod +x "$hooks/pre-push"
}

# no_push_branch <repo> <branch>
no_push_branch() { git -C "$1" config "branch.$2.pushRemote" "$NO_PUSH"; }

# src_of <rel>: the ~/autoverse repo for a workspace-relative repo path ("autoverse-root" = ~/autoverse itself)
src_of() { [ "$1" = autoverse-root ] && echo "$AV" || echo "$AV/$1"; }
