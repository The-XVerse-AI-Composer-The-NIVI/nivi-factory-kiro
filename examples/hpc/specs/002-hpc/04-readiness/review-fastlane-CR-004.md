# Fast-lane review CR-004 (PR-008 D4)

VERDICT: GO

Checks:
- Parent SYS-02 unchanged: it fixes SOME/IP IDs 0x0BB8/30601, units, ranges, wire types. The major version is a service attribute, not an ID, unit, range or type, so the SYS-02 text and its criteria (SYS-T-02, SYS-T-07, XDL list identical, no SIG-08) stay true. The change is inside SYS-02.
- Scope: only SWR-12 changed (TRS-hpc-SCORE-COM v0.2: requirement, verification, new COM-UT-05, history row). Same fix as s-core 93f8ea1 for 0x1234. The LoLa `version.major: 1` is untouched.
- Other teams: the contract has no stated major for 0x0BB8 (no "major" key), so there is no conflict. No other team's interface obligation changes. The bridge (XV-XCOM) already subscribes with major 0. XV-HPC only needs a rebuilt data disk (build step, no obligation change).

| # | Severity | Item | Finding | Needed for GO |
|---|---|---|---|---|
| 1 | minor | interface-contract.yaml | PR-008 "Expected" D4 says the major is stated in SWR-12 AND the interface contract. The contract does not state it (someip entries have service/instance/eventgroup/event only). This is a gap, not a conflict. | None. Add `major: 0` to the 0x0BB8 and 0x1234 someip entries at the next contract edit (proposal P-005). |
| 2 | minor | TRS SWR-12 Status | Status is "in review" and the verification now has two tests (COM-UT-02, COM-UT-05) in one cell. Both are traced in the table. | None. |

Count: 0 major, 2 minor.
