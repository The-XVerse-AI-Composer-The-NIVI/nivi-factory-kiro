# Delivery of `hpc` (REQ-002, UC-002)

Built 2026-11-16T15:11:02+00:00 by `delivery.py` (no LLM). Release candidate approved at H2 by PO (conductor session, 2026-11-16) (BL-RC-UC-002-v1.1).

## Start here

| ECU | Team | Status | Team card |
|---|---|---|---|
| hpc | sw-app-adas | built and reviewed | [README](teams/hpc/sw-app-adas/README.md) |
| hpc | SCORE-COM | built and reviewed | [README](teams/hpc/SCORE-COM/README.md) |
| hpc | XV-HPC | built and reviewed | [README](teams/hpc/XV-HPC/README.md) |
| xverse-studio | XV-STUDIO | built and reviewed | [README](teams/xverse-studio/XV-STUDIO/README.md) |
| carla-sim | sw-app-vehicle-motion | built and reviewed | [README](teams/carla-sim/sw-app-vehicle-motion/README.md) |
| xcom-gateway | XV-XCOM | not in this delivery | [README](teams/xcom-gateway/XV-XCOM/README.md) |
| vcu | sw-app-vehicle-motion | not in this delivery | [README](teams/vcu/sw-app-vehicle-motion/README.md) |
| aaos-cluster | sw-app-cluster-hmi | not in this delivery | [README](teams/aaos-cluster/sw-app-cluster-hmi/README.md) |

**Decisions** (`decisions/`): [Approvals](decisions/approvals.md), [CR-001 — XV-STUDIO: evidence import through the security allow-list (fast lane)](decisions/CR-001.md), [CR-002 — XV-STUDIO: hpc card runs its own SOME/IP bridge as vsomeip routing host (fast lane, PR-007)](decisions/CR-002.md), [CR-003 — XV-STUDIO: hpc card enrolment completeness, bridge config path, SD route refusal (fast lane, PR-008 D1–D3)](decisions/CR-003.md), [CR-004 — SCORE-COM: 0x0BB8 offered with SOME/IP major version 0 (fast lane, PR-008 D4)](decisions/CR-004.md), [CR-005 — SCORE-COM: the hpc QNX bundle enables `apply_delta_once` (fast lane, PR-009)](decisions/CR-005.md), [CR-006 — SYS-17: the card's bridge is pinned by the enrolled image digest (ADR-06), not by the tag `:studio-6000fa7`](decisions/CR-006.md), [CR-007 — COM latency shares re-split: SWR-15 inbound 20 -> 10 ms, SWR-16 outbound 20 -> 30 ms (PR-018)](decisions/CR-007.md), [Feedback for hpc/SCORE-COM: CR-007 (SWR-15 10 ms, SWR-16 30 ms) and PR-019 (bench pidin) — tests only](decisions/CR-007-PR-019-feedback-SCORE-COM.md), [PR-001 — the HPC QNX twin does not start S-CORE (first real QNX build + boot, 2026-11-13)](decisions/PR-001.md), [PR-002 — Studio HPC card cannot start the QNX twin (contract mismatch XV-STUDIO ⇄ XV-HPC)](decisions/PR-002.md), [PR-003 — Studio rejects its own "Autoverse with HPC" card: target class virtual-machine not declared](decisions/PR-003.md), [Feedback for XV-STUDIO: PR-004 and PR-005 (B14 live run 2026-11-13, PO: Reopen XV-STUDIO)](decisions/PR-004-005-feedback.md), [PR-004 — HPC card run fails at score-start: enrolment looked up via an unset env var](decisions/PR-004.md), [PR-005 — HPC runner refuses to start: the real bridge-e2e counts as a "conflicting container"](decisions/PR-005.md), [PR-006 — Studio stays fenced forever after a run refused before its claim; receipts go stale on every deploy](decisions/PR-006.md), [PR-007 — Cruise control does not engage on the HPC card: the SOME/IP bridge has no routing host](decisions/PR-007.md), [PR-008 — HPC card live runs 2026-11-14: four real-environment defects (enrolment, bridge config, SD route, major)](decisions/PR-008.md), [PR-009 — hpc applies one speed-delta event several times (SYS-03, OP-31): bundle built without `apply_delta_once`](decisions/PR-009.md), [PR-010 — B14 said "pass" with live system rows FAILED; 4 §13 tests never judged; board showed stale states](decisions/PR-010.md), [PR-011 — SYS-08: the hpc setup guide does not take a fresh user to a passing SYS-T-01 / SYS-T-07](decisions/PR-011.md), [PR-012 — SYS-17: the hpc card runs the bridge image `:latest`, not the pinned `:studio-6000fa7`](decisions/PR-012.md), [Feedback for xverse-studio/XV-STUDIO: PR-013 and PR-014 (after H2, SIA system rows, 2026-11-15)](decisions/PR-013-014-feedback.md), [Feedback for xverse-studio/XV-STUDIO: PR-013 (again) and PR-015 (v1.1 re-test, 2026-11-15)](decisions/PR-013-015-feedback.md), [PR-013 — SYS-13 / SWR-40: the project export of the card carries "no run attached", not the SYS-T-07 evidence](decisions/PR-013.md), [PR-014 — SYS-21: the start check never sees a foreign 0x0BB8 offer (the SD listener joins the group on the wrong interface)](decisions/PR-014.md), [PR-015 — SYS-21: the SD parser reads the OfferService entries at the wrong offset (0x0BB8 offers never recognised)](decisions/PR-015.md), [Feedback for hpc/SCORE-COM: PR-017, PR-018 and the PVM bench (SWE.5 ITCs run before H2 v1.1, 2026-11-15)](decisions/PR-016-018-feedback-SCORE-COM.md), [Feedback for hpc/XV-HPC: PR-016 (test race in HPC-ITC-01)](decisions/PR-016-feedback-XV-HPC.md), [PR-016 — HPC-ITC-01 (SWR-21) checks the PVM processes before the runner is healthy (test race, XV-HPC)](decisions/PR-016.md), [Builder task for hpc/SCORE-COM: PR-017 and PR-018 (the bench tests are done, commit 6fc549fa)](decisions/PR-017-018-build-SCORE-COM.md), [PR-017 — SWR-19: when gatewayd terminates, someipd keeps offering 0x0BB8 (the SD offer is not withdrawn)](decisions/PR-017.md), [Builder task for hpc/SCORE-COM: review finding R1-01 (PO decision 2026-11-16: "Builder moves it, then test")](decisions/PR-018-R1-01-build-SCORE-COM.md), [PR-018 — SWR-15 / SWR-16: SOME/IP <-> cc/input / cc/output latency ~51-57 ms, limit 20 ms (and COM bench defects)](decisions/PR-018.md), [PR-019 — COM PVM bench reads `pidin -f pan`: the first field is the priority, so no PID is ever found](decisions/PR-019.md), [PR-020 — SYS-T-03 (T-13.3.sh) flags any folder named qnx*/ as a QNX artifact (false positive)](decisions/PR-020.md), [Feedback for hpc/sw-app-adas: SWR-10 has no test (trace-v2, H2 v1.1)](decisions/SWR-10-feedback-sw-app-adas.md)

**Evidence:** [system tests and evidence summary](system/SYS.4-SYS.5-verification/evidence-summary.md) · [trace](system/SYS.4-SYS.5-verification/trace-v2.md) · the UC: [UC-002](specs/SYS.2-SYS.3-system/)

## Run it (one command)

```bash
./deploy.sh apply        # applies every patch below to the X-Verse workspace (working tree only, no commit)
```

- `./deploy.sh check` dry run: is every target repo there, are the touched files free of your own edits, do the patches apply?
- `./deploy.sh status` applied or not, per repo.
- `./deploy.sh undo` takes everything out again (reverse order, `git apply -R`).
- `--target <dir>` deploys to another X-Verse workspace instead of the manifest's `deploy_root`.

`deploy.sh` never commits, stashes, switches branches or pushes. It stops before touching anything if one of the touched files has your own uncommitted edits. Each apply is logged in `~/xverse-factory/patches/hpc/APPLIED`, and a copy of exactly what was applied is kept there for `undo`.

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
| 01 | `bridges/carla` | carla-sim/sw-app-vehicle-motion | `teams/carla-sim/sw-app-vehicle-motion/SWE.3-code/01-bridges-carla.patch` | integrate carla-sim/sw-app-vehicle-motion [NIVI REQ-002] |
| 01 | `vecu/hpc` | hpc/XV-HPC | `teams/hpc/XV-HPC/SWE.3-code/01-vecu-hpc.patch` | integrate hpc/XV-HPC [NIVI REQ-002] |
| 02 | `vecu/hpc` | hpc/XV-HPC | `teams/hpc/XV-HPC/SWE.3-code/02-vecu-hpc.patch` | integrate hpc/XV-HPC [NIVI REQ-002] |
| 03 | `vecu/hpc` | hpc/XV-HPC | `teams/hpc/XV-HPC/SWE.3-code/03-vecu-hpc.patch` | integrate hpc/XV-HPC [NIVI REQ-002] |
| 04 | `vecu/hpc` | hpc/XV-HPC | `teams/hpc/XV-HPC/SWE.3-code/04-vecu-hpc.patch` | integrate hpc/XV-HPC [NIVI REQ-002] |
| 05 | `vecu/hpc` | hpc/XV-HPC | `teams/hpc/XV-HPC/SWE.3-code/05-vecu-hpc.patch` | integrate hpc/XV-HPC [NIVI REQ-002] |
| 01 | `vecu/s-core` | hpc/sw-app-adas | `teams/hpc/sw-app-adas/SWE.3-code/01-vecu-s-core.patch` | integrate hpc/sw-app-adas [NIVI REQ-002] |
| 02 | `vecu/s-core` | hpc/SCORE-COM | `teams/hpc/SCORE-COM/SWE.3-code/02-vecu-s-core.patch` | integrate hpc/SCORE-COM [NIVI REQ-002] |
| 03 | `vecu/s-core` | hpc/SCORE-COM | `teams/hpc/SCORE-COM/SWE.3-code/03-vecu-s-core.patch` | integrate hpc/SCORE-COM [NIVI REQ-002] |
| 04 | `vecu/s-core` | hpc/SCORE-COM | `teams/hpc/SCORE-COM/SWE.3-code/04-vecu-s-core.patch` | integrate hpc/SCORE-COM [NIVI REQ-002] |
| 05 | `vecu/s-core` | hpc/SCORE-COM | `teams/hpc/SCORE-COM/SWE.3-code/05-vecu-s-core.patch` | integrate hpc/SCORE-COM [NIVI REQ-002] |
| 06 | `vecu/s-core` | hpc/SCORE-COM | `teams/hpc/SCORE-COM/SWE.3-code/06-vecu-s-core.patch` | integrate hpc/SCORE-COM [NIVI REQ-002] |
| 07 | `vecu/s-core` | hpc/sw-app-adas | `teams/hpc/sw-app-adas/SWE.3-code/07-vecu-s-core.patch` | integrate hpc/sw-app-adas [NIVI REQ-002] |
| 08 | `vecu/s-core` | hpc/SCORE-COM | `teams/hpc/SCORE-COM/SWE.3-code/08-vecu-s-core.patch` | integrate hpc/SCORE-COM [NIVI REQ-002] |
| 09 | `vecu/s-core` | hpc/SCORE-COM | `teams/hpc/SCORE-COM/SWE.3-code/09-vecu-s-core.patch` | integrate hpc/SCORE-COM [NIVI REQ-002] |
| 01 | `xverse-studio` | xverse-studio/XV-STUDIO | `teams/xverse-studio/XV-STUDIO/SWE.3-code/01-xverse-studio.patch` | integrate xverse-studio/XV-STUDIO [NIVI REQ-002] |
| 02 | `xverse-studio` | xverse-studio/XV-STUDIO | `teams/xverse-studio/XV-STUDIO/SWE.3-code/02-xverse-studio.patch` | integrate xverse-studio/XV-STUDIO [NIVI REQ-002] |
| 03 | `xverse-studio` | xverse-studio/XV-STUDIO | `teams/xverse-studio/XV-STUDIO/SWE.3-code/03-xverse-studio.patch` | integrate xverse-studio/XV-STUDIO [NIVI REQ-002] |
| 04 | `xverse-studio` | xverse-studio/XV-STUDIO | `teams/xverse-studio/XV-STUDIO/SWE.3-code/04-xverse-studio.patch` | integrate xverse-studio/XV-STUDIO [NIVI REQ-002] |
| 05 | `xverse-studio` | xverse-studio/XV-STUDIO | `teams/xverse-studio/XV-STUDIO/SWE.3-code/05-xverse-studio.patch` | integrate xverse-studio/XV-STUDIO [NIVI REQ-002] |
| 06 | `xverse-studio` | xverse-studio/XV-STUDIO | `teams/xverse-studio/XV-STUDIO/SWE.3-code/06-xverse-studio.patch` | integrate xverse-studio/XV-STUDIO [NIVI REQ-002] |
| 07 | `xverse-studio` | xverse-studio/XV-STUDIO | `teams/xverse-studio/XV-STUDIO/SWE.3-code/07-xverse-studio.patch` | integrate xverse-studio/XV-STUDIO [NIVI REQ-002] |
| 08 | `xverse-studio` | xverse-studio/XV-STUDIO | `teams/xverse-studio/XV-STUDIO/SWE.3-code/08-xverse-studio.patch` | integrate xverse-studio/XV-STUDIO [NIVI REQ-002] |
| 09 | `xverse-studio` | xverse-studio/XV-STUDIO | `teams/xverse-studio/XV-STUDIO/SWE.3-code/09-xverse-studio.patch` | integrate xverse-studio/XV-STUDIO [NIVI REQ-002] |

## Teams

| ECU | Team | Repo | In this delivery |
|---|---|---|---|
| hpc | sw-app-adas | `vecu/s-core` | yes |
| hpc | SCORE-COM | `vecu/s-core` | yes |
| hpc | XV-HPC | `vecu/hpc` | yes |
| xverse-studio | XV-STUDIO | `xverse-studio` | yes |
| carla-sim | sw-app-vehicle-motion | `bridges/carla` | yes |
| xcom-gateway | XV-XCOM | `bridges/someip` | deferred |
| vcu | sw-app-vehicle-motion | `vecu/vcu_zenoh` | deferred |
| aaos-cluster | sw-app-cluster-hmi | `android/digital-cluster-app` | deferred |
