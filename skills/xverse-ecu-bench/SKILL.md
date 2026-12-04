---
name: xverse-ecu-bench
description: How to write and run ECU tests on the live X-Verse (the factory's virtual ECU bench, constitution v1.5 rule 3b). For test writers and builders of any ECU that runs in the X-Verse stack, and for the SW architect / reviewer when they write the Verification of an ECU-level SWR.
sources: REQ-001 (AEB) PR-003, 2026-11-10 — 11/12 ECU bench tests written without the real stack (log-format guesses, a probe that cannot exist, the ACK looked for on the wrong side); verified on the live stack with xvbench.py + someip_sniff.py.
---

# ECU tests on the live X-Verse (NIVI skill, v0.17)

**The rule:** never guess what the stack prints or sends. Look first, with one command, then write the test against what you saw.

## 1. Look before you write (read-only, cheap)
- `xvbench.py status` — Pi off the net? which ECU containers are up? (exit 3 = use the cached samples)
- `xvbench.py samples <ECU>` — the real evidence of your ECU in ~2.5 k tokens: start-up lines, every distinct log-line
  shape with one real example, and SOME/IP on the wire (SD offer / subscribe / ack with direction, events with rate and
  a payload example). Cached; it is also linked in your knowledge pack.
- `xvbench.py logs <service> --since 60s --grep '<regex>'` — check that your regex matches real lines **before** you commit it.
- `xvbench.py sniff <ECU> --seconds 10 --service 0x0bbb` — what is on the wire right now.
- `xvbench.py try <your test file> --clone <clone>` — run your ECU test exactly as B14 does; read the verdict.

## 2. Evidence: prefer the wire to logs
- **SOME/IP facts come from the sniffer, not from log text.** Offer, subscribe, subscribe-ack, stop-offer, every event
  with its time are in `someip_sniff.py` JSONL (fields `kind`, `entries[].type`, `service`, `method`, `src`, `dst`, `t`).
  A test that needs "offer within 5 s" or "all 5 input events arrive" reads the capture.
- **Who sends what:** the server (the ECU offering the service) sends OFFER and SUBSCRIBE_ACK; the client sends
  SUBSCRIBE. Look for an ACK in the server's traffic, never in the client's log.
- **Logs:** match case-insensitively (`grep -iE`, `re.I`); vsomeip prints ids lowercase (`[0bbb.0001.7850]`). The ECU does
  **not** log one line per sample at runtime; do not build latency checks on per-sample log lines that do not exist.
- **Inside the ECU** (mw::com / LoLa between gatewayd and the app) nothing is visible from outside: LoLa is shared memory
  in the container's own /tmp. A probe on `aeb/input`-style services must run **inside** the ECU container (your team
  delivers it, e.g. a small test binary the bench starts with `exec`); a separate probe container can never subscribe.

## 3. The contract with the bench
- `COMPOSE` is `xv-compose`: use the contract service names (`score-adas`, `bridge-e2e`, …); `logs`, `exec`, `ps`,
  `ps -q`, `cp`, `top` work; `up/down/build/rm/run` are refused. A service that is not in the stack → NOT RUN.
- Logs are read since the ECU's start; a start-up check needs a fresh start → it is a **lifecycle test**.
- **Lifecycle tests** (restart, stop, `kill -9` inside the ECU) run only with `phaseb.py ecu-bench --lifecycle`, never
  while `run_autoverse.py` supervises the stack (it stops all of X-Verse when a container is down for 5 s). Mark them
  clearly; keep the read-only checks in separate test files so they always run.
- Build checks (`make.sh`) are not bench tests: they belong in the harness.
- Every check prints exactly one line `<NAME>: PASS|FAIL (<reason>)` and exits 0/1. A FAIL reason names the evidence.

## 4. For the SW architect and the B3 reviewer (Verification of an ECU-level SWR)
Write the method against evidence that exists: the wire (sniffer), the Zenoh side (liverun recorder), or a probe/trace the
team builds **inside** the ECU. Name the side (server/client) and the place (wire / ECU log / bridge log). Reject a
Verification that needs a per-sample log line, a probe container outside the ECU, or a log line on the wrong side.
