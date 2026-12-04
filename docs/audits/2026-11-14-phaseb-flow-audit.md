# Phase B flow audit — loops, dead ends, stale state (2026-11-14, after REQ-002 PR-007)

Method: (1) real run history REQ-001 + REQ-002 events.log, (2) code audit of `crew()`, (3) code audit of the rest of
phaseb.py, fastlane.py, liverun.py, factory_release.py. Read-only. Lines = phaseb.py at commit 6508c97.
Conductor-verified (V) items were re-checked in the code; the others are grounded by the auditors with file:line.

## A. History: waste by class (16 cases)
| Class | Cases | Waste |
|---|---|---|
| Dead/hung session, nobody alerted | REQ-001 B2 s051 | ~45 h idle |
| Expensive step inside a time-capped session (45 min cap < 54 min Studio suite) | XV-STUDIO 11-12 | ~10 h, 2.9 M |
| Environment / factory fault treated as a code failure → builder attempts | REQ-001 adas, SCORE-COM PR-001, XV-HPC chmod | ~14 M, ~7 h + 16.5 h parked |
| Restart redoes done work (B1 all repos) | REQ-002 B1 | ~4 h |
| Unchanged-input reruns (retry, review, check) | REQ-001 freeze gate, B2 retry, PR-007 | ~5 M |
| Finding routed to a role that cannot fix it | REQ-001 SCORE-COM, PR-007 | ~5 M, ~4 h |
| PO answer only expressible as "Give the builder" (short pass) | XV-HPC F-Q7 | 0.8 M, 1.5 h |

## B. Open defects (ranked)
### Loop / wrong verdict
1. (V) B11 reuses an early integration FAIL forever on Retry (3201-3206): reuse only PASS, or drop on Retry.
2. Builder "done" with no change after a REJECT: verdict stands, attempt reset → builder + harness forever (2124-2133, 2268-2275, 2328).
3. (V) P-004 regex false positives (my bug): "no requirement violation…" → requirement; "no new SWR needed" → gap; builder gap ignores the waiver.
4. CR re-entry: NET_FAIL matches test names/timeouts ("Timeout", "Connection refused") → "Retry the red check" forever (1937).
5. Widen re-baselines on the feature's own code (1656, 5006): stage-1 breakage excused as baseline red.
6. ecu-bench-red / B14-live answers lost on restart (4049, 4398-4410, 3963): re-asked, live verdicts can be overwritten.
7. Old live run stamped with the current RC; MERGE_FROM never cleared (4165, 4003): autonomous H2 on stale evidence.
8. B13 reuses verdicts from older integrations of other commits (3632).
9. Builder can write harness.yaml (known_red), TRS, tests.yaml (writes=[c, tdir], 2094): can excuse its own red test.
10. Integration cause `test` never goes to a test writer (3349-3357): PO Retry on unchanged input.

### Data loss / crash / hang
11. (V) Shared worktree per repo: a crew stopping at a human node leaves uncommitted work that the next team of the same repo inherits (1803-1812).
12. (V) `sh()` never catches TimeoutExpired: drive (30 min), rcdeploy, ecu_health_gate crash Phase B; liverun leaves CURRENT armed.
13. A crash loses the decision just consumed (4860): re-asked after a half-done step (e.g. deploy).
14. Fast-lane failure leaves the partial SWRs + CR file → retries add nothing (2490-2494); req_gap popped before the session (pause loses it).
15. wip_restore deletes the ref even when apply fails (2599); reset --hard HEAD~1 drops the test commit (1967).

### Stale state / locks / pins
16. (V) start pins only on the first start (4945); status/start use exists() not lock_alive (4894, 4945); decide/widen don't check the lock.
17. Widen keeps system_ready, disk_released, loop counters; reopen keeps review_bonus, builder_wip, needs_paths, fail_*.
18. No [phase-b-state] commit on ERROR or H2 (fastlane base).
19. `answer` while stopped is dropped; restart drops undecided team questions and re-runs the expensive steps before asking again.

### Environment misclassified / waste
20. Build-phase network failures go to the builder (no NET_FAIL check, 2123-2130); no-junit failures skip foreign_triage and circle_check.
21. The full check runs before routing a blocked builder that changed something; mixed tests+code majors still go to the builder.
22. B3 reviewer session error becomes architect rework (1606); Studio env failures become FAIL not not_run (3462).
23. 45-min session cap still counts as an attempt (336, 384); no check that the harness level fits.
24. Watchdog sees only a held lock; a dead/hung session or process is not detected (71-101).
25. Base mismatches: static analysis/quality/freeze_gate/own_test_files/return_to_tests use the baseline, not the package's own base.

## C. Proposed generic guards (beyond point fixes)
- Progress fingerprint per loop turn (code tree hash, tests key, TRS hash, feedback, verdict): same twice → node with diagnosis, no rerun.
- Capability matrix: route a finding only to a role whose writes cover the fix; else node at once.
- Environment classifier before any routing: no junit / fetch / docker / disk / timeout → env node (Retry), never a team attempt.
- External watchdog (separate process): no event for N min, dead pid with lock, repeated summaries, repeated full checks without a commit → board banner + desktop notification.
- Blocked reasons as an enum in NIVI-RESULT; decisions popped only after the step succeeds; one worktree (or parked WIP) per package.
- Real events.log fixtures as regression tests for each class.

## Status
IMPLEMENTED in 0.27.1 (2026-11-14, PO: "All 25 + guards"): branches A (crew), B (flow), C (guards), wiring, independent review (7 findings fixed, T_AuditReview). Suite 213 passed.
