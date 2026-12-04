# REQ-002 — HPC ECU: QNX 8.0 Hypervisor twin with S-CORE and cruise control (vNext Studio)

Type: NEW · feature: hpc · 2026-11-11T18:52:21+00:00

## Original request (verbatim)

New ECU "HPC" for the new X-Verse (vNext workspace: xverse-studio 382c157, platform 12615d4, Autoverse 6000fa7).

Scope: a QNX 8.0 twin in QEMU/KVM running the QNX Hypervisor. The PVM runs the Eclipse S-CORE stack (mw::com/LoLa, gateway/someipd) and the existing cruise-control app, ported 1:1 with the same signals and behaviour. The current S-CORE ECU (score-adas) becomes obsolete, in the factory catalogue only. AEB and radar fusion come later as CHANGE requests on HPC, so build HPC to take more apps.

Do it the new X-Verse way: XDL, the Studio provider and blueprint, Studio's CLIs and API. Deliver a NEW Studio example card "Autoverse with HPC" plus a project export and the evidence. The teammate's example "autoverse-platform" stays untouched.

Recorded PO decisions (record them as settings, don't ask again):
- source vnext (base = the Studio-pinned repos; the factory brings the QNX parts)
- budget 120 M for Phase B; autonomy autonomous, stopping at the gates only; studio runs: ask
- references, read-only and distil-only, never pointed at from the factory:
  ~/autoverse/vecu/adaptive_autosar_ecus/qnx, ~/autoverse/vecu/adaptive_autosar_ecus/score
  (dev/sdv-hackathon-2026, the QNX + S-CORE + CC work that already ran there)
- the four local Studio runtime fixes go in as their own work package on the factory's xverse-studio branch:
  latest-value ingress per route, 1 MiB component pipe, CARLA Low quality, vehicle loop at 20 ticks
- QNX = personal learning dry run on an educational licence: no QNX binaries or licence files in git;
  QNX SDP and licence come only from the machine: paths (qnx_sdp, qnx_license)
- open-source community base: anyone with their own QNX SDP gets the same result, with a setup guide and a clear extension point for their own apps on the HPC PVM
- verification: unit and integration in the harness, then a Studio run of the new card (studio_run.py criteria: sim speed, bridge, VCU reaction, CC status and tracking)
- harvest: QNX + S-CORE + Studio knowledge into knowledge/platforms/qnx-score, learnt ECU entry hpc (score-adas: status obsolete, replaced_by hpc); rework platforms/score-qnx-x86_64-qemu for the vNext base
- the teammate is informed only after delivery

