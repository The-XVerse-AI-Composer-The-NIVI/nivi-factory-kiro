# Measurable impact — two real requests built end to end

Every number below was measured by the factory itself (`scripts/kpi.py`, no model involved) on two real requests
built on the X-Verse simulator: REQ-001 (AEB with cluster warning, Nov 2026) and REQ-002 (a QNX 8.0 Hypervisor HPC
with Eclipse S-CORE and cruise control, Nov 2026). Sources: `evidence/<REQ>/kpi.md` and `kpi.json`. Phase B cost is
the API list price of every agent session.

## One sentence in, a verified feature out

| | REQ-001 AEB | REQ-002 HPC (QNX + S-CORE) |
|---|---|---|
| The PO's input | one sentence + interview answers | one sentence + interview answers |
| System requirements (SYS) / software requirements (SWR) | 101 / 150 | 21 / 55 |
| ECU × team packages built | 7 | 5 |
| Agent sessions (Phase B) | 169 | 219 |
| Phase B cost (USD) | 94.16 | 74.24 |
| Cost per software requirement | ≈ 0.63 USD | ≈ 1.35 USD (first QNX build and boot) |
| Lead time request → H1 (spec approved) | 24.3 h | 1.4 h |
| Lead time total (request → H2 accepted) | 234.7 h | 116.3 h |
| System tests PASS | 7 of 97 | 10 of 10 |
| Defects found (problem reports) | 7 | 20 |
| … found by the factory's own gates, before H2 | 7 (100 %) | 12 (60 %) |
| … escaped H2 (found after acceptance) | 0 | 8 |
| Changes after H1 (fast lane) | 9 (2) | 7 (6) |

## Quality before any code exists

On the bundled example (REQ-002, `python3 scripts/nivi_demo.py`): the use case passes lint, the cross-reference check
(0 errors), the block round trip (30 blocks), the acceptance-criteria lint (29 executable criteria), and the spec
simulation: **11 of 11 scenarios PASS, 99 criteria checks** on a reference model of the requirements, before any
team writes a line of code. A failing scenario is a specification defect found at the cheapest possible moment.

## The factory learns between requests

First-time-right rate per task class (share of tasks that passed on the first attempt; journal):

| Task class | REQ-001 | REQ-002 |
|---|---|---|
| Test writing | 58 % | 78 % |
| SW architecture | 33 % | 67 % |
| System architecture | 50 % | 80 % |
| Readiness review | 56 % | 68 % |
| Code review | 44 % | 47 % |
| Implementation | 100 % | 76 % (new stack: QNX + S-CORE) |

Between the two requests the factory harvested what REQ-001 proved (lessons, build facts, a team-advisor role, the
System Integration Architect) into its own knowledge. That harvest step is part of every request (`B16 harvest`).

## What these numbers do not claim

- No comparison with a human team was measured; the numbers are the factory's own cost and quality, not a saving.
- REQ-001 passed 7 of 97 system tests: 84 were not automated (runtime rows left to the PO), 4 ran only on the
  bench, 1 failed live and 1 gave no data. The PO accepted at H2 with these gaps listed. Making every system test
  carry one final verdict became a factory change before REQ-002, which passed 10 of 10.
- 8 defects of REQ-002 escaped H2; each became a problem report, a fix and a lesson (`evidence/REQ-002-hpc/kpi.md`).
