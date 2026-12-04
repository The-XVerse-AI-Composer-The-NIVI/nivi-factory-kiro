#!/usr/bin/env bash
# devcontainer-for.sh <dir>: id of the running container that bind-mounts <dir> (v0.26, P-003). A recipe builds in the
# devcontainer of the tree it deploys to, never "the first container of image X" (the PO may run one per tree).
set -euo pipefail
want=$(readlink -f "${1:?dir}")
for c in $(docker ps -q); do
  for s in $(docker inspect -f '{{range .Mounts}}{{if eq .Type "bind"}}{{.Source}} {{end}}{{end}}' "$c"); do
    [ "$(readlink -f "$s")" = "$want" ] && { echo "$c"; exit 0; }
  done
done
echo "no running devcontainer mounts $want (start it with your devcontainer tooling)" >&2
exit 1
