# 10 — Factory lessons: active rules only

**Lifecycle (2026-11-14, context budget):** a lesson is `active` (text the conductor follows) until it is
`enforced` by code + a regression test; then only one line stays here and the full story moves to
`knowledge/archive/` (no agent reads the archive). Every new lesson names its target: *check* (code) or *rule*
(design/plan text). `scripts/knowledge_lint.py` caps this file (≤ 25 active lines). Full history:
`knowledge/archive/lessons-full-2026-11-14.md`.

## Active (follow by hand until enforced)
| # | Rule | Target |
|---|---|---|
| L-05 | Change one test-environment variable at a time, only to a setting a trial proved; record it as a CONDUCTOR event | rule (conductor) |
| L-12 | A flaky test file needs targeted evidence: repeat the failing tests alone on the baseline, not only one full run | check (circle diagnosis) |
| L-15 | Reviewer flags runtime replacement of non-owned functions (monkey-patching another team's module) as a scope finding | rule — in `roles/code-reviewer.md` |
| L-16 | Keep an undecided crew question across a Phase B restart; park the crew on it | check (phaseb) |
| L-18 | State the full Studio-run environment (incl. the platform tree) in the validator brief; lint scripts' variables | check (B13) |
| L-20 | Circle/foreign-test questions offer "check again now, no builder session" after a conductor bench fix | check (phaseb) |
| L-21 | A team the PO stopped stays stopped across another package's reopen | check (phaseb) |
| L-23 | Builder tests of a start path use the real wiring (launcher data dir → provider → runner, real container shapes), not injected values | rule — in `roles/test-writer.md` (wiring test) |
| L-25 | When a realization REPLACES an ECU, the plan lists every role the old one played (incl. hidden host roles, e.g. the vsomeip routing host of `bridge-e2e`) and names a package for each side of every replaced link | rule — in `nivi-plan.md` |
| L-26 | An enrolment must pin a released artefact, never a path inside a factory try-out build folder (the HPC QNX image pointed at `vecu/hpc/build/qnx.ifs`, changed by every rebuild). The released artefact is the **whole folder the runner mounts** (image + disks + ssh key), not one file | rule — in `nivi-plan.md`; check `scripts/hpc_release.py` |
| L-27 | An ECU behind the bridge on its own routing host is a contract of routing host + bridge config path + SD route + major 0 + eventgroups + complete enrolment + health probe + start order: guide 12 §5 | check — `scripts/studio_preflight.py`, `scripts/someip_lint.py`, `scripts/hpc_smoke.py`, `scripts/hpc_release.py` |
| L-28 | A behaviour one team implements behind a **build option** that another team's build must set (sw-app-adas `apply_delta_once`, the SCORE-COM QNX bundle never set it, REQ-002 PR-009) is a cross-team interface: name the option in the interface contract, give the building team an SWR, and prove it on the delivered artefact. A live check must judge the requirement (each event once: `step`), not one example of it (round target values) | check — `liverun.py` `step` check; B11 `b11_qnx_image` rebuilds the consumer image from the new archive; P-006 interface spike |
| L-29 | A fact **between** two boxes (a SOME/IP major as subscribed, a routing host, an SD route, a build option another team must set, an artefact another ECU consumes) is never settled by a team guessing or mocking it: the team asks the boundary desk (`"reason": "boundary"`), the System Integration Architect answers by experiment, and the fact goes to the shared facts file; "assumed" is not "measured", and nothing measured is not a pass (REQ-002: every live-run defect sat between boxes) | check — `sia.py check` (A7 / H1 gate, refuses an unproven spike), `SIA-ACCEPT` at B14, `sia.py selftest`, desk in `Run.boundary_desk` |
| L-30 | "Same behaviour as the ECU it replaces" is judged by the **baseline-delta rule on one bench**: replay the same recorded inputs open-loop into the candidate and into the untouched installed ECU, N runs each, and call a miss a defect only when the candidate misses more than the baseline. A free-running control cycle shifts its first output after an event by up to one cycle (REQ-002: hpc AND score-adas both skip the first throttle sample when the engage lands late in the 50 ms cycle; 1 of 143 samples, 0-3 per run on both sides). An accepted deviation (OP-31) bounds the back-to-back window and gets its own check (once per event), never a looser tolerance | check — `sia.py replay` (criteria + `--b2b` / `--b2b-until` / `--step-per-event`) and `sia.py delta`; SYS-T-02 `T-13.2.sh` |
| L-31 | A package test that drives a **boundary collaborator by a fake** (an SD listener, a socket, a container runtime) or asserts a **placeholder** proves only the package's logic, never the boundary: REQ-002 PR-014 (the SD listener joined on 0.0.0.0 and never saw a foreign offer on `xverse-someip`; B11 used a fake `sd`) and PR-013 (STU-ITC-15 asserted "no run attached" for a requirement that needs the run evidence) were green through B11-B14 and fell at the first real-collaborator system run. Every faked collaborator gets one real-socket / real-runtime check on the SIA bench before H2. The fix round repeated it (PR-015, PR-013 re-test): the "real-socket" test built its packets with the parser's own wrong offsets, and the run-evidence fixture hand-wrote a file no Studio code writes. A test input must come from the other side of the boundary (golden bytes captured on the machine, a record made by the producer's own code), never from a helper that shares the code under test's assumptions | check — system rows with real collaborators (T-13.6.sh / T-13.8.sh pattern); readiness reviewer asks "which collaborator is faked in every test?" |
| L-32 | **Restarting the PO's Studio is a workspace operation, not a shell command.** REQ-002 v1.1 B14 (2026-11-15): the conductor restarted Studio with a bare `uv run xverse-studio …`; its PATH found `/snap/bin/zenohd` 1.9.0 instead of the pinned `<X-Verse ws>/.tools/zenoh-1.3.4/zenohd`, the enrolment record no longer matched (AUTOVERSE_ENROLLMENT_BINDING_CHANGED) and every card showed "unknown … unavailable provider". Also: after a Studio deploy the old runs' receipts are invalid (L-23) and must be re-retired with Studio stopped BEFORE the restart; `pgrep/kill -f` on a pattern in the conductor's own command line kills the conductor's shell (exit 144). Live-run marks: end a scenario right after its drive (a late end mark averages a rate check over idle time); a rate check on a host at load > ~20 measures the host (CARLA tick), so judge it against the baseline card under the same load | rule (conductor); check pending: rcdeploy/hpc_release do stop → retire-all → `start-studio.sh` |
| L-33 | Run **every SWE.5 ITC before H2**, even with the system level green: REQ-002's 7 never-run ITCs found a product defect (SWR-19: someipd kept offering after gatewayd ended, PR-017), a budget miss (LoLa 50 ms first send, PR-018) and bench defects. A bench test must prove its own action (the kill happened; QNX `pidin -f pan` puts the priority first → `-f an`, PR-019) | check pending: B17 gap "ITC not run" blocks H2 |
| L-34 | A reopen whose new tests can only fail on a live bench (green offline) **skips the builder**: reopen at `--phase build` with the code task, or the package is "done" without the fix (SCORE-COM, 2026-11-16) | check pending: C3 routes ECU-bench reopens to the builder |
| L-35 | A test writer may not touch BUILD files or source: a test needing a new Bazel target or code moved for testability loops 3 rounds into a question offering only "more rounds / stop". Send that part to the builder first (sw-app-adas SWR-10, SCORE-COM R1-01) | check pending: offer "builder does the non-test part" |
| L-36 | Easing a timing SWR must keep its parent budget closed: re-check the SWE.2 split (app + COM in + COM out) and re-split inside the same package (CR-007: 60 + 10 + 30 = 100 ms) | rule — fast-lane readiness review |
| L-37 | Live evidence must carry the current RC: any commit after the deploy (even a host-only test file) makes the live run stale; deploy the final RC, then drive. Every RC redeploy also needs Studio stop → retire-all → start (card blocked otherwise) | rule (conductor); guard exists (`rc_stale`) |
| L-38 | Check a failing inspection test before changing the product (SYS-T-03 flagged any `qnx*/` folder, PR-020); a narrowed pattern needs a guard so nothing real slips through. Verify patterns with `/usr/bin/grep`: the interactive `grep` may be a wrapper | rule (conductor) |

## Enforced (one line each; story in the archive)
| # | Enforced by | Test |
|---|---|---|
| L-01..L-04 | baseline delta ×3, circle detector, heavy test slot (0.23.23–0.24.1) | `T_Circles`, `T_HeavySlot` |
| L-06..L-11 | PO notes, review numbering, answers read once, RLock+watchdog, crashed-team parking, early integration (0.23.18–22) | `T_Flows21`, `T_Flows22`, `T_Robust` |
| L-13, L-14 | verdict from the first word / `VERDICT:`; path-blocked builder → owned-paths question (0.24.2) | `T_Verdict` |
| L-17 | policy never answers `B13-studio` with `studio_runs: ask` (0.24.3) | `T_StudioAsk` S1 |
| L-19 | QNX guide 11 in every QNX package's pack (0.24.5) | `T_QnxGuide` Q1 |
| L-22 | B13 marks Studio tests "not run (bench: no enrolled Autoverse installation)" and sends them to B14, no PO question (`bench_enrolled`) | `T_ContextBudget` B1 |
| L-23 (dry check), L-25 (round trip), PR-006 | `scripts/studio_preflight.py` (fence, receipts under the current binding, card checks; `--live` bridge both ways) before every attended run | `T_ContextBudget` P1 |
| L-24 | B14-health expects containers a card `replaces` STOPPED (`replaced_containers`, `liverun.py health --replaced`) | `T_ContextBudget` H1 |

## How to use
- **Conductor:** before changing a test environment or answering a stuck team: evidence first (repeat runs,
  baseline comparison, scripts, no tokens), then one change at a time (L-05).
- **Harvest (B16):** new lessons are proposed here as `active` rows with a target; turning them into code moves
  them to `Enforced`.
