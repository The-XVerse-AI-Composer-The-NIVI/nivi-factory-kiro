# Trace v1 — REQ-002 / UC-002 HPC (UC v0.10, 2026-11-11)

Generated from `90-traceability/generated/requirements.yaml` (uc_tools.py parse) and `01-stakeholder-needs/stakeholder-needs.md`.

## Coverage
- STK covered: **12/12**
- SYS verified by a §13 scenario row (SYS-T-nn): **21/21**
- Signals: **9** in §4, all existing catalog / Studio keys; routes in §10.1 (A4 check CHK-03/04/05 pass)

## STK → SYS
| STK | SYS |
|---|---|
| STK-01 | SYS-01, SYS-05 |
| STK-02 | SYS-02, SYS-03, SYS-04, SYS-10, SYS-11, SYS-21, SYS-22, SYS-19, SYS-20, SYS-17, SYS-18 |
| STK-03 | SYS-06 |
| STK-04 | SYS-02, SYS-05, SYS-10, SYS-11, SYS-21, SYS-22, SYS-17 |
| STK-05 | SYS-09 |
| STK-06 | SYS-13 |
| STK-07 | SYS-14, SYS-16 |
| STK-08 | SYS-07, SYS-12 |
| STK-09 | SYS-08, SYS-12 |
| STK-10 | SYS-04, SYS-14, SYS-19, SYS-16, SYS-20, SYS-18 |
| STK-11 | SYS-08 |
| STK-12 | SYS-08 |

## SYS → ECU section → function → test
| STK | SYS | ECU § | Function | §13 test |
|---|---|---|---|---|
| STK-01 | SYS-01 QNX 8.0 Hypervisor twin hosting S-CORE | `hpc` §6.1 | F-01 | SYS-T-01 |
| STK-02, STK-04 | SYS-02 Cruise-control interfaces unchanged | `hpc` §6.1 | F-02 | SYS-T-02, SYS-T-07 |
| STK-02 | SYS-03 Cruise-control behaviour equal to score-adas | `hpc` §6.1 | F-02 | SYS-T-02, SYS-T-07 |
| STK-02, STK-10 | SYS-04 Cruise-control output cycle and tracking | `hpc` §6.1 | F-02 | SYS-T-02, SYS-T-07 |
| STK-01, STK-04 | SYS-05 Readiness towards the Studio provider | `hpc` §6.1 | F-05 | SYS-T-01 |
| STK-03 | SYS-06 App extension point on the PVM | `hpc` §6.1 | F-01 | SYS-T-01 |
| STK-08 | SYS-07 Build inputs and licence hygiene | `hpc` §6.1 | F-01 | SYS-T-03 |
| STK-09, STK-11, STK-12 | SYS-08 Reproducible setup guide | `hpc` §6.1 | F-01 | SYS-T-04 |
| STK-05 | SYS-09 New example card "Autoverse with HPC" | `xverse-studio` §6.2 | F-03 | SYS-T-05, SYS-T-09 |
| STK-02, STK-04 | SYS-10 XDL realization of the score element on hpc | `xverse-studio` §6.2 | F-03 | SYS-T-05 |
| STK-02, STK-04 | SYS-11 Card run starts hpc as the only CC provider | `xverse-studio` §6.2 | F-05 | SYS-T-07 |
| STK-08, STK-09 | SYS-12 Refusal when QNX is missing on the machine | `xverse-studio` §6.2 | F-03 | SYS-T-06 |
| STK-06 | SYS-13 Project export with evidence | `xverse-studio` §6.2 | F-03 | SYS-T-08 |
| STK-07, STK-10 | SYS-14 X-COM data path and simulation pace (runtime fixes 1–3) | `xverse-studio` §6.2 | F-04 | SYS-T-07, SYS-T-09 |
| STK-02, STK-04 | SYS-21 Start refusal on a conflicting provider | `xverse-studio` §6.2 | F-03 | SYS-T-06 |
| STK-02, STK-04 | SYS-22 Run end on hpc readiness timeout or loss | `xverse-studio` §6.2 | F-05 | SYS-T-06, SYS-T-10 |
| STK-02, STK-10 | SYS-19 VCU boundary unchanged | `vcu` §6.3 | F-02 | SYS-T-07, SYS-T-09 |
| STK-07, STK-10 | SYS-16 Vehicle loop at 20 ticks per second (runtime fix 4) | `carla-sim` §6.5 | F-04 | SYS-T-07, SYS-T-09 |
| STK-02, STK-10 | SYS-20 Cluster boundary unchanged | `aaos-cluster` §6.6 | F-02 | SYS-T-07, SYS-T-09 |
| STK-02, STK-04 | SYS-17 `bridge-e2e` routes of the CC signals | `xcom-gateway` §10.2 | F-02 | SYS-T-02, SYS-T-07 |
| STK-02, STK-10 | SYS-18 Zenoh router routes between the X-Verse ECUs | `xcom-gateway` §10.2 | F-02 | SYS-T-07 |
