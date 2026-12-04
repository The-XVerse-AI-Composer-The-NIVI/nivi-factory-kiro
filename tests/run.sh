#!/usr/bin/env bash
# NIVI Factory regression suite (v0.19). Exit 0 = green. NIVI_SLOW=1 also replays recorded bundles in Docker.
set -euo pipefail
cd "$(dirname "$0")"
exec python3 -m unittest -v test_factory.py "$@"
