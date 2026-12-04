# Runbook: isolated Zenoh ⇄ SOME/IP system bench (verified)

Verified by the NIVI self-test v2 (UC-900, SYS-T-02 PASS, 2026-11-01). Start from these files; do not rediscover them.

| File | What it is | What you change |
|---|---|---|
| `compose.yaml` | `zenoh-router` (eclipse/zenoh:1.3.4, REST on :8000, internal only) + `dut` (integrated bridge image running `someip_test_service` and `gateway` on loopback, logs with epoch timestamps in `/var/log/xvt/`) | `__FEATURE__` → the feature; add a service only if the UC row needs another ECU |
| `lib/common.sh` | `log/fail/pass`, `tl` (timeline CSV), `xvt_run_lock` (refuses while the deployed stack is up), `xvt_up/xvt_down` (captures logs into `$OUT`), `dut`, `wait_for`, `zput` (Zenoh PUT via REST with bash `/dev/tcp`, the image has no curl) | nothing |
| `T-example-zenoh-to-someip.sh` | full row: readiness, stimulus, captures, byte decoding, verdict | copy to `T-<row>.sh`; change KEY, event/service IDs, values and the verdict |

**Facts (do not re-derive):**
- The orchestrator sets `OUT`, `PROJECT` and `COMPOSE` and runs every script with stdin closed; never leave a background process attached to stdout.
- Gateway log line per routed sample: `Notified event 0x<ev> (<ev>) on service 0x<svc> (<svc>) instance 0x1 (1) [<zenoh key>] string -> <type> <n>B`.
- Test-service log: `Received event 0x<ev> (<ev>) (from Zenoh: <key>) len=<n>`, then `[svc]   Data: '<raw bytes>'` (a NUL byte shows as empty Data with `len=1`).
- The test service subscribes to **all** eventgroups of the mapping; wait for `Subscribed to gateway eventgroup 0x<eg> (<eg>)` before the stimulus, then sleep 2 s.
- Non-numeric Zenoh payloads for numeric types are dropped with `Conversion error … [<key>]`.
- Existing signals and free IDs: `~/xverse-factory/scripts/signal_catalog.py show <key>` / `~/xverse-factory/scripts/signal_catalog.py free`.
