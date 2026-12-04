# A7 readiness review: REQ-002 CR-006 (delta, round 1)

UC `UC-002-hpc.md` v1.1 draft. CR `changes/CR-006.md`. A5 delta review `04-readiness/review-A5-CR006-r1.md` (GO, 3 minor). Evidence: `30-system-verification/evidence/SYS-T-02-20261115/delta.txt`, `problems/PR-012.md`. 2026-11-15.

Scripts, run by me: `uc_tools.py check`: 0 errors. `roundtrip`: PASS, 30 blocks. `budget`: OVER, size 71 KB against a 70 KB limit. The per-ECU SYS caps hold (hpc 8, xverse-studio 8). The PO decides the size at H1. CR-006 adds only about 1 to 4 lines, and the UC was already near the limit.

VERDICT: GO

Checks:
- **Verifiable.** SYS-17 (L698) keeps C-17-a (SYS-T-02) and C-17-b (SYS-T-07), and neither depends on the tag. SYS-T-07 already checks "image digest equal to the enrolled one". The refusal of a different digest is tested in SYS-T-06 under SYS-21. The delta evidence supports the claim: 10 runs against 10 baseline runs gave PASS, with 14 of 15 checks clean. PR-012 records C-17-a as passed on every run.
- **Traceable.** The Source is unchanged (STK-02, STK-04, OP-23). The history row 1.1 (L79) names CR-006. No signal, ID, route or §13 criterion changes. The tag `6000fa7` remains only as history or provenance (L20, L79, L100).
- **No package rebuild.** CR-006 changes UC text only. XV-STUDIO's SWR-45 and SWR-46 already refuse a changed digest. No other team's interface, timing or diagnostics changes. The only code-side item is the interface contract comment at line 3, which belongs to B2 (see finding 3).
- **§14.** There are no new open items. The 3 minor A5 findings are acceptable and do not block.

| # | Severity | Ref | Finding | Needed for GO |
|---|---|---|---|---|
| 1 | minor | SYS-17 L698 (A5 #1) | The tail "a different digest is refused (SYS-21)" puts xverse-studio behaviour into a gateway requirement. SYS-21 and SYS-T-06 already own it. | None. Optional: move the clause to the Rationale. |
| 2 | minor | §10.1 L682 (A5 #2) | The SIG-08 route and the absence of the AEB routes 0x0BBB / 0x0BBC on the enrolled image are not checked by any test. | None. Optional: add a read-only `mapping.json` inspection to SYS-T-02, or record the claim as a §14 assumption accepted at H1. |
| 3 | minor | Contract line 3 (A5 #3) | The contract comment still names the tag. No UC or CR record lists it as an open action for B2. | None. Record it in the CR "Affected" list and close it before the H2 sign-off of CR-006. |
| 4 | note | Size | UC 71 KB against a 70 KB limit. | The PO decides at H1. |

Counts: 0 major, 3 minor, 1 note.
