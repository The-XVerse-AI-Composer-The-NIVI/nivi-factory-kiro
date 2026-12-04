#!/usr/bin/env bash
# Create the spec workspace of a feature (design §7) outside ~/autoverse:
#   spec-init.sh <feature-slug> <UC-nnn> "<title>"
# -> ~/xverse-tryout/<feature>/specs/<nnn>-<feature>/UC-<nnn>-<feature>.md (from the template)
#    specs/ is its own local git repo (baselines are local tags; no remote).
set -euo pipefail
F=${NIVI_HOME:-$(cd "$(dirname "$0")/.." && pwd)}
feature=${1:?feature}; uc=${2:?UC-nnn}; title=${3:?title}
nnn=${uc#UC-}
TRYOUT=$(python3 -c "import sys; sys.path.insert(0, '$F/scripts'); import nivi_paths as n; print(n.TRYOUT)")
ws=$TRYOUT/$feature
case "$ws" in "$HOME/autoverse"*) echo "refusing: inside ~/autoverse"; exit 1;; esac
spec=$ws/specs/$nnn-$feature
mkdir -p "$spec"/{01-stakeholder-needs,02-subsystem-requirements,03-system-architecture/diagrams,04-readiness,10-teams,20-ecu-integration,30-system-verification,90-traceability/generated,changes,problems} "$ws/.factory"
doc=$spec/$uc-$feature.md
if [ ! -f "$doc" ]; then
  sed -e "s/UC-<NNN>/$uc/g" -e "s/<Feature name>/$title/g" -e "s/<YYYY-MM-DD>/$(date +%F)/" \
    "$F/templates/spec/UC-000-TEMPLATE.md" > "$doc"
fi
# Kiro edition: no Docker (no deployed X-Verse) -> nothing to guard
command -v docker >/dev/null && { [ -f "$ws/.factory/golden-snapshot.txt" ] || "$F/scripts/golden-guard.sh" snapshot "$ws/.factory/golden-snapshot.txt" >/dev/null; }
if [ ! -d "$ws/specs/.git" ]; then
  git -C "$ws/specs" init -q -b "tryout/$feature"
  git -C "$ws/specs" config user.name "NIVI Factory"
  git -C "$ws/specs" config user.email "nivi-factory@localhost"
fi
echo "$spec"
