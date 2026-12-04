# A5 review, round 3 (delta): UC-002-hpc.md v0.6 (SYS.3 against SYS.2)

Reviewer: independent system-architecture reviewer. Scripts: `uc_tools.py lint` PASS (0 errors; INC-06 warnings only); `uc_tools.py check` PASS (no findings). Read: SYS-05, SYS-08, SYS-22 blocks; §1 (L17–64), §2, §3, §4 intro (L94–96), §7 (L613–637), §8, §11.5, §12, §13, §14. Spot-check of the wording-only changes: no v0.5 copy was available, so the items were compared with a v0.2 snapshot (scratchpad `UC-002-hpc.before.md`) and with the r2 closure evidence. All differences found are either r1/r2 fixes already recorded in §2 or loss-free shortening, except minor #3 below.

## Closure of the r2 findings

| r2 # | Status | Evidence |
|---|---|---|
| 1 | closed | §7.5 L635 now uses offer window 3 s, interval 1 s, timeout 1 s, 2 retries (OP-30). The worst case is 3 s + 1 s (the last passing probe can take up to its timeout) + 2 × (1 s interval + 1 s timeout) = 8 s for the offer condition, and about 5 s for a process end. The SYS-05 bound of 8 s holds (without margin, see minor #1). §7.2 13 s, §11.5 step 6, §12 `unavailable` and SYS-T-10 (8 + 5 = 13 s) are consistent. |
| 2 | closed | SYS-22 Verification: "D · SYS.4 (SYS-T-06); T · SYS.5 (SYS-T-10)" |
| 3 | closed | §12 `standby` exit "or unhealthy → unavailable"; `unavailable` entry "from standby or active" |
| 4 | closed | SYS-T-04 pass criterion: "delivery check (OP-19), not a SYS-08 criterion"; OP-19 and SYS-08 Source are consistent |
| 5 | closed | SYS-T-01: "unhealthy within 8 s after someipd stops" |

OP-29 is now accepted (autonomous): run end by Studio, VCU unchanged. This is consistent with SYS-19, SYS-22, §1.2 exception flow, §7.2, §8, §11.5 step 6 and §12. No contradiction was introduced.

## New findings

VERDICT: GO

| # | Severity | Ref | Finding | Proposed fix |
|---|---|---|---|---|
| 1 | minor | §7.5 L635 ("unhealthy ≤ 3 + 2 × (1 + 1) = 7 s"), OP-30 ("≤ 7 s … 8 s / 13 s hold") | The formula leaves out the duration of the last passing probe. Docker counts the interval from the end of a probe, and a passing probe that starts just before the 3 s window closes can take up to the 1 s timeout. The true worst case is 3 + 1 + 2 × 2 = 8 s. SYS-05 (8 s) still holds, but with no margin, and the stated 7 s is not the worst case. | Write "≤ 3 + 1 + 2 × (1 + 1) = 8 s" in §7.5 and OP-30, or shorten the offer window to 2.5 s if margin is wanted. |
| 2 | minor | §7.5 L635 (offer "seen in the last 3 s"), SYS-05 | The 3 s window depends on the SOME/IP SD cyclic offer period of someipd, which the UC does not state. The cc_s-core vsomeip configs in the KB use `cyclic_offer_delay` 2000 ms (`vecu/s-core/cc_s-core/tests/integration/vsomeip.json`). With a 2 s cycle, one lost offer is tolerated only by the retry count. A cycle of 3 s or more would give false unhealthy results and end healthy runs (SYS-22). The 1 s probe timeout for a `pidin` query into the QNX VM is also unproven. | In §7.5, add the constraint "someipd SD cyclic offer delay ≤ 2 s". Have SYS-T-01 also check "no unhealthy transition in 10 min of healthy operation" so that the 1 s timeout and the 3 s window are shown to be feasible on the bench. |
| 3 | minor | OP-21 (L~909) | When the text was shortened, the catalogue-entry content changed: the earlier entry carried `role: "HPC: S-CORE ADAS apps on the QNX Hypervisor PVM"`, and the current OP-21 lists containers, stack, status and teams but no role. If `liverun.ecu_runtime` entries need `role`, the conductor's entry is now under-specified. This is not a pure wording change. | Restore the role in OP-21 (for example "role: HPC: S-CORE ADAS apps on the QNX Hypervisor PVM"), or state that the role comes from the §3 `hpc` row. |
| 4 | minor | OP-29 row (Owner "UC author", Due "conductor 2026-11-11") | The decision maker is in the Due column, and the Owner (UC author) does not match who accepted the item (conductor). | Owner "conductor", Due "2026-11-11". |

Counts: 0 major, 4 minor.
