#!/usr/bin/env bash
# SYS-T-02 — UC-900 §13 row 13.2 (SYS.4) — verifies SYS-01.
# Publish "2" on Zenoh key adas/aeb/warning_level through a Zenoh router; the
# xcom-gateway (zenoh-someip-bridge) shall emit SOME/IP event 30505 (0x7729) of
# service 4660 (0x1234) / instance 1 / eventgroup 30505 carrying uint8 0x02 to
# the SOME/IP subscriber tools/someip_test_service, on the isolated network
# of compose.yaml. Also checks the rest of the range "0","1","3" (SIG-01 range
# 0..3) and records, informatively, that a non-numeric sample is dropped.
#
# Exit 0 = pass. Captures + timeline.csv in $OUT.
# Env: OUT (capture dir), KEEP_UP=1 (leave the bench up), T_READY (s, default 45),
#      T_EVENT (s, default 5).
source "$(cd "$(dirname "$0")" && pwd)/lib/common.sh"

KEY="adas/aeb/warning_level"
EVT_HEX="0x7729"; EVT_DEC=30505; SVC_HEX="0x1234"
T_READY="${T_READY:-45}"
T_EVENT="${T_EVENT:-5}"

xvt_run_lock
trap xvt_down EXIT
log "SYS-T-02 / row 13.2 / SYS-01: bringing up $XVT_PROJECT (OUT=$OUT)"
xvt_up

# --- readiness ---------------------------------------------------------------
wait_for "$T_READY" /var/log/xvt/svc.log "Subscribed to gateway eventgroup $EVT_HEX ($EVT_DEC)" \
    || fail "someip_test_service did not subscribe eventgroup $EVT_DEC within ${T_READY}s (SOME/IP-SD/offer issue, see svc.log/gateway.log)"
tl "$(date +%s.%N)" "someip.subscribe.eg$EVT_DEC" "ack"
for ((i = 0; i < T_READY; i++)); do
    dut "exec 3<>/dev/tcp/zenoh-router/8000" 2>/dev/null && break
    sleep 1
done
((i < T_READY)) || fail "Zenoh router REST :8000 not reachable within ${T_READY}s"
sleep 2   # let the gateway's Zenoh subscriber declaration reach the router

# --- stimulus ----------------------------------------------------------------
declare -A T_PUT
for v in 0 1 2 3 x; do
    r="$(zput "$KEY" "$v")" || fail "zenoh PUT $KEY=$v failed"
    ts="${r%% *}"; st="${r#* }"
    T_PUT[$v]="$ts"
    tl "$ts" "zenoh.$KEY" "$v"
    [[ "$st" == *" 200"* || "$st" == *" 2"[0-9][0-9]* ]] || fail "REST PUT $KEY=$v returned '$st'"
    log "PUT $KEY='$v' -> ${st%$'\r'}"
    sleep 1
done
sleep "$T_EVENT"

# --- captures ----------------------------------------------------------------
"${DC[@]}" cp dut:/var/log/xvt/. "$OUT/" >>"$OUT/compose.log" 2>&1 || fail "cannot copy logs from dut"
GW="$OUT/gateway.log"; SV="$OUT/svc.log"
[[ -s "$GW" && -s "$SV" ]] || fail "empty gateway/svc logs"

# Gateway side: one notify per numeric sample, string -> uint8, 1 byte.
NOTIF="Notified event $EVT_HEX ($EVT_DEC) on service $SVC_HEX (4660) instance 0x1 (1) [$KEY] string -> uint8 1B"
grep -aF "$NOTIF" "$GW" | while read -r ts _; do tl "$ts" "gateway.notify.$EVT_DEC" "1B"; done
n_notif="$(grep -acF "$NOTIF" "$GW")"
log "gateway notifies for $KEY: $n_notif"

# Subscriber side: sequence of received payload bytes for event 0x7729.
# svc prints "... Received event 0x7729 (30505) (from Zenoh: KEY) len=N" then
# "[svc]   Data: '<raw bytes>'". Bash line capture drops NUL, so len=1 with an
# empty Data field is the byte 0x00.
: > "$OUT/received.csv"
pending=""; plen=""
while IFS= read -r line; do
    ts="${line%% *}"
    if [[ "$line" == *"Received event $EVT_HEX ($EVT_DEC) (from Zenoh: $KEY) len="* ]]; then
        pending="$ts"; plen="${line##*len=}"
    elif [[ -n "$pending" && "$line" == *"[svc]   Data: '"* ]]; then
        raw="${line#*Data: \'}"; raw="${raw%\'}"
        hex="$(printf '%s' "$raw" | od -An -tx1 | tr -d ' \n')"
        [[ "$plen" == "1" && -z "$hex" ]] && hex="00"
        echo "$pending,$plen,$hex" >> "$OUT/received.csv"
        tl "$pending" "someip.rx.$EVT_DEC" "0x$hex"
        pending=""
    fi
done < <(LC_ALL=C cat "$SV")
log "subscriber received (time,len,hex): $(tr '\n' ' ' < "$OUT/received.csv")"

# --- verdict -----------------------------------------------------------------
# Expected in order after the stimulus start: 00 01 02 03 (each len=1).
t0="${T_PUT[0]}"
seq="$(awk -F, -v t0="$t0" '$1 >= t0 && $2 == 1 {printf "%s ", $3}' "$OUT/received.csv")"
log "byte sequence since first PUT: $seq"
[[ " $seq" == *" 02 "* ]] || fail "row 13.2: no SOME/IP event $EVT_DEC with byte 0x02 received for Zenoh '2'"
want=(00 01 02 03); idx=0
for b in $seq; do [[ $idx -lt 4 && "$b" == "${want[$idx]}" ]] && idx=$((idx + 1)); done
((idx == 4)) || fail "SYS-01 range: expected subsequence 00 01 02 03, got '$seq'"
if awk -F, -v t0="$t0" '$1 >= t0 && $2 != 1 {e=1} END {exit !e}' "$OUT/received.csv"; then
    fail "event $EVT_DEC received with a length != 1 byte"
fi

# Latency of the '2' sample (informative; SYS-01 states no timing).
t_rx2="$(awk -F, -v t="${T_PUT[2]}" '$1 >= t && $3 == "02" {print $1; exit}' "$OUT/received.csv")"
[[ -n "$t_rx2" ]] && log "latency zenoh PUT '2' -> SOME/IP rx: $(awk -v a="${T_PUT[2]}" -v b="$t_rx2" 'BEGIN{printf "%.1f ms", (b-a)*1000}')"

# Informative: non-numeric 'x' should be dropped (mapping.json _note).
if grep -aq "Conversion error.*\[$KEY\]" "$GW"; then
    log "info: non-numeric sample 'x' dropped by the gateway (Conversion error logged)"
else
    log "info: no Conversion error logged for 'x' (not a SYS-01 criterion)"
fi

pass "row 13.2 / SYS-01: Zenoh '$KEY'='2' -> SOME/IP $SVC_HEX/1 event $EVT_DEC byte 0x02 (range 0..3 ok)"
