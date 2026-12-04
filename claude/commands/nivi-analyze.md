---
description: NIVI step A7 — readiness: scripted consistency checks, round-trip, independent readiness review and trace v1 before H1
argument-hint: "REQ-nnn"
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, Agent
model: opus
---
Step **A7 — readiness** of The NIVI Factory, for **$ARGUMENTS**. Spec folder = the request's `workspace`; `U` = the UC file.

1. **Scripts (they are the gate):**
   - `uc_tools.py lint $U --report 02-subsystem-requirements/lint-report.md` → 0 errors;
   - `uc_tools.py check $U --report 04-readiness/check-report.md` → 0 errors;
   - `uc_tools.py roundtrip $U` → PASS;
   - `uc_tools.py parse $U --out 90-traceability/generated/requirements.yaml`.

   - (v0.19.11) `uc_tools.py budget $U --report 04-readiness/budget-report.md` → exit 0 = within budget. Exit 1: **one
     slim round** through Agent `nivi-uc-writer`, task `slim 04-readiness/budget-report.md`: merge SYS with the same
     trigger and ECU, move internal behaviour to the team level (SWR), shorten prose and tables; **never drop a
     requirement's content** (each merge listed in §2 with the old → new IDs; constitution: no silent descoping), then
     lint + check + roundtrip again. Still over: no more rounds; it goes to the H1 pack as "OVER BUDGET" for the PO.

   - (P-006) `sia.py check REQ` → exit 0 = the SIA spike ran and no interface field is contradicted. Exit 1 with "NOT
     PROBED": run step A4i first. Exit 1 with contradicted fields: back to A4i (the UC writer fixes the SYS.3 findings).
     Pass `03-system-architecture/sia/spike-report.md` to the readiness reviewer.

   `check` includes CHK-20 (ID collisions with the X-Verse signal catalog). Fix through Agent `nivi-uc-writer` (task `fix <report>`), max 3 rounds. Anything that needs the user goes to UC §14 and is asked at H1.
2. **Independent review:** Agent `nivi-readiness-reviewer` with the UC path, the reports, `04-readiness/plan.md`, the SIA spike report and the constitution (round 2+: plus the previous review and the changed IDs only). A repo without a factory harness is not a finding: the SW architect writes it at B2. It writes `04-readiness/review-A7-r<n>.md` itself (name the path) and returns only the verdict and counts.
   - **RETURN:** fix it, go back to 1 (max 3 rounds), then ask the user.
3. **Trace v1:** write `90-traceability/trace-v1.md`, a table STK → SYS → ECU section → function → §13 test. Add coverage figures: STK covered, SYS verified, signals routed.
4. **Journal:** `journal.py add --role readiness-reviewer --task-class readiness --outcome pass|fail ...`.

Report: GO or RETURN, the script results, and the coverage figures.
