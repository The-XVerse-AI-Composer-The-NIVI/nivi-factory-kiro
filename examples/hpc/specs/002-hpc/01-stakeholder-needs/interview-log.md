# REQ-002 interview log (A2, SYS.1)

## Round 1 (fixed questions) — answered by the PO's request text, not asked
The PO wrote "Recorded PO decisions (record them as settings, don't ask again)" and "autonomy autonomous, stopping at the gates only". Recorded with `nivi_state.py settings REQ-002 … --by "PO (request text)"`.
| Topic | Answer | Decided by |
|---|---|---|
| 0 autonomy | autonomous (gates only); studio runs: ask; budget 120 M; source vnext | PO (request text) |
| 0 flow | **company** | autonomous policy: the PO said gates only; HPC is essentially one new ECU plus the Studio changes, so company flow is already a one-ECU pilot; increments would cost ~3–5 M per increment against a 120 M budget |
| 4 ECUs | hpc new; xverse-studio modified; vcu, xcom-gateway, carla-sim, aaos-cluster existing; score-adas obsolete (catalogue only) | PO (request text) + KB (context.md) |
| 5 stack | hpc: QNX 8.0 in QEMU/KVM, QNX Hypervisor, S-CORE (mw::com/LoLa, gatewayd/someipd) in the PVM; xverse-studio: X-Verse vNext (Python provider/blueprint, XDL) | PO (request text) |

## Rounds 2–4 — autonomous policy (no questions); every answer is a UC §14 assumption `accepted (autonomous)`
| # | Topic | Answer | Source |
|---|---|---|---|
| 1 | scope | In: HPC QNX twin (runner container + QEMU/KVM, QNX Hypervisor host = PVM), S-CORE stack + CC app in the PVM, app extension point, XDL Deployment realization of `score` on `virtual-machine`, Studio provider enrolment + blueprint + new card "Autoverse with HPC", project export, setup guide, 4 Studio runtime fixes WP, harvest. Out: AEB, radar fusion (later CRs), Linux GVM workloads (the hypervisor is up, the PVM hosts the apps; a GVM is optional), Pi/board targets, publishing/pushing, changes to `autoverse-platform` | request + guide 09 §5 |
| 2 | scenarios | same as the existing Autoverse demo: driver engages CC, sets/changes target speed, CC tracks; brake/cancel disengages; HPC unavailable → no CC (VCU keeps driver control) | request ("1:1"), guide 09 §4 |
| 3 | operating conditions | CARLA 0.9.15, the town and vehicle of the existing Autoverse card, CARLA Low quality, 20-tick vehicle loop | request (runtime fixes) |
| 6 | signals | unchanged: the 8 `score` interfaces (guide 09 §4) and the Zenoh keys of `config.yaml vnext.routes`; no new signal | request ("same signals") |
| 7 | timing | no worse than score-adas on the same bench; criteria from studio_run.py (sim speed, bridge, VCU reaction, CC status, tracking) | request |
| 8 | HMI | unchanged (cluster shows CC target / status as today) | 1:1 |
| 9 | arbitration | unchanged: VCU arbitrates throttle/brake; HPC is the only CC provider in a run (score-adas container not started in the HPC card) | 1:1; one-offer rule guide 08 |
| 10 | diagnostics | none new; HPC health = QNX VM booted, PVM processes gatewayd/someipd/cruise_control_main alive, readiness probe for Studio | guide 08 §5, guide 09 §7 |
| 11 | modes | HPC on when the card's run starts it; degraded = QNX SDP/licence missing on the machine → provider refuses enrolment with a clear message (no fallback to score-adas) | open-source base decision |
| 12 | safety/security | QM; no TARA in the PoC | constitution PoC |
| 13 | verification | unit + integration in the harness; Studio run of the new card judged by studio_run.py criteria | request |
| 14 | sources | PO request; references (distil-only); S-CORE upstream; QNX SDP 8.0 docs | request |
