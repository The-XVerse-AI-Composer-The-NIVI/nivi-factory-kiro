# shellcheck shell=bash
# Shared helpers for the NIVI system tests (template: templates/system/zenoh-someip). Sourced by T-*.sh.
set -u

XVT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
XVT_PROJECT="${PROJECT:?PROJECT is set by the orchestrator (xvt-<feature>)}"
XVT_IMAGE="${XVT_IMAGE:-xverse-tryout/__FEATURE__/zenoh-someip-bridge:integrated}"
DC=(docker compose -p "$XVT_PROJECT" -f "$XVT_DIR/compose.yaml")

: "${OUT:=$XVT_DIR/out/$(date -u +%Y%m%dT%H%M%SZ)}"
mkdir -p "$OUT"
TIMELINE="$OUT/timeline.csv"
[[ -f "$TIMELINE" ]] || echo "time,signal,value" > "$TIMELINE"

log()  { echo "[$(date -u +%H:%M:%S)] $*" | tee -a "$OUT/test.log" >&2; }
fail() { log "FAIL: $*"; echo "FAIL: $*" > "$OUT/verdict.txt"; exit 1; }
pass() { log "PASS: $*"; echo "PASS: $*" > "$OUT/verdict.txt"; exit 0; }
tl()   { printf '%s,%s,%s\n' "$1" "$2" "$3" >> "$TIMELINE"; }   # time,signal,value

# Golden rule / run lock: refuse while the deployed X-Verse stack is up
# (constitution §1.4). Container names from run_autoverse.py and scripts/ctl.sh.
xvt_run_lock() {
    command -v docker >/dev/null || fail "docker not found"
    local n
    for n in autoverse-zenoh-router bridge-e2e; do
        if [[ -n "$(docker ps -q -f "name=^${n}$")" ]]; then
            fail "run lock: deployed container '$n' is running; stop the deployed stack first"
        fi
    done
    docker image inspect "$XVT_IMAGE" >/dev/null 2>&1 || fail "image $XVT_IMAGE not present (integrator step B12 not done?)"
}

xvt_up() {
    "${DC[@]}" up -d --quiet-pull >>"$OUT/compose.log" 2>&1 || fail "compose up failed (see $OUT/compose.log)"
}

xvt_down() {
    "${DC[@]}" ps -a >>"$OUT/compose.log" 2>&1 || true
    "${DC[@]}" logs -t --no-color >"$OUT/compose-logs.txt" 2>&1 || true
    "${DC[@]}" cp dut:/var/log/xvt/. "$OUT/" >>"$OUT/compose.log" 2>&1 || true
    if [[ "${KEEP_UP:-0}" != "1" ]]; then
        "${DC[@]}" down -v --remove-orphans >>"$OUT/compose.log" 2>&1 || true
    fi
}

# Run a command inside the DUT container (no tty).
dut() { "${DC[@]}" exec -T dut bash -c "$1"; }

# wait_for <timeout_s> <container-file> <fixed-string>
wait_for() {
    local t="$1" f="$2" s="$3" i
    for ((i = 0; i < t * 2; i++)); do
        dut "grep -aqF -- $(printf '%q' "$s") $f 2>/dev/null" && return 0
        sleep 0.5
    done
    return 1
}

# zput <key> <value>: Zenoh PUT through the router REST plugin, from inside the
# internal network (bash /dev/tcp; the image has no curl). Echoes the epoch time.
zput() {
    local key="$1" val="$2"
    dut "exec 3<>/dev/tcp/zenoh-router/8000 || exit 2
         printf 'PUT /%s HTTP/1.1\r\nHost: zenoh-router\r\nContent-Type: text/plain\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s' \
           $(printf '%q' "$key") ${#val} $(printf '%q' "$val") >&3
         read -r -t 5 status <&3; echo \"\$EPOCHREALTIME \$status\""
}
