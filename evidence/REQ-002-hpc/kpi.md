# KPIs — REQ-002 hpc (baselined)

HPC ECU: QNX 8.0 Hypervisor twin with S-CORE and cruise control (vNext Studio)

## Headline
| KPI | Value |
|---|---|
| Lead time request → H1 / H1 → H2 / total | 1.4 h / 114.9 h / 116.3 h |
| Size | 21 SYS, 55 SWR, 5 ECU × team packages |
| Phase B effort | 219 sessions, 224/240 visits, 83.4 M context + 1448 k output tokens, $74.24, 14.0 LLM h |
| System tests PASS | 10 of 10 |
| Defects (problem reports) | 20: integration 1, live 9, ops 1, post-H2 8, system-bench 1 |
| Escaped H2 (found after the H2 approval) | 8 |
| Changes | 7 CR (6 fast lane) |
| Team questions to the PO | 4 |

## Phase B per step
| Step | Sessions | Context M | USD | LLM h | Wall h | Found | Passed |
|---|---|---|---|---|---|---|---|
| B0-prep | 0 | 0.0 | 0 | 0.0 | 0.0 | 0 | 1 |
| B2-architecture | 12 | 9.7 | 10.72 | 0.5 | 0.5 | 1 | 6 |
| B1-baseline | 0 | 0.0 | 0 | 0.0 | 3.7 | 0 | 0 |
| B5-crews | 192 | 70.8 | 61.28 | 13.4 | 33.8 | 88 | 181 |
| B11-integration | 1 | 0.2 | 0.01 | 0.0 | 1.0 | 4 | 126 |
| B13-system | 8 | 1.4 | 1.04 | 0.1 | 0.3 | 11 | 12 |
| B14-runtime | 2 | 0.7 | 0.39 | 0.0 | 0.2 | 24 | 37 |
| B15-docs | 0 | 0.0 | 0 | 0.0 | 0.0 | 0 | 0 |
| B16-harvest | 4 | 0.9 | 0.8 | 0.0 | 0.1 | 0 | 0 |
| B17-audit | 0 | 0.0 | 0 | 0.0 | 0.0 | 0 | 0 |
| B18-guard | 0 | 0.0 | 0 | 0.0 | 0.4 | 4 | 4 |
| H2 | 0 | 0.0 | 0 | 0.0 | 0.0 | 3 | 3 |

## First time right per task class (journal)
| Task class | Tasks passed | First time right | Max attempt |
|---|---|---|---|
| code-review | 30 | 47 % | 6 |
| failure-routing | 7 | 100 % | 1 |
| fast-lane | 2 | 100 % | 1 |
| feature-interaction | 1 | 100 % | 1 |
| implementation | 46 | 76 % | 4 |
| interview | 1 | 100 % | 1 |
| lint | 1 | 100 % | 1 |
| readiness | 19 | 68 % | 6 |
| sw-architecture | 9 | 67 % | 3 |
| sys-architecture | 5 | 80 % | 2 |
| team-advice | 18 | 100 % | 1 |
| test-writing | 46 | 78 % | 3 |
| triage | 1 | 100 % | 1 |
| uc-review | 7 | 29 % | 5 |
| uc-section | 6 | 100 % | 1 |

## System tests
| Test | Verdict | Where |
|---|---|---|
| SYS-T-01 | PASS | B14 system row |
| SYS-T-02 | PASS | script T-13.2.sh (sia) |
| SYS-T-03 | PASS | B14 system row |
| SYS-T-04 | PASS | script T-13.4.sh (twin) |
| SYS-T-05 | PASS | B13 bench |
| SYS-T-06 | PASS | script T-13.6.sh (card-env) |
| SYS-T-07 | PASS | B14 live |
| SYS-T-08 | PASS | script T-13.8.sh (studio-copy) |
| SYS-T-09 | PASS | B14 live |
| SYS-T-10 | PASS | B14 live |

## Defects (where found)
| PR | Stage | Found | Title |
|---|---|---|---|
| PR-001 | integration | - | PR-001 — the HPC QNX twin does not start S-CORE (first real QNX build + boot, 2026-11-13) |
| PR-002 | live | - | PR-002 — Studio HPC card cannot start the QNX twin (contract mismatch XV-STUDIO ⇄ XV-HPC) |
| PR-003 | live | - | PR-003 — Studio rejects its own "Autoverse with HPC" card: target class virtual-machine not declared |
| PR-004 | live | - | PR-004 — HPC card run fails at score-start: enrolment looked up via an unset env var |
| PR-005 | live | - | PR-005 — HPC runner refuses to start: the real bridge-e2e counts as a "conflicting container" |
| PR-006 | live | - | PR-006 — Studio stays fenced forever after a run refused before its claim; receipts go stale on every deploy |
| PR-007 | live | - | PR-007 — Cruise control does not engage on the HPC card: the SOME/IP bridge has no routing host |
| PR-008 | live | - | PR-008 — HPC card live runs 2026-11-14: four real-environment defects (enrolment, bridge config, SD route, major) |
| PR-009 | live | 2026-11-14T23:40 | PR-009 — hpc applies one speed-delta event several times (SYS-03, OP-31): bundle built without `apply_delta_once` |
| PR-010 | ops | 2026-11-15T02:10 | PR-010 — B14 said "pass" with live system rows FAILED; 4 §13 tests never judged; board showed stale states |
| PR-011 | post-H2 | 2026-11-15T00:00 | PR-011 — SYS-08: the hpc setup guide does not take a fresh user to a passing SYS-T-01 / SYS-T-07 |
| PR-012 | post-H2 | 2026-11-15T00:00 | PR-012 — SYS-17: the hpc card runs the bridge image `:latest`, not the pinned `:studio-6000fa7` |
| PR-013 | post-H2 | 2026-11-15T00:00 | PR-013 — SYS-13 / SWR-40: the project export of the card carries "no run attached", not the SYS-T-07 evidence |
| PR-014 | post-H2 | 2026-11-15T00:00 | PR-014 — SYS-21: the start check never sees a foreign 0x0BB8 offer (the SD listener joins the group on the wrong interface) |
| PR-015 | post-H2 | 2026-11-15T00:00 | PR-015 — SYS-21: the SD parser reads the OfferService entries at the wrong offset (0x0BB8 offers never recognised) |
| PR-016 | post-H2 | 2026-11-15T00:00 | PR-016 — HPC-ITC-01 (SWR-21) checks the PVM processes before the runner is healthy (test race, XV-HPC) |
| PR-017 | post-H2 | 2026-11-15T00:00 | PR-017 — SWR-19: when gatewayd terminates, someipd keeps offering 0x0BB8 (the SD offer is not withdrawn) |
| PR-018 | post-H2 | - | PR-018 — SWR-15 / SWR-16: SOME/IP <-> cc/input / cc/output latency ~51-57 ms, limit 20 ms (and COM bench defects) |
| PR-019 | system-bench | - | PR-019 — COM PVM bench reads `pidin -f pan`: the first field is the priority, so no PID is ever found |
| PR-020 | live | - | PR-020 — SYS-T-03 (T-13.3.sh) flags any folder named qnx*/ as a QNX artifact (false positive) |

Source: `kpi.py` (no LLM) from state, step costs, journal, problem reports and system-test evidence.
