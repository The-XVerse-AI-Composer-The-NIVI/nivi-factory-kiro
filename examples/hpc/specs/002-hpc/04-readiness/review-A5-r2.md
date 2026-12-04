# A5 review, round 2 (delta): UC-002-hpc.md v0.5 (SYS.3 against SYS.2)

Reviewer: independent system-architecture reviewer. Scripts: `uc_tools.py lint` PASS (0 errors; INC-06 warnings only); `uc_tools.py check` PASS (0 findings). Read: the changed blocks of `A5-r1-changed-ids.md` (SIG-03/06/07, SYS-04/05/08/11/14/16/17/18/19/21/22), §1.2, §2, §4 intro, §5.2, §7, §8, §10.1, §11, §12, §13, §14. The §11.7 IDs were checked against `~/xverse-factory/cache/vnext/reference-xdl/system.xdl.yaml` and match (including the bridge in → out pairs and the driver inputs).

## Closure of the r1 findings

| r1 # | Status | Evidence |
|---|---|---|
| 1 | closed | SIG-06 timeout, §1.2, §7.2, §8, §11.5 step 6, §12 `unavailable`, SYS-19 rationale state that the VCU holds the last value; option (b) chosen: SYS-22 + SYS-T-10 + C-22-a; OP-29 open for the PO at H1 |
| 2 | closed | SYS-04 restated to the 50 ms wall-clock cycle; §7.1 `hpc` hop 100 ms worst case, total 60 + 100 + 60 + 100 = 320 ms adds up; C-04-c/d rate rows in SYS-T-02 |
| 3 | closed | §7.5 defines the readiness interface (docker HEALTHCHECK, probe content, 2 s / 2 s / 2 retries / 120 s start period); SYS-05 and SYS-11 name it; §11.4 readiness row no longer cites SIG-06 |
| 4 | closed | SYS-22 (120 s timeout → run failed, processes and runner stopped); §12 `starting` → `failed`; SYS-T-06 "CC app removed" case |
| 5 | closed | `zenoh-someip-bridge:studio-6000fa7` + enrolled digest in SYS-17, SYS-21, §10.1, §11.1, §11.7, ADR-06; digest check in SYS-T-06 and SYS-T-07 |
| 6 | closed | SIG-03 range −20 … 20 km/h, OP-28 records the catalog deviation |
| 7 | closed | Document control 0.5, §2 row 0.5 |
| 8 | closed | Driver inputs in the §4 intro, §10.1 row, SYS-18, SYS-19, §11.7 `driver` |
| 9 | closed | §11.7 `someip-bridge` lists all 8 SIG with in → out XDL IDs |
| 10 | closed | §11.5 step 1, §12 `refused`, SYS-T-06 responder on .22 and wrong-digest cases |
| 11 | closed | §1.2, SYS-11, §11.5 step 0: enrolment is one-time |
| 12 | closed (see minor #4) | SYS-08 keeps the setup guide; catalogue and harvest moved to OP-19 |
| 13 | closed | SIG-03 out of the §11.4 vehicle-loop row; SYS-16 condition "run started by the Studio provider" |
| 14 | closed | `hpc` at 172.31.42.20 (ADR-04, §11.1, §11.2) |
| 15 | closed | SYS-05, SYS-11, SYS-22 all F-05 |

## New findings

VERDICT: RETURN

| # | Severity | Ref | Finding | Proposed fix |
|---|---|---|---|---|
| 1 | major | SYS-05 ("unhealthy within 8 s after one of these ends"), §7.5, §7.2 ("within 13 s"), §11.5 step 6 and §12 `unavailable` ("offer lost → unhealthy within 8 s"), SYS-T-10 (13 s) | The 8 s bound does not follow from the §7.5 parameters for the offer condition. The probe only fails once no 0x0BB8 SD offer has been seen for 5 s; after that it needs 2 failed probes at an interval of 2 s with a timeout of 2 s (docker counts the interval from the end of the previous probe), which adds about 4–8 s. If the offer stops while the PVM processes still run, the status turns unhealthy only after about 9–13 s, and the run ends after up to about 18 s, not 13 s. With probes that run close to their 2 s timeout, even the process-death case can reach about 10 s. SYS-05 therefore cannot be met as written, and the 13 s chain in §7.2 and SYS-T-10 does not add up for every SYS-05 condition. | Make the bound derivable from §7.5. Either (a) split SYS-05: "unhealthy within 8 s after a PVM process ends, and within 13 s after the last 0x0BB8 offer" and propagate it (§7.2 / §11.5 step 6 / §12: run end ≤ 18 s on offer loss), or (b) tighten §7.5 (for example offer window 3 s, interval 1 s, timeout 1 s → ≤ 3 + 2 × 2 = 7 s for every condition) and keep 8 s / 13 s. Record the chosen values in OP-29. |
| 2 | minor | SYS-22 verification ("· T · SYS.5"), SYS-T-06 (SYS.4, D) | SYS-22 is verified by SYS-T-06 (SYS.4, method D) and SYS-T-10 (SYS.5, method T), but its block states only T · SYS.5. | State "D · SYS.4 (SYS-T-06); T · SYS.5 (SYS-T-10)", or move the 120 s case into a SYS.5 test. |
| 3 | minor | §12 row `standby` (exit only "`vcu_cc_engage_sts` true"), row `unavailable` (entry) | Unhealthy can also occur while CC is disengaged, but `standby` has no exit to `unavailable`. Only `active` lists "or unhealthy". | Add "or unhealthy → unavailable" to the `standby` exit, and state in the `unavailable` entry that it is entered from `standby` or `active`. |
| 4 | minor | SYS-08 Source "(STK-11, STK-12: delivery items, OP-19)", SYS-T-04 pass criteria (OP-19 items), OP-19 | Writer caveat: STK-11 and STK-12 now reach a SYS only through an OP. SYS-T-04 checks the catalogue entry, the score-adas obsolescence and the harvest, but SYS-08 does not require them, so the test checks more than its requirement. This is acceptable for factory deliverables, but the §15 auditor may report STK-11 and STK-12 as not covered. | Keep the trace as it is, and mark the OP-19 checks in SYS-T-04 as "delivery check (OP-19), not a SYS-08 criterion". The H1 traceability can then accept STK-11 and STK-12 as covered by delivery items. |
| 5 | minor | SYS-T-01 pass criterion ("not ready after someipd stops") | The bench test of SYS-05 has no time bound, although SYS-05 and its verification state "unhealthy within 8 s". | Use "unhealthy within 8 s after someipd stops" (or the bound chosen in #1). |

Counts: 1 major, 4 minor.
