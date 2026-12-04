#!/usr/bin/env bash
# NIVI delivery: apply every team's patches of this feature to an X-Verse checkout, in the tested order (v0.9).
#   ./deploy.sh check   [--target DIR]   dry run: repos present, touched files free of your own edits, patches apply
#   ./deploy.sh apply   [--target DIR]   check, then apply all patches (working tree only: no commit, stash or branch)
#   ./deploy.sh status  [--target DIR]   applied / not applied / changed, per repo
#   --skip REPO (check/apply/status, repeatable): leave out a repo that is not deployed into DIR (e.g. an APK)
#   ./deploy.sh undo                     reverse-apply exactly what the last apply put in, newest patch first
# DIR defaults to the manifest's deploy_root (the new X-Verse workspace, v0.26). Each apply is logged in ~/xverse-factory/patches/<feature>/APPLIED; a copy of what
# was applied is kept in ~/xverse-factory/patches/<feature>/deployed/ so `undo` works even if this folder is rebuilt.
set -euo pipefail
D="$(cd "$(dirname "$0")" && pwd)"
cmd=${1:-check}; shift || true
# v0.26 (P-003): the new X-Verse workspace (manifest deploy_root; targets autoverse/<repo>, xverse-studio). A manifest
# without deploy_root is an older delivery whose targets are relative to an autoverse checkout.
TARGET=$(sed -n 's/^deploy_root: *//p' "$(cd "$(dirname "$0")" && pwd)/manifest.yaml")
LEGACY=0; [ -n "$TARGET" ] || { TARGET=$HOME/autoverse; LEGACY=1; }
SKIP=()
while [ $# -gt 0 ]; do
  case $1 in --target) TARGET=$(cd "${2:?--target DIR}" && pwd); shift 2 ;;
    --skip) SKIP+=("${2:?--skip REPO}"); shift 2 ;;   # a repo not deployed into TARGET (e.g. an app shipped as APK)
    *) echo "unknown option $1"; exit 2 ;; esac
done
FEATURE=$(sed -n 's/^feature: *//p' "$D/manifest.yaml")
P=${NIVI_PATCHES:-$HOME/xverse-factory/patches}/$FEATURE
LIST=$D/.deploy/deploy.list
if [ ${#SKIP[@]} -gt 0 ]; then              # filtered copy of the list without the skipped repos
  L2=$(mktemp); printf '%s\n' "${SKIP[@]}" | awk -F'\t' 'NR==FNR {s[$1]=1; next} !($1 in s)' - "$LIST" > "$L2"
  LIST=$L2; trap 'rm -f "$L2"' EXIT
fi
log() { mkdir -p "$P"; echo "$(date -Iseconds) $*" >> "$P/APPLIED"; }
repos() { awk -F'\t' 'NF==3 && !s[$1]++ {print $1 "\t" $2}' "$1"; }
dir_of() { [ "$1" = "." ] && echo "$TARGET" || echo "$TARGET/$1"; }

check() {   # 0 = every repo can take the patches
  local bad=0 t s r f
  while IFS=$'\t' read -r t s; do
    r=$(dir_of "$t")
    if ! [ "$(git -C "$r" rev-parse --show-toplevel 2>/dev/null)" = "$(cd "$r" 2>/dev/null && pwd -P)" ]; then
      echo "FAIL  $t: $r is not a git repo"; bad=1; continue; fi
    mapfile -t f < "$D/.deploy/files/$s.txt"
    own=$(git --no-optional-locks -C "$r" status --porcelain -- "${f[@]}")
    if [ -n "$own" ]; then
      echo "FAIL  $t: your own uncommitted edits in files this delivery changes:"; echo "$own" | sed 's/^/        /'; bad=1
    elif git -C "$r" apply --check --whitespace=nowarn "$D/.deploy/combined/$s.patch" 2>/dev/null; then
      echo "OK    $t ($(git -C "$r" rev-parse --abbrev-ref HEAD)): ${#f[@]} file(s), $(grep -c "^$t	" "$LIST") patch(es)"
    elif git -C "$r" apply -R --check "$D/.deploy/combined/$s.patch" 2>/dev/null; then
      echo "FAIL  $t: already applied (./deploy.sh undo first)"; bad=1
    else
      echo "FAIL  $t: the patches do not apply on $(git -C "$r" rev-parse --abbrev-ref HEAD) $(git -C "$r" rev-parse --short HEAD)"
      echo "        (built on $(sed -n 's/^base_branch: *//p' "$D/manifest.yaml"); git -C $r apply --check -v $D/.deploy/combined/$s.patch)"
      bad=1
    fi
  done < <(repos "$LIST")
  return $bad
}

case $cmd in
  check)
    echo "delivery $FEATURE → $TARGET (dry run, nothing changed)"
    if check; then echo "CHECK PASS: run ./deploy.sh apply"; else echo "CHECK FAIL: nothing was changed"; exit 1; fi ;;
  apply)
    [ -e "$P/deployed/list" ] && { echo "a delivery of $FEATURE is already applied ($P/deployed): ./deploy.sh undo first"; exit 1; }
    check || { echo "APPLY REFUSED: nothing was changed"; exit 1; }
    rm -rf "$P/deployed.new"; mkdir -p "$P/deployed.new"
    n=0; : > "$P/deployed.new/list"
    while IFS=$'\t' read -r t s f; do
      [ -n "$t" ] || continue
      n=$((n + 1)); c=$(printf '%03d-%s' $n "$(basename "$f")")
      cp "$D/$f" "$P/deployed.new/$c"
      printf '%s\t%s\t%s\n' "$(dir_of "$t")" "$c" "$f" >> "$P/deployed.new/list"
    done < "$LIST"
    while IFS=$'\t' read -r t s; do
      cp "$D/.deploy/combined/$s.patch" "$P/deployed.new/combined-$s.patch"; printf '%s\t%s\n' "$(dir_of "$t")" "$s"
    done < <(repos "$LIST") > "$P/deployed.new/repos"
    mv "$P/deployed.new" "$P/deployed"
    done_=()
    while IFS=$'\t' read -r r c f; do
      if git -C "$r" apply --whitespace=nowarn "$P/deployed/$c"; then
        done_+=("$r	$c"); echo "applied $f"
      else
        echo "FAILED  $f in $r: taking the ${#done_[@]} applied patch(es) out again"
        for ((i=${#done_[@]}-1; i>=0; i--)); do git -C "${done_[i]%%	*}" apply -R "$P/deployed/${done_[i]#*	}"; done
        rm -rf "$P/deployed"; log "apply of $D FAILED at $f, rolled back"; exit 1
      fi
    done < "$P/deployed/list"
    log "applied $D to $TARGET (${#done_[@]} patches, working tree only, no commit); undo: $D/deploy.sh undo"
    echo; echo "DONE: ${#done_[@]} patch(es) applied to $TARGET (working tree only, nothing committed)."
    echo "Next, build and start X-Verse with your own tooling:"
    while IFS=$'\t' read -r t s; do
      r=$(dir_of "$t"); [ -x "$r/make.sh" ] && echo "  (cd $r && ./make.sh)" || echo "  $r: rebuild as usual"
    done < <(repos "$LIST")
    if [ "$LEGACY" = 1 ]; then echo "  (cd $TARGET && python3 run_autoverse.py)"
    else echo "  restart Studio (the workspace's start script) and start the run in Studio"; fi
    echo "Take it out again: $D/deploy.sh undo" ;;
  status)
    while IFS=$'\t' read -r t s; do
      r=$(dir_of "$t")
      if ! [ -d "$r/.git" ]; then st="not in $TARGET (deployed outside it, e.g. as an APK)"
      elif git -C "$r" apply -R --check "$D/.deploy/combined/$s.patch" 2>/dev/null; then st="applied"
      elif git -C "$r" apply --check "$D/.deploy/combined/$s.patch" 2>/dev/null; then st="not applied"
      else st="changed (partly applied, other edits, or another base)"; fi
      echo "$t: $st"
    done < <(repos "$LIST")
    [ -e "$P/deployed/list" ] && echo "last apply recorded in $P/deployed" || true ;;
  undo)
    [ -e "$P/deployed/list" ] || { echo "nothing recorded as applied for $FEATURE ($P/deployed)"; exit 1; }
    # first prove the whole set comes out cleanly, per repo, with the combined patch saved at apply time
    while IFS=$'\t' read -r r s; do
      git -C "$r" apply -R --check "$P/deployed/combined-$s.patch" 2>/dev/null || {
        echo "UNDO REFUSED: $r was edited after apply, the delivery no longer reverses cleanly; nothing changed"; exit 1; }
    done < "$P/deployed/repos"
    mapfile -t rows < <(tac "$P/deployed/list")
    for row in "${rows[@]}"; do IFS=$'\t' read -r r c f <<< "$row"
      git -C "$r" apply -R --whitespace=nowarn "$P/deployed/$c"
      echo "removed $f"; done
    mv "$P/deployed" "$P/undone-$(date +%Y%m%d-%H%M%S)"
    log "undo of $FEATURE delivery: all patches reverse-applied"
    echo "DONE: the delivery is taken out; check with: git -C <repo> status ($(cut -f1 "$P"/undone-*/list 2>/dev/null | sort -u | tr '\n' ' '))" ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac
