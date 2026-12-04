#!/usr/bin/env bash
# NIVI B14 attended drive of the hpc card (REQ-002 v1.1, 2026-11-15): the PO only STARTS the Studio card
# "Autoverse with HPC"; the factory drives with pygame_keys.py (same keys as the PO) and marks each scenario.
#   SYS-T-07  W ~40, C, X, Z, C, S, then the latch variant (C at 40, one X)          mark .. end right after the stop
#   SYS-T-10  W ~40, C engaged, then stop the hpc PVM (qemu-system-x86_64 in hpc-qnx-runner), watch the card react
#   SYS-T-09  card "autoverse-platform" (score-adas, the untouched baseline): the same driving as SYS-T-07
# Usage: b14_hpc_drive.sh REQ NAME [T07|T10|all|T09]. No LLM. Every step has a timeout; marks are never edited afterwards.
set -uo pipefail
REQ="$1"; NAME="$2"; WHAT="${3:-all}"
F="$(cd "$(dirname "$0")" && pwd)"
L() { echo "$(date +%T) $*"; }
wait_card() {
    L "waiting for the card window + hpc healthy"
    until python3 "$F/pygame_keys.py" check >/dev/null 2>&1 && { [ "$WHAT" = T09 ] ||
          [ "$(docker inspect --format '{{.State.Health.Status}}' hpc-qnx-runner 2>/dev/null)" = healthy ]; }; do sleep 2; done
    L "card ready"; sleep 3
}
wait_card
python3 "$F/liverun.py" arm "$REQ" --name "$NAME" >/dev/null 2>&1 || { L "arm failed"; exit 1; }
RUN="$(python3 "$F/liverun.py" status "$REQ" 2>&1 | grep -o '/[^ :]*/live/[^ :]*' | head -1)"
[ -d "$RUN" ] || { L "no armed run folder"; exit 1; }
L "armed $RUN"
if [ "$WHAT" = T09 ]; then
    python3 "$F/liverun.py" stim "$REQ" SYS-T-09 >/dev/null
    timeout 180 python3 -u "$F/pygame_keys.py" drive --speed 40 --log "$RUN/keys-sys-t09.log" || L "drive rc $?"
    python3 "$F/liverun.py" stim "$REQ" --end >/dev/null; L "SYS-T-09 marked end"
fi
if [ "$WHAT" != T10 ] && [ "$WHAT" != T09 ]; then
    python3 "$F/liverun.py" stim "$REQ" SYS-T-07 >/dev/null
    timeout 180 python3 -u "$F/pygame_keys.py" drive --speed 40 --latch --log "$RUN/keys-sys-t07.log" || L "drive rc $?"
    python3 "$F/liverun.py" stim "$REQ" --end >/dev/null; L "SYS-T-07 marked end"
    sleep 3
fi
if [ "$WHAT" != T07 ] && [ "$WHAT" != T09 ]; then
    python3 "$F/liverun.py" stim "$REQ" SYS-T-10 >/dev/null
    timeout 90 python3 -u "$F/pygame_keys.py" hold --speed 40 --log "$RUN/keys-sys-t10.log" || L "hold rc $?"
    sleep 3
    T0=$(date +%s.%N)
    docker exec hpc-qnx-runner sh -c 'kill -TERM $(pidof qemu-system-x86_64)' && L "hpc PVM stopped (SIGTERM to qemu-system-x86_64)" \
        || L "PVM stop FAILED"
    echo "{\"t\": $T0, \"event\": \"pvm-stop\"}" >> "$RUN/sys-t10-events.jsonl"
    for i in $(seq 1 60); do
        docker inspect hpc-qnx-runner >/dev/null 2>&1 || { L "hpc-qnx-runner gone after ${i}s"; break; }
        sleep 1
    done
    sleep 5
    python3 "$F/liverun.py" stim "$REQ" --end >/dev/null; L "SYS-T-10 marked end"
fi
python3 "$F/liverun.py" stop "$REQ" >/dev/null 2>&1
python3 "$F/liverun.py" report "$REQ" --run "$RUN" 2>&1 | tail -1
grep -E "^Summary|\*\*(PASS|FAIL|NO DATA)\*\*" "$RUN/report.md" | cut -c1-120
