# A5 review — REQ-002 CR-006 (delta, round 1)

UC: `UC-002-hpc.md` v1.1 draft · CR: `changes/CR-006.md` · Source: `problems/PR-012.md` · Reviewer: independent system-architecture reviewer (SYS.3 ↔ SYS.2) · 2026-11-15

Scope (delta only): SYS-17 last clause (L698), §2 row 1.1 (L79), §10.1 note (L682), §11.1 xcom-gateway row (L726), §11.6 ADR-06 (L811), §11.7 someip-bridge row (L817).

Scripts: `uc_tools.py lint`: no errors (the INC-06 warning on SYS-17 L686 is the same as before CR-006). `uc_tools.py check`: no findings.

Delta checks:
- **Is SYS-17 still verifiable?** Yes. C-17-a (SYS-T-02, SIG-06 rate ≥ 5, L875) and C-17-b (SYS-T-07, SIG-07, L876) did not change and do not depend on the tag. The SYS-17 Verification attribute (L694) and the SYS-T-07 criterion (L847, "bridge digest equal to the enrolled one") already check against the enrolled digest. The SYS-T-06 "bridge of another digest" case (L846) tests the refusal under SYS-21 (L540). The new clause matches it word for word ("differs from the enrolled one").
- **Is it consistent with SYS-21 / ADR-06 / §11?** Yes. ADR-06 (L811) now says "the card's bridge is the enrolled digest, not a tag". The §11.1 row (L726) and the §11.7 row (L817) say "enrolled image, pinned by digest". The §11.7 interfaces are unchanged, and only the artifact text changed. This matches the XDL `someip-bridge-binding` (target `someip-bridge-target`, artifact `autoverse-contract`), so no `new interface` is needed. §10.1 (L682) says "enrolled digest, ADR-06".
- **Does any place still present the tag as the card's image?** No. `6000fa7` remains only as history or provenance in three places: L20 (base pins), L100 (the source of the Studio ID set, which CR-006 explicitly allows), and the history row L79. The phrase "bridge tag + digest" in history row L74 is also history.

VERDICT: GO

| # | Severity | Ref | Finding | Proposed fix |
|---|---|---|---|---|
| 1 | minor | SYS-17 L698 | The new tail "a different digest is refused (SYS-21)" puts behaviour that belongs to xverse-studio inside a requirement allocated to the `xcom-gateway` ECU. It also adds one more "and/or" item to a sentence that lint already flags (INC-06, L686). SYS-21 (L540) and SYS-T-06 (L846) already own and test the refusal. | End the requirement at "…whose digest the hpc enrolment recorded (ADR-06), with the mapping of §4 (OP-20)". Move "a different digest is refused by the xverse-studio (SYS-21)" into the SYS-17 Rationale. |
| 2 | minor | SYS-17 L698 "with the mapping of §4"; §10.1 L682 | PR-012 observation 3 is still partly open. SYS-T-02 proves on the enrolled image (a8b15892) only the routes that are driven. Two statements about that image are not checked by any test: (a) the SIG-08 route 0x0BB8 / 30602 → `adas/radar_fusion/near_obstacle_level` (uint8 → string, L680), which is not offered by `hpc` and so cannot be observed; (b) the L682 claim that the AEB routes 0x0BBB / 0x0BBC "stay out of the card's `bridge-e2e` image". Since the card is now pinned to `:latest` as enrolled, which was not built from the 6000fa7 mapping, both are claims nobody has checked. | Add an inspection step to SYS-T-02 (L842): read `mapping.json` from the enrolled digest (read-only, `docker run --rm --entrypoint cat <digest> …`) and compare it with the §10.1 table, including the SIG-08 row and the absence of 0x0BBB / 0x0BBC. Otherwise, reword L682 as an assumption in §14 that must be accepted. |
| 3 | minor | CR-006 "Affected" (contract line 3, owner B2); UC §14 | The interface contract comment (line 3) still names `:studio-6000fa7`. CR-006 hands this change to B2, but neither the UC nor the CR records it as an open action. Without that record, the contract can drift from SYS-17. | Record the contract-line update as an open action for the B2 owner, with CR-006 as its source (in the CR "Affected" list or UC §14), and close it before H2 sign-off of CR-006. |

Counts: 0 major, 3 minor.
