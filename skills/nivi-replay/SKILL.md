---
name: nivi-replay
description: Replay what NIVI Phase B (build, integration, system tests on X-Verse, H2) did for two real requests, REQ-001 (AEB) and REQ-002 (QNX/S-CORE HPC with cruise control), from the recorded evidence and measured KPIs. Use when the user asks what happens after H1, how the factory performed, for the evidence or impact, or types /nivi replay.
---
# NIVI Phase B replay (recorded evidence, no model calls needed)

Phase B needs the real X-Verse (Docker, QNX, CARLA). This replay shows what it did, from files recorded on it.
`NIVI` is the factory folder (steering file `nivi-kiro`). Read only the files named; quote numbers exactly as written.

1. Ask which request (1 REQ-002 HPC, recommended: the full Phase A record is also in `NIVI/examples/hpc/` · 2 REQ-001 AEB · 3 both).
2. For each chosen request `R` (folder `NIVI/evidence/R-*/`):
   - **Headline:** the "Headline" table of `kpi.md`: lead time, size (SYS / SWR / packages), effort (sessions, tokens,
     USD), system tests PASS, defects and where they were found, changes (fast lane vs full flow).
   - **The pipeline, step by step:** the "Phase B per step" table of `kpi.md`. Explain each step in one line:
     B2 SW architecture (one package per ECU × team, independent review) → B1 baseline build → B5 team crews (test
     writer → red check → builder, Sonnet ×3 then Opus ×3 → static analysis → independent code reviewer) → B11 ECU
     integration → B13 system tests on an isolated bench → B14 live run in CARLA → B15–B18 docs, harvest, trace audit,
     golden guard → H2.
   - **First time right:** the per-task-class table of `kpi.md` (where agents needed retries).
   - **Verification:** `system/SYS.4-SYS.5-verification/evidence-summary.md` (verdict per system test and where it was
     measured) and `trace-v2.md` (need → requirement → test → result, with its gaps).
3. Close with `python3 NIVI/scripts/nivi_demo.py --kpi` (both requests side by side) and `NIVI/evidence/IMPACT.md`.

Be factual: an escaped defect, a test not run, or a gap is part of the evidence; never round it away.
