# Delivery of `aeb` (REQ-001, UC-001)

Built 2026-11-10T17:35:00+00:00 by `delivery.py` (no LLM). Release candidate approved at H2 by PO (PO17371), with the recorded gaps (30-system-verification/H2-accepted-gaps.md) (BL-RC-UC-001-v1.4).

## Start here

| ECU | Team | Status | Team card |
|---|---|---|---|
| score-adas | sw-app-adas | built and reviewed | [README](teams/score-adas/sw-app-adas/README.md) |
| score-adas | SCORE-COM | built and reviewed | [README](teams/score-adas/SCORE-COM/README.md) |
| score-adas | SCORE-LCM | built and reviewed | [README](teams/score-adas/SCORE-LCM/README.md) |
| xcom-gateway | XV-XCOM | built and reviewed | [README](teams/xcom-gateway/XV-XCOM/README.md) |
| xcom-gateway | XV-XCOM | not in this delivery | [README](teams/xcom-gateway/XV-XCOM/README.md) |
| vcu | sw-app-vehicle-motion | built and reviewed | [README](teams/vcu/sw-app-vehicle-motion/README.md) |
| carla-sim | sw-app-vehicle-motion | built and reviewed | [README](teams/carla-sim/sw-app-vehicle-motion/README.md) |
| aaos-cluster | sw-app-cluster-hmi | built and reviewed | [README](teams/aaos-cluster/sw-app-cluster-hmi/README.md) |
| aaos-cluster | XV-HPC | deferred (CR-002.md) | [README](teams/aaos-cluster/XV-HPC/README.md) |
| opensovd-gateway | SCORE-DIAG | not in this delivery | [README](teams/opensovd-gateway/SCORE-DIAG/README.md) |
| opensovd-gateway | sw-app-diagnostics | not in this delivery | [README](teams/opensovd-gateway/sw-app-diagnostics/README.md) |

**Decisions** (`decisions/`): [Approvals](decisions/approvals.md), [CR-001 — Cyclic-interval acceptance criterion tolerant of host jitter](decisions/CR-001.md), [CR-002 — Defer the aaos-cluster AEB warning (REQ-001)](decisions/CR-002.md), [CR-003 — AEB cluster warning inside the existing cluster app (REQ-001)](decisions/CR-003.md), [CR-004 fix 1 — UT-43 case (c) (REQ-001)](decisions/CR-004-fix1.md), [CR-004 fix 2 — code review finding F-01 (REQ-001)](decisions/CR-004-fix2.md), [CR-004 — Radar sample decimation (PR-001 demo-lane fix) into the sw-app-adas requirements (REQ-001)](decisions/CR-004.md), [CR-005 — AEB brakes the car (VCU package) and reacts to vehicles only (REQ-001)](decisions/CR-005.md), [CR-006 — Manual Control window shows the E key and the AEB switch state (REQ-001)](decisions/CR-006.md), [CR-007 — Map-parked vehicles count as AEB targets (REQ-001, from PR-002)](decisions/CR-007.md), [PR-001 — AEB never leaves STANDBY with the deployed CARLA radar rate](decisions/PR-001.md), [PR-002 — AEB ignores parked cars that are part of the CARLA map (REQ-001)](decisions/PR-002.md), [PR-003 — The B13 ECU bench cannot run the score-adas container tests (ITC-101b … ITC-156) (REQ-001)](decisions/PR-003.md), [PR-004 — aeb_probe does not compile (found at the B14 release-candidate deploy) (REQ-001)](decisions/PR-004.md), [PR-005 — gatewayd segfaults intermittently at start-up (REQ-001; platform defect, not a team package)](decisions/PR-005.md), [PR-006 — aeb_status is not sent cyclically on the network (only on change) (REQ-001)](decisions/PR-006.md), [PR-007 — SOME/IP subscribe-ack of AEB output 0x0BBB arrives 11 s after someipd start (limit 5 s)](decisions/PR-007.md)

**Evidence:** [system tests and evidence summary](system/SYS.4-SYS.5-verification/evidence-summary.md) · [trace](system/SYS.4-SYS.5-verification/trace-v2.md) · the UC: [UC-001](specs/SYS.2-SYS.3-system/)

## Run it (one command)

```bash
./deploy.sh apply        # applies every patch below to ~/autoverse (working tree only, no commit)
```

- `./deploy.sh check` dry run: is every target repo there, are the touched files free of your own edits, do the patches apply?
- `./deploy.sh status` applied or not, per repo.
- `./deploy.sh undo` takes everything out again (reverse order, `git apply -R`).
- `--target <dir>` deploys to another X-Verse checkout instead of `~/autoverse`.

`deploy.sh` never commits, stashes, switches branches or pushes. It stops before touching anything if one of the touched files has your own uncommitted edits. Each apply is logged in `~/xverse-factory/patches/aeb/APPLIED`, and a copy of exactly what was applied is kept there for `undo`.

After `apply`, build and start X-Verse with your usual tooling (the repo's `make.sh`, then `python3 run_autoverse.py`); `deploy.sh apply` prints the build hint of each patched repo.

## Folders

| Folder | ASPICE | Contents |
|---|---|---|
| `specs/SYS.1-stakeholder-needs/` | SYS.1 | interview log, stakeholder needs |
| `specs/SYS.2-SYS.3-system/` | SYS.2 / SYS.3 | the UC, system architecture diagrams, interface contract |
| `specs/SWE.1-software-requirements/<ecu>/<team>/` | SWE.1 | each team's TRS (software requirements) |
| `specs/SWE.2-software-design/` | SWE.2 | SW architecture, packages, `<ecu>/<team>/` designs |
| `teams/<ecu>/<team>/SWE.3-code/` | SWE.3 | the team's patches, numbered in apply order |
| `teams/<ecu>/<team>/SWE.4-unit-tests/` | SWE.4 | tests.yaml and the result per SWR |
| `teams/<ecu>/SWE.5-integration/` | SWE.5 / SWE.6 | ECU sign-off, integration fixes, integration JUnit |
| `system/SYS.4-SYS.5-verification/` | SYS.4 / SYS.5 | system tests, evidence summary, trace |

## Patches in apply order

Proven: applied in this order on the fork point, the patches rebuild the tested try-out branch exactly.

| # | Repo | Team | File | What |
|---|---|---|---|---|
| 01 | `android/digital-cluster-app` | aaos-cluster/sw-app-cluster-hmi | `teams/aaos-cluster/sw-app-cluster-hmi/SWE.3-code/01-android-digital-cluster-app.patch` | integrate aaos-cluster/sw-xverse-app/sw-app-cluster-hmi/NA [NIVI REQ-001] |
| 01 | `bridges/carla` | carla-sim/integration | `teams/carla-sim/SWE.5-integration/01-bridges-carla.patch` | fix(radar): path corridor + world-frame road height (phantom AEB braking) |
| 02 | `bridges/carla` | carla-sim/sw-app-vehicle-motion | `teams/carla-sim/sw-app-vehicle-motion/SWE.3-code/02-bridges-carla.patch` | integrate carla-sim/sw-xverse-app/sw-app-vehicle-motion/NA [NIVI REQ-001] |
| 03 | `bridges/carla` | carla-sim/sw-app-vehicle-motion | `teams/carla-sim/sw-app-vehicle-motion/SWE.3-code/03-bridges-carla.patch` | integrate carla-sim/sw-xverse-app/sw-app-vehicle-motion/NA [NIVI REQ-001] |
| 04 | `bridges/carla` | carla-sim/sw-app-vehicle-motion | `teams/carla-sim/sw-app-vehicle-motion/SWE.3-code/04-bridges-carla.patch` | integrate carla-sim/sw-xverse-app/sw-app-vehicle-motion/NA [NIVI REQ-001] |
| 01 | `bridges/someip` | xcom-gateway/XV-XCOM | `teams/xcom-gateway/XV-XCOM/SWE.3-code/01-bridges-someip.patch` | integrate xcom-gateway/sw-xverse-platform/sw-xverse-platform-communication/XV-XCOM [NIVI REQ-001] |
| 02 | `bridges/someip` | xcom-gateway/XV-XCOM | `teams/xcom-gateway/XV-XCOM/SWE.3-code/02-bridges-someip.patch` | integrate xcom-gateway/sw-xverse-platform/sw-xverse-platform-communication/XV-XCOM [NIVI REQ-001] |
| 01 | `vecu/s-core` | score-adas/sw-app-adas | `teams/score-adas/sw-app-adas/SWE.3-code/01-vecu-s-core.patch` | integrate score-adas/sw-xverse-app/sw-app-adas/NA [NIVI REQ-001] |
| 02 | `vecu/s-core` | score-adas/sw-app-adas | `teams/score-adas/sw-app-adas/SWE.3-code/02-vecu-s-core.patch` | integrate score-adas/sw-xverse-app/sw-app-adas/NA [NIVI REQ-001] |
| 03 | `vecu/s-core` | score-adas/SCORE-COM | `teams/score-adas/SCORE-COM/SWE.3-code/03-vecu-s-core.patch` | integrate score-adas/sw-xverse-platform/sw-xverse-platform-communication/SCORE-COM [NIVI REQ-001] |
| 04 | `vecu/s-core` | score-adas/SCORE-LCM | `teams/score-adas/SCORE-LCM/SWE.3-code/04-vecu-s-core.patch` | integrate score-adas/sw-xverse-platform/sw-xverse-platform-lifecycle/SCORE-LCM [NIVI REQ-001] |
| 05 | `vecu/s-core` | score-adas/sw-app-adas | `teams/score-adas/sw-app-adas/SWE.3-code/05-vecu-s-core.patch` | fix(sw-app-adas): receive handlers capture only this (move_only_function capacity 32 with libc++) [NIVI REQ-001 demo lane] |
| 06 | `vecu/s-core` | score-adas/sw-app-adas | `teams/score-adas/sw-app-adas/SWE.3-code/06-vecu-s-core.patch` | fix(sw-app-adas): decimate radar window samples to >= 40 ms (PR-001, deployed CARLA ~16 ms) [NIVI REQ-001 demo lane] |
| 07 | `vecu/s-core` | score-adas/sw-app-adas | `teams/score-adas/sw-app-adas/SWE.3-code/07-vecu-s-core.patch` | integrate score-adas/sw-xverse-app/sw-app-adas/NA [NIVI REQ-001] (conflict resolved: reviewed SWR-53 kept over PR-001 demo-lane code, PO 2026-11-09) |
| 08 | `vecu/s-core` | score-adas/SCORE-COM | `teams/score-adas/SCORE-COM/SWE.3-code/08-vecu-s-core.patch` | integrate score-adas/sw-xverse-platform/sw-xverse-platform-communication/SCORE-COM [NIVI REQ-001] |
| 09 | `vecu/s-core` | score-adas/SCORE-LCM | `teams/score-adas/SCORE-LCM/SWE.3-code/09-vecu-s-core.patch` | integrate score-adas/sw-xverse-platform/sw-xverse-platform-lifecycle/SCORE-LCM [NIVI REQ-001] |
| 10 | `vecu/s-core` | score-adas/SCORE-COM | `teams/score-adas/SCORE-COM/SWE.3-code/10-vecu-s-core.patch` | integrate score-adas/sw-xverse-platform/sw-xverse-platform-communication/SCORE-COM [NIVI REQ-001] |
| 11 | `vecu/s-core` | score-adas/SCORE-COM | `teams/score-adas/SCORE-COM/SWE.3-code/11-vecu-s-core.patch` | integrate score-adas/sw-xverse-platform/sw-xverse-platform-communication/SCORE-COM [NIVI REQ-001] |
| 12 | `vecu/s-core` | score-adas/SCORE-LCM | `teams/score-adas/SCORE-LCM/SWE.3-code/12-vecu-s-core.patch` | integrate score-adas/sw-xverse-platform/sw-xverse-platform-lifecycle/SCORE-LCM [NIVI REQ-001] |
| 13 | `vecu/s-core` | score-adas/SCORE-COM | `teams/score-adas/SCORE-COM/SWE.3-code/13-vecu-s-core.patch` | integrate score-adas/sw-xverse-platform/sw-xverse-platform-communication/SCORE-COM [NIVI REQ-001] |
| 01 | `vecu/vcu_zenoh` | vcu/sw-app-vehicle-motion | `teams/vcu/sw-app-vehicle-motion/SWE.3-code/01-vecu-vcu_zenoh.patch` | integrate vcu/sw-xverse-app/sw-app-vehicle-motion/NA [NIVI REQ-001] |

## Teams

| ECU | Team | Repo | In this delivery |
|---|---|---|---|
| score-adas | sw-app-adas | `vecu/s-core` | yes |
| score-adas | SCORE-COM | `vecu/s-core` | yes |
| score-adas | SCORE-LCM | `vecu/s-core` | yes |
| xcom-gateway | XV-XCOM | `bridges/someip` | yes |
| xcom-gateway | XV-XCOM | `autoverse-root` | deferred |
| vcu | sw-app-vehicle-motion | `vecu/vcu_zenoh` | yes |
| carla-sim | sw-app-vehicle-motion | `bridges/carla` | yes |
| aaos-cluster | sw-app-cluster-hmi | `android/digital-cluster-app` | yes |
| aaos-cluster | XV-HPC | `vecu/ota` | deferred |
| opensovd-gateway | SCORE-DIAG | `autoverse-root` | deferred |
| opensovd-gateway | sw-app-diagnostics | `autoverse-root` | deferred |
