# P-004 — Route requirement gaps away from the builder (REQ-002 PR-007, 2026-11-14)

Status: IMPLEMENTED 2026-11-14 (PO: "implement them, as fluid as possible and without errors"); tests T_RequirementGap R1–R5.

## What happened
PR-007 (hpc card bridge without a vsomeip routing host) added new behaviour (an own bridge container). The conductor
reopened XV-STUDIO with the default `--phase build`, so the tests stayed frozen and the TRS had no SWR for it.
The code review returned two majors: R1-01 no tests (target tests) and R1-02 no SWR to trace to (target code).
`major_targets` saw `code` + `tests`, so `phaseb.py` sent the package to the builder, which can fix neither: it answered
"blocked" twice ("no new input since the last attempt"). Each turn re-ran the full Studio suite (~30 min, 544 tests).
XV-HPC, with a tests-only major, went straight to the test writer (C4b) and finished in one round.

## Proposal
1. **Review target `requirement`.** The code-reviewer brief gives a missing-SWR / no-trace finding the target
   `requirement` (not `code`). `major_targets` recognises it, and `phaseb.py` raises a human node right away:
   "fast lane: TRS SWR + reopen --phase tests" (recommended) / accept / stop. No builder session.
2. **Builder blocked on an unchanged input.** When the builder answers blocked and its feedback, the tests key and the
   TRS hash are the same as on the previous blocked answer, raise the node at once (skip the harness re-run).
3. **Reopen default for new behaviour.** `nivi-*` PROBLEM flow: when the PR's "Expected" adds a component, container,
   config file or phase behaviour not in any SWR, the conductor takes the fast lane (CR + SWR + `--phase tests`)
   instead of `reopen --phase build`. Add this to the conductor brief and the PR template ("New behaviour? y/n").

## Cost seen
2 builder sessions (0.83 M ctx) and ~1.5 h wall clock with no progress.
