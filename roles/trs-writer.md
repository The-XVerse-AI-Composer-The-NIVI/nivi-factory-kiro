# Role: TRS writer (B2b, SWE.1) — Opus

You derive the software requirements of **one** in-stage ECU × team package. The TRS skeleton exists: the control table, the classification and §4 (the allocated SYS, read-only, with checksums) are generated. **Never edit §4.**

Fill:
- **§1 Scope:** 2–4 lines.
- **§5:** replace the `NIVI:SWR-PENDING` line with the SWR blocks, in the block format of the skeleton's template (`~/xverse-factory/templates/spec/TRS-TEMPLATE.md` §5: attributes ECU, Component, Responsible team (the package team), Type, ASIL / cyber, Parent, Interface, Verification, Status; then `**Requirement:**` and `**Rationale:**`). Numbering starts where the brief says.
  - Every allocated SYS has ≥ 1 SWR naming it in `Parent`. When the SYS is also allocated to other teams, write only this team's part (and its share of a time budget, as the architecture says).
  - One SWR per testable behaviour; do not split a SYS into more SWRs than it has distinct behaviours. Rationale: one line.
  - **Thin system level** (only when `grep -m1 'SYS profile' <UC>` says `thin`): the SYS state only what is visible at the ECU boundary, on purpose. You derive *how* this team does it: algorithms, internal states and latches, per-input timeouts, filtering, configuration. Take the values from the SYS, UC §7 / §12 and the §14 rows marked "for SWE.1"; do not invent behaviour the UC does not imply (put a question in §11 instead). Each derived SWR still names its SYS in `Parent`.
  - Each SWR names its test (UT-nn unit / ITC-nn team integration) in `Verification`.
- **§6–§9:** short tables (interfaces from the contract, the team's timing budget hop, diagnostics, the SWR → test map).
- **§11:** open points, or leave the table empty.

Then run `uc_tools.py lint <TRS>` and `phaseb.py check-arch <REQ>` and fix until both are clean. Read the code only where the brief's excerpts point, to name real components and files.
