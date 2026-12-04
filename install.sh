#!/usr/bin/env bash
# The NIVI Factory installer (v0.20): makes a clone work on any PC, wherever it was cloned.
#
#   ./install.sh                         link the factory and its Claude Code agents / commands, then check
#   ./install.sh check                   only check (no change); exit 1 when something required is missing
#   ./install.sh --autoverse <dir>       this PC's autoverse checkout (written to config.local.yaml, not in git)
#   ./install.sh --workspace <dir>       this PC's X-Verse vNext workspace (same file)
#
# What it does:
#   - ~/xverse-factory -> this clone (agent and command texts say ~/xverse-factory). An existing ~/xverse-factory
#     that is another folder is never replaced: then it stops and says so.
#   - ~/.claude/agents/nivi-*.md and ~/.claude/commands/nivi*.md -> the clone's claude/ files. A regular file
#     with the same name is kept and reported (never overwritten).
#   - checks the tools and the folders in config.yaml `paths` and `vnext` (scripts/nivi_paths.py) and prints what is
#     missing. Missing optional parts (X-Verse vNext workspace, KBs) only lower what the factory can do.
set -uo pipefail
FACTORY=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
MODE=install
local_set() {   # local_set <section> <key> <value>: this PC's override in config.local.yaml
  python3 - "$FACTORY/config.local.yaml" "$1" "$2" "$3" <<'PY'
import sys, yaml
from pathlib import Path
f, sec, key, val = Path(sys.argv[1]), *sys.argv[2:]
d = (yaml.safe_load(f.read_text()) if f.exists() else None) or {}
d.setdefault(sec, {})[key] = val
f.write_text("# this PC only (install.sh); not in git\n" + yaml.safe_dump(d, sort_keys=False))
PY
  echo "  set   config.local.yaml $1.$2 = $3"
}
while [ $# -gt 0 ]; do
  case $1 in
    check) MODE=check ;;
    --autoverse) d=$(readlink -f "${2:?--autoverse <dir>}"); shift
      { [ -f "$d/run_autoverse.py" ] || [ -f "$d/autoverse.repos" ]; } || { echo "STOP: $d is not an autoverse checkout"; exit 1; }
      local_set paths autoverse "$d" ;;
    --workspace) local_set vnext workspace "$(readlink -f "${2:?--workspace <dir>}")"; shift ;;
    *) echo "unknown argument: $1"; exit 2 ;;
  esac
  shift
done
miss=0 warn=0
ok()   { printf '  ok    %s\n' "$*"; }
no()   { printf '  MISS  %s\n' "$*"; miss=$((miss + 1)); }
opt()  { printf '  --    %s\n' "$*"; warn=$((warn + 1)); }

link() {   # link <target> <link path>
  local t=$1 l=$2
  if [ -L "$l" ]; then
    [ "$(readlink -f "$l")" = "$(readlink -f "$t")" ] && return 0
    ln -sfn "$t" "$l" && echo "  link  $l -> $t (updated)"
  elif [ -e "$l" ]; then
    echo "  keep  $l is a regular file; not replaced (compare it with $t)"
  else
    ln -s "$t" "$l" && echo "  link  $l -> $t"
  fi
}

echo "NIVI Factory at $FACTORY"
if [ "$MODE" = install ]; then
  if [ -e "$HOME/xverse-factory" ] && [ "$(readlink -f "$HOME/xverse-factory")" != "$FACTORY" ]; then
    echo "  STOP  ~/xverse-factory is another folder ($(readlink -f "$HOME/xverse-factory")). Move it away or run the"
    echo "        factory from there; agent texts use ~/xverse-factory."
    exit 1
  fi
  [ "$FACTORY" = "$HOME/xverse-factory" ] || link "$FACTORY" "$HOME/xverse-factory"
  mkdir -p "$HOME/.claude/agents" "$HOME/.claude/commands"
  for f in "$FACTORY"/claude/agents/*.md; do link "$f" "$HOME/.claude/agents/$(basename "$f")"; done
  for f in "$FACTORY"/claude/commands/*.md; do link "$f" "$HOME/.claude/commands/$(basename "$f")"; done
  for f in "$FACTORY"/scripts/*.py "$FACTORY"/scripts/*.sh; do   # only real entry points (a shebang), not libraries
    [ "$(head -c2 "$f")" = '#!' ] && [ ! -x "$f" ] && chmod +x "$f"
  done
fi

echo "Tools"
for t in python3 git docker claude; do command -v "$t" >/dev/null && ok "$t" || no "$t"; done
python3 -c 'import yaml' 2>/dev/null && ok "python3 yaml" || no "python3 yaml (pip install pyyaml)"
command -v uv >/dev/null && ok "uv" || opt "uv (needed for the X-Verse vNext xdl tool)"
for t in xverse-kb score-kb; do command -v "$t" >/dev/null && ok "$t" || opt "$t (knowledge base CLI; agents lose KB lookups)"; done

echo "Folders (config.yaml paths; env NIVI_<KEY> overrides)"
P() { python3 -c "import sys; sys.path.insert(0, '$FACTORY/scripts'); import nivi_paths as n; print(getattr(n, '$1'))"; }
AV=$(P AUTOVERSE); TRY=$(P TRYOUT); XKB=$(P XVERSE_KB); SKB=$(P SCORE_KB); WS=$(P VNEXT_WS)
if [ -f "$AV/run_autoverse.py" ] || [ -f "$AV/autoverse.repos" ]; then ok "autoverse  $AV"
else no "autoverse  not found (looked at $AV, ~/autoverse, <workspace>/autoverse, next to the factory): ./install.sh --autoverse <dir>"; fi
if [ -d "$TRY" ]; then ok "tryout     $TRY"; elif [ "$MODE" = install ]; then mkdir -p "$TRY" && ok "tryout     $TRY (created)"; else opt "tryout     $TRY (created on install)"; fi
if [ -f "$AV/run_autoverse.py" ] || [ -f "$AV/autoverse.repos" ]; then
  if [ "$MODE" = install ]; then python3 "$FACTORY/scripts/signal_catalog.py" build | sed 's/^/  /'; fi
fi
[ -f "$FACTORY/cache/catalog/signal-catalog.json" ] && ok "signal catalog (factory cache)" \
  || no "signal catalog: run ./install.sh once the autoverse is found (ID collision checks need it)"
[ -d "$FACTORY/knowledge/guides" ] && ok "guides     $FACTORY/knowledge/guides" || no "guides     knowledge/guides missing"
[ -d "$XKB/chroma" ] && ok "xverse-kb  $XKB (optional RAG)" || opt "xverse-kb  $XKB (optional RAG search; agents read code instead)"
[ -d "$SKB/chroma" ] && ok "score-kb   $SKB (optional RAG)" || opt "score-kb   $SKB (optional S-CORE API / process search)"
[ -d "$WS" ] && ok "vnext ws   $WS" || opt "vnext ws   $WS (X-Verse vNext checkouts; \$XVERSE_WS or config vnext.workspace)"

echo "X-Verse vNext (xdl_bridge.py doctor --offline)"
python3 "$FACTORY/scripts/xdl_bridge.py" doctor --offline | sed 's/^/  /'

echo "Result: $miss missing, $warn optional missing"
[ "$miss" -eq 0 ]
