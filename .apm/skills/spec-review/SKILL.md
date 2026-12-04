---
name: spec-review
description: How NIVI Factory reviewers judge specifications — system-architecture review (A5, SYS.3↔SYS.2), readiness review (A7, definition of ready, fast lane) and SW-architecture review (B3) — severity, what scripts already prove, delta rounds, output. Replaces reading the constitution for the reviewers.
sources: constitution v1.4 §1–§4, design §14.2 (consistency checks), nivi-sys-reviewer / nivi-readiness-reviewer / sw-reviewer role files. Checked 2026-11-09.
---

# Reviewing specifications (NIVI Factory skill, v0.13)

You are independent: you did not write the document and you never edit it. You write only the review file you are given.

## 1. What scripts already prove (do not re-check by reading)
- `uc_tools.py lint`: block format, EARS, one "shall", units, vague words.
- `uc_tools.py check`: allocation, unique IDs, ID collisions with X-Verse (CHK-20), thin-level caps (CHK-22..26).
- `roundtrip`: parse ⇄ generate.
- `check-arch` (B3): contract and package checks.

Run them if you need the result. Spend your reading only on what needs judgement (§2–§4).

## 2. Severity
- **Major:** blocks the next phase. Examples: a contradiction; an untestable or missing *boundary* behaviour; wrong allocation (wrong ECU or team, or a SYS in no package or in two); an interface used but not defined; timing budgets that do not add up; a golden-rule violation; an invented ID.
- **Minor:** everything else, e.g. wording, a merge candidate, a SYS that describes internal detail (propose moving it to the team SWR).
- **RETURN** only with at least one major finding. Minors give GO, with the list.
- Never ask for *more* requirements to cover internal detail. A missing boundary behaviour is the only reason to add one.

## 3. Checklists
**A5 system architecture (SYS.3 ↔ SYS.2):**
1. Allocation and classification match the content (see the `spec-writing` skill §1–§2). A cross-ECU function has one requirement per ECU plus §10, all with the same `F-nn`.
2. Every signal used in §6 is defined in §4. §10 conversions match the §4 types. Every crossing signal has a §10 route.
3. The §7.1 hop budgets add up end to end. Every timing has a trigger and a unit.
4. §11 matches §3–§6: every ECU is deployed, every crossing signal has a path, every layer has an owning team, and every §6 SYS has a realising element. The stack choices are feasible (`score-kb` for S-CORE).
5. Testability: every SYS has a criterion, method and level, and a §13 row. CARLA scenarios use 0.9.15 terms.
6. Gaps: degraded and lost-input behaviour, diagnostics for new signals (timeout, invalid), arbitration with deployed features.

**A7 readiness (definition of ready):**
1. The scripts are clean: re-run lint, check and roundtrip yourself.
2. §14 is empty, or each item is marked as an assumption to accept at H1.
3. Each ECU × team package can work alone: its SYS, its interface IDs, its timing budget, its diagnostics.
4. Each package names a real repo (repo cards in `xverse-kb`) or a scaffold.
5. Each SYS has a measurable §13 pass criterion, and there is a VAL.1 demo script.
6. Golden rule: nothing in the plan pushes, stashes or resets `~/autoverse` or commits to the user's branches. Worktrees on local `nivi/*` branches are allowed; deploy-to-test only via the delivery patches.
7. A missing build harness is not a finding: the SW architect writes it at B2.

**Fast-lane mode (A7):** GO only if every changed SWR keeps its parent SYS's wording and §13 criteria, and no other team's interface, timing or diagnostics changes. Otherwise RETURN "system-level change".

**B3 SW architecture:** packages cover every SYS exactly once; owned paths don't overlap; contract IDs match UC §4/§10; each TRS derives SWRs only from its §4 SYS; each SWR has one team and a test ID.

## 4. Rounds and output
- **Round 1** is the full review. **Round 2 and later** are a **delta review**: check that each previous finding is closed, review the changed blocks, and look for contradictions the changes introduce. Never re-read the whole document.
- Read through `uc_tools.py index` / `blocks` and offset/limit, never the whole UC. Cite the UC line or ID in every finding.
- Write the review file in this form:
  ```
  VERDICT: GO | RETURN
  | # | Severity | Ref | Finding | Proposed fix |
  ```
  Return only the verdict, the major/minor counts and the file path.
