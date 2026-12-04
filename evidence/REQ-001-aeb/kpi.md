# KPIs — REQ-001 aeb (baselined)

Automatic Emergency Braking with cluster warning

## Headline
| KPI | Value |
|---|---|
| Lead time request → H1 / H1 → H2 / total | 24.3 h / 210.3 h / 234.7 h |
| Size | 101 SYS, 150 SWR, 7 ECU × team packages |
| Phase B effort | 169 sessions, 174/180 visits, 89.7 M context + 1801 k output tokens, $94.16, 6.7 LLM h |
| System tests PASS | 7 of 97 |
| Defects (problem reports) | 7: live 4, other 2, system-bench 1 |
| Escaped H2 (found after the H2 approval) | 0 |
| Changes | 9 CR (2 fast lane) |
| Team questions to the PO | 0 |

## Phase B per step
| Step | Sessions | Context M | USD | LLM h | Wall h | Found | Passed |
|---|---|---|---|---|---|---|---|
| B0-prep | 0 | 0.0 | 0 | 0.0 | 0.0 | 0 | 1 |
| B2-architecture | 24 | 28.6 | 28.25 | 1.4 | 1.6 | 7 | 17 |
| B1-baseline | 0 | 0.0 | 0 | 0.0 | 1.8 | 0 | 1 |
| B5-crews | 139 | 69.1 | 62.88 | 5.1 | 10.4 | 85 | 55 |
| B11-integration | 2 | 0.3 | 0.22 | 0.0 | 4.1 | 9 | 100 |
| B13-system | 3 | 1.7 | 0.76 | 0.1 | 0.4 | 0 | 66 |
| B14-runtime | 1 | 1.6 | 2.06 | 0.1 | 1.0 | 30 | 13 |
| B15-docs | 0 | 0.0 | 0 | 0.0 | 0.0 | 0 | 0 |
| B17-audit | 0 | 0.0 | 0 | 0.0 | 0.0 | 0 | 0 |
| B18-guard | 0 | 0.0 | 0 | 0.0 | 0.0 | 0 | 7 |
| H2 | 0 | 0.0 | 0 | 0.0 | 0.0 | 11 | 3 |

## First time right per task class (journal)
| Task class | Tasks passed | First time right | Max attempt |
|---|---|---|---|
| code-review | 16 | 44 % | 4 |
| failure-routing | 4 | 100 % | 1 |
| fast-lane | 11 | 55 % | 4 |
| feature-interaction | 2 | 100 % | 1 |
| implementation | 23 | 100 % | 3 |
| interview | 6 | 100 % | 1 |
| lint | 2 | 100 % | 1 |
| readiness | 64 | 56 % | 18 |
| sw-architecture | 12 | 33 % | 3 |
| sys-architecture | 4 | 50 % | 10 |
| tara | 1 | 100 % | 1 |
| test-writing | 48 | 58 % | 3 |
| triage | 4 | 100 % | 1 |
| uc-review | 6 | 33 % | 2 |
| uc-section | 16 | 56 % | 4 |

## System tests
| Test | Verdict | Where |
|---|---|---|
| S1-30 | BENCH | B14 live |
| S1-50 | FAIL | B14 live |
| S8a | BENCH | B14 live |
| S8b | NO DATA | B14 live |
| S8c | BENCH | B14 live |
| S8d | BENCH | B14 live |
| SYS-T-01 | PASS | B13 bench |
| SYS-T-02 | PASS | B13 bench |
| SYS-T-03 | PASS | B13 bench |
| SYS-T-04 | PASS | B13 bench |
| SYS-T-05 | PASS | B13 bench |
| SYS-T-06 | PASS | B13 bench |
| SYS-T-07 | PASS | B13 bench |
| SYS-T-08 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-09 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-10 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-11 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-12 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-13 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-14 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-15 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-16 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-17 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-18 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-19 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-20 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-21 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-22 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-23 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-24 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-25 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-26 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-27 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-28 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-29 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-30 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-31 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-32 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-33 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-34 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-35 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-36 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-37 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-38 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-39 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-40 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-41 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-42 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-43 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-44 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-45 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-46 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-47 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-48 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-49 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-50 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-51 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-52 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-53 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-54 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-55 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-56 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-57 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-58 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-59 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-60 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-61 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-62 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-63 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-64 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-65 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-66 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-67 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-68 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-69 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-70 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-71 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-72 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-73 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-74 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-75 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-76 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-77 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-78 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-79 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-80 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-81 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-82 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-83 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-84 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-85 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-86 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-87 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-88 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-89 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-90 | NOT RUN (not automated: runtime row for the PO / SIA) | - |
| SYS-T-91 | NOT RUN (not automated: runtime row for the PO / SIA) | - |

## Defects (where found)
| PR | Stage | Found | Title |
|---|---|---|---|
| PR-001 | other | - | PR-001 — AEB never leaves STANDBY with the deployed CARLA radar rate |
| PR-002 | other | - | PR-002 — AEB ignores parked cars that are part of the CARLA map (REQ-001) |
| PR-003 | system-bench | - | PR-003 — The B13 ECU bench cannot run the score-adas container tests (ITC-101b … ITC-156) (REQ-001) |
| PR-004 | live | - | PR-004 — aeb_probe does not compile (found at the B14 release-candidate deploy) (REQ-001) |
| PR-005 | live | - | PR-005 — gatewayd segfaults intermittently at start-up (REQ-001; platform defect, not a team package) |
| PR-006 | live | - | PR-006 — aeb_status is not sent cyclically on the network (only on change) (REQ-001) |
| PR-007 | live | - | PR-007 — SOME/IP subscribe-ack of AEB output 0x0BBB arrives 11 s after someipd start (limit 5 s) |

Source: `kpi.py` (no LLM) from state, step costs, journal, problem reports and system-test evidence.
