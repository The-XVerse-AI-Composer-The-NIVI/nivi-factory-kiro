# REQ-002 stakeholder needs (SYS.1)
| ID | Need | Source |
|---|---|---|
| STK-01 | X-Verse shall have a new ECU "HPC": a QNX 8.0 twin in QEMU/KVM running the QNX Hypervisor, whose PVM hosts the Eclipse S-CORE stack (mw::com/LoLa, gatewayd, someipd). | request |
| STK-02 | The existing S-CORE cruise-control app shall run on HPC ported 1:1: same signals, interfaces, units and behaviour as on score-adas. | request |
| STK-03 | HPC shall be built to take more apps later (AEB, radar fusion as CHANGE requests) through a documented app extension point on the PVM. | request |
| STK-04 | HPC shall be described and run the new X-Verse way: XDL (same `score` System element, new realization), the Studio provider and blueprint, Studio CLIs and API. | request |
| STK-05 | Studio shall offer a new example card "Autoverse with HPC"; the example "autoverse-platform" stays unchanged. | request |
| STK-06 | The delivery shall include a project export of the new card and the verification evidence. | request |
| STK-07 | The four local Studio runtime fixes (latest-value ingress per route, 1 MiB component pipe, CARLA Low quality, vehicle loop at 20 ticks) shall be delivered as their own work package on the factory's xverse-studio branch. | request |
| STK-08 | No QNX binaries, images or licence files shall enter git; the QNX SDP and licence come only from machine paths (`qnx_sdp`, `qnx_license`). | request (educational licence) |
| STK-09 | Anyone with their own QNX SDP shall get the same result by following a setup guide. | request (open source) |
| STK-10 | Verification: unit and integration tests in the harness, then a Studio run of the new card meeting the studio_run.py criteria (sim speed, bridge, VCU reaction, CC status and tracking). | request |
| STK-11 | score-adas shall become obsolete in the factory catalogue only (replaced_by hpc); the user's X-Verse stack is not changed. | request |
| STK-12 | The factory shall harvest the QNX + S-CORE + Studio knowledge (knowledge/platforms/qnx-score, ECU entry hpc, rework of platforms/score-qnx-x86_64-qemu for the vNext base). | request |
