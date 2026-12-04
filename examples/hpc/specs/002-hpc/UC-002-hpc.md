# UC-002 — HPC ECU: QNX 8.0 Hypervisor twin with S-CORE and cruise control (vNext Studio)

| Document control | |
|---|---|
| UC ID | UC-002 |
| Title | HPC ECU: QNX 8.0 Hypervisor twin with S-CORE and cruise control (vNext Studio) |
| Version | 1.1 |
| Status | approved |
| SYS profile | thin |
| Owner | PO |
| Approvers | PO, system architect (A4) |
| Baseline | — |
| Constitution | `.specify/memory/constitution.md` v1.10 |

---

## 1. Introduction

### 1.1 Purpose and scope
A new ECU `hpc` joins X-Verse vNext: a QNX Neutrino 8.0 twin in QEMU/KVM, booted as QNX Hypervisor host (PVM) running the Eclipse S-CORE stack (mw::com/LoLa, gatewayd, someipd) and the existing S-CORE cruise-control (CC) app ported 1:1 (same 8 XDL `score` interfaces, signals, units and behaviour; deviation: SYS-03). Built the vNext way (XDL, Studio provider, blueprint, CLI/API), shown as Studio card "Autoverse with HPC". `hpc` hosts later ADAS apps (AEB, radar fusion as change requests). Base: Studio-pinned repos (xverse-studio 382c157, platform 12615d4, autoverse 6000fa7); the factory adds the QNX parts.

| In scope | Out of scope |
|---|---|
| `hpc` runner container + QEMU/KVM QNX 8.0 VM, QNX Hypervisor host (PVM) with S-CORE + CC app | AEB and radar fusion on `hpc` (later CRs) |
| App extension point on the PVM for further apps | Linux GVM workloads (hypervisor up; GVM optional) |
| XDL realization of `score` on a `virtual-machine` target; provider enrolment; blueprint; new card "Autoverse with HPC"; project export; evidence | Raspberry Pi or other board targets |
| Work package: the four Studio runtime fixes on the factory's xverse-studio branch | Any change to the card "autoverse-platform" or the user's X-Verse stack |
| Setup guide for anyone with an own QNX SDP 8.0 | QNX binaries, images or licence files in git |
| Factory catalogue: `hpc` learnt ECU entry; score-adas obsolete (replaced_by hpc); knowledge harvest | Publishing or pushing; informing the teammate before delivery |

### 1.2 Use-case description
- **Actors:** driver (native "Vehicle Manual Control" window: W throttle, S brake, C cruise, Z/X target −/+5 km/h), PO (Studio UI/API), `hpc`, `xverse-studio`, `vcu`, `xcom-gateway` (bridge-e2e), `carla-sim`, `aaos-cluster`.
- **Preconditions:** QNX SDP 8.0 and licence at `qnx_sdp`, `qnx_license`; `/dev/kvm` with nested virtualisation; Studio installed, `hpc` runner enrolled (once, SYS-12).
- **Main flow:**
  1. The PO starts a run of the card "Autoverse with HPC"; Studio starts router, CARLA, VCU, bridge-e2e, the `hpc` runner, then waits for `hpc` ready.
  2. The driver accelerates and presses C: the VCU engages CC; `hpc` sets the target speed and requests throttle.
  3. The driver presses X / Z: `hpc` raises / lowers the target by 5 km/h; the vehicle tracks it.
  4. The driver presses C again or brakes: the VCU disengages CC; manual driving.
- **Alternative flows:** the PO exports the project of the card; the PO runs the unchanged card "autoverse-platform" (score-adas) with runtime fixes.
- **Exception flows:** QNX SDP or licence missing → Studio refuses the `hpc` enrolment and names the path; `hpc` not ready within 120 s or lost in a run → Studio ends the run (SYS-22); until then the VCU holds the last `thruttle_req` (SIG-06).

### 1.3 Operating conditions
CARLA 0.9.15; town, vehicle and scenario of the existing Autoverse card (studio_run default), Low quality, vehicle loop at 20 ticks per second (0.05 s per tick, synchronous). Ego speed 0 … 130 km/h; CC set range as in score-adas.

### 1.4 Stakeholders

| Stakeholder | Interest |
|---|---|
| PO | A QNX + S-CORE HPC in vNext that takes more ADAS apps; demo card and evidence |
| Open-source community | Same result with an own QNX SDP, a setup guide and an app extension point |
| X-Verse vNext maintainer (teammate) | "autoverse-platform" untouched; informed after delivery |
| Factory | Reusable QNX + S-CORE + Studio knowledge and the `hpc` catalogue entry |

### 1.5 Abbreviations

| Term | Meaning |
|---|---|
| PVM / GVM | QNX Hypervisor host (privileged VM) / guest VM |
| SDP | QNX Software Development Platform |
| XDL | X-Verse Description Language (`xverse.io/xdl/v1alpha1`) |
| CC | Cruise control |
| Card | Studio example (blueprint + contract) |

---

## 2. Revision notes

| Version | Date | Author | Change summary | CR ID | Affected requirements |
|---|---|---|---|---|---|
| 0.1 | 2026-11-11 | UC author (A3, SYS.2) | Initial draft | — | SYS-01 … SYS-15 |
| 0.2 | 2026-11-11 | System architect (A4, SYS.3) | §3 final, §4 sources, Studio bridge IDs, §5, §10, §11; SYS-15 split → SYS-16 (`carla-sim`); gateway SYS-17, SYS-18 | — | SYS-15 … SYS-18 |
| 0.3 | 2026-11-11 | System architect (A4, SYS.3) | A4 decisions: boundary SYS-19 (`vcu`), SYS-20 (`aaos-cluster`); SIG-08 not driven by `hpc` (SIG-05, SIG-08, §5, §11, §13); OP-20, OP-21, OP-23, OP-24 | — | SYS-02, SYS-03, SYS-17 … SYS-20 |
| 0.4 | 2026-11-11 | UC author (A4f apply) | A4f #1–#10: SYS-21 start refusal; listed SYS updated; §10.1 note; SYS-T-05/06; OP-25 … OP-27; Appendix C | — | SYS-02, SYS-09, SYS-11, SYS-16, SYS-17, SYS-21 |
| 0.5 | 2026-11-11 | UC author (A5 r1 fix) | A5 r1: SIG-03, SIG-06, SIG-07; §7.5 readiness, F-05; new SYS-22; merge SYS-15 → SYS-14; bridge tag + digest; driver inputs; `hpc` .20; §7, §11, §12, SYS-T-10; OP-19, OP-28, OP-29 | — | SYS-04, SYS-05, SYS-08, SYS-11, SYS-14, SYS-16 … SYS-19, SYS-21, SYS-22 |
| 0.6–0.8 | 2026-11-11 | UC author (A5 r2, r3, OP-30) | A5 r2, r3: §7.5 probes, SD cycle ≤ 1000 ms (OP-30); SYS-22 verification; §12 states; SYS-T-01, SYS-T-04; OP-21, OP-29 | — | SYS-05, SYS-22 |
| 0.9 | 2026-11-11 | UC author (A6s fix) | A6s #1 (PO): delta once per event; #3, #4: SIG-06, SIG-09; §1.1, SIG-03, §10.1, C-03-e/f, OP-31 (bridge 0 reset), OP-32 | — | SYS-03 |
| 0.10 | 2026-11-11 | UC author (fact fix) | OP-28 = SIG-03 (no source 0); SYS-T-02, SYS-T-07 | — | — |
| 1.0 | 2026-11-11 | PO | approved at H1 by the PO (baseline BL-REQ-UC-002-v1.0) | — | — |
| 1.1 | 2026-11-15 | UC author (CR-006) | SYS-17: card bridge pinned by the enrolled `bridge-e2e` image digest (ADR-06), not by tag `:studio-6000fa7`; other digest refused (SYS-21); §10.1 note, §11.1, ADR-06 and §11.7 rows aligned | CR-006 | SYS-17 |

---

## 3. ECUs involved

Final (SYS.3); classification from the PO's settings, teams from `config.yaml liverun.ecu_runtime` (`hpc`: OP-21). score-adas is not in this System: obsolete in the factory catalogue only; its container stays in the user's stack.

| ECU | Role in this UC | New / modified / existing | Stack | HW / vECU / VM | Teams on this ECU (app and platform) |
|---|---|---|---|---|---|
| `hpc` | Runs the S-CORE CC app (1:1 port of score-adas) in the QNX Hypervisor PVM; host for later ADAS apps | new | QNX 8.0 + QNX Hypervisor · S-CORE (mw::com/LoLa, gatewayd, someipd) | runner container + QEMU/KVM x86_64 VM on `xverse-someip` | sw-app-adas, SCORE-COM, XV-HPC |
| `xverse-studio` | New card, XDL realization, provider enrolment and start of `hpc`, project export, runtime fixes 1–3 | modified | X-Verse vNext (Studio API, Python provider/blueprint, XDL) | host process | XV-STUDIO |
| `vcu` | Arbitrates throttle/brake, CC engage status | existing | Zenoh-native Python | host process | none: verification only (SYS-19, OP-24) |
| `xcom-gateway` | `bridge-e2e` Zenoh⇄SOME/IP for the CC signals; Zenoh router | existing | Zenoh + bridges (C++17) | container `bridge-e2e` + router process | XV-XCOM (gateway SYS, verification only) |
| `carla-sim` | CARLA 0.9.15, virtual vehicle, manual control window; runtime fix 4 (20-tick loop) on Studio-pinned copy | existing | CARLA 0.9.15 + Python client | host processes | sw-app-vehicle-motion |
| `aaos-cluster` | Shows CC target and status | existing | Android AAOS | container `cuttlefish-orchestration-cont` | none: verification only (SYS-20, OP-24) |

---

## 4. Signals involved

All signals exist (catalog, `config.yaml vnext.routes` keys); no new signal or ID: the 8 interfaces of the XDL `score` element plus `vcu_throttle_cmd` for the run criteria. SOME/IP IDs = the `bridge-e2e` image Studio starts (checked 2026-11-11); SIG-05, SIG-08 differ from the catalog (OP-20). Consumers follow the XDL System flows. Sources: Studio-pinned autoverse 6000fa7, `bridges/someip/zenoh-someip-bridge/config/mapping.json`, `bridges/carla/examples/signals_config.json`. Driver inputs `ego_cc_engage_req` (`vehicle/control/cc_engage_req`, CAN 0x1F0, XDL `driver-cruise`), `ego_acc_pedal_sts` (`vehicle/command/acc_pedal_sts`, `driver-throttle`) and `ego_brake_pedal_sts` (`vehicle/command/brake_pedal_sts`, `driver-brake`) (manual window → `vcu`, router only) exist unchanged (SYS-18, SYS-19): no SIG block.

#### SIG-01 — `sim_clock_sts`
| Attribute | Value |
|---|---|
| Producer | `carla-sim` |
| Consumers | `hpc` |
| Type / unit | Zenoh string in s (XDL `vehicle-clock-seconds`) → SOME/IP float32 in ms (XDL `controller-clock-milliseconds`) |
| Range / resolution | absolute simulation time, monotonic from 0 / 0.001 s |
| Cycle / event | cyclic, every simulation tick (50 ms) |
| Default / invalid | 0 / as score-adas |
| Timeout behaviour | unchanged from score-adas |
| ASIL / cyber | QM / – |
| Zenoh key | `vehicle/status/clock_status` |
| SOME/IP | service 0x1234, instance 1, eventgroup 30500, event 30500 |
| CAN | — |
| Source | `mapping.json` zenoh_to_someip[0] (scale 1000, s → ms); `signals_config.json` `sim_clock_sts`; `virtual_vehicle.py` StatusPublisher |

#### SIG-02 — `ego_velocity_sts`
| Attribute | Value |
|---|---|
| Producer | `carla-sim` |
| Consumers | `hpc`, `vcu`, `aaos-cluster` |
| Type / unit | float32 / km/h (XDL `cruise-input`) |
| Range / resolution | 0 … 260 / 0.01 |
| Cycle / event | cyclic, every simulation tick (50 ms) |
| Default / invalid | 0 / as score-adas |
| Timeout behaviour | unchanged from score-adas |
| ASIL / cyber | QM / – |
| Zenoh key | `vehicle/status/velocity_status` |
| SOME/IP | service 0x1234, instance 1, eventgroup 30501, event 30501 |
| CAN | 0x1F3 |
| Source | `mapping.json` zenoh_to_someip[1]; `signals_config.json` `ego_velocity_sts` |

#### SIG-03 — `ego_delta_speed_sts`
| Attribute | Value |
|---|---|
| Producer | `carla-sim` |
| Consumers | `hpc` |
| Type / unit | float32 / km/h (XDL `controller-speed-increment`) |
| Range / resolution | -20 … 20 / 0.1 (OP-28) |
| Cycle / event | source: one value per Z / X press, never 0; the bridge sends the delta, then its own 0 after 100 ms (`someip_bridge.cpp:301-345`, `.hpp:60`); applied once (SYS-03) |
| Default / invalid | 0 / as score-adas |
| Timeout behaviour | event signal: none |
| ASIL / cyber | QM / – |
| Zenoh key | `vehicle/control/delta_speed` |
| SOME/IP | service 0x1234, instance 1, eventgroup 30502, event 30502 |
| CAN | — |
| Source | `mapping.json` zenoh_to_someip[2]; manual control window Z / X |

#### SIG-04 — `vcu_cc_engage_sts`
| Attribute | Value |
|---|---|
| Producer | `vcu` |
| Consumers | `hpc`, `aaos-cluster`, `carla-sim` |
| Type / unit | boolean (Zenoh string "true"/"false") / N/A (XDL `controller-cruise-engagement`) |
| Range / resolution | 0 … 1 / 1 |
| Cycle / event | on change and cyclic as today |
| Default / invalid | false / as score-adas |
| Timeout behaviour | unchanged from score-adas |
| ASIL / cyber | QM / – |
| Zenoh key | `vcu/control/cc_engage_sts` |
| SOME/IP | service 0x1234, instance 1, eventgroup 30503, event 30503 |
| CAN | 0x1F1 |
| Source | `mapping.json` zenoh_to_someip[3]; `signals_config.json` `vcu_cc_engage_sts` |

#### SIG-05 — `adas_near_obstacle_distance`
| Attribute | Value |
|---|---|
| Producer | `carla-sim` |
| Consumers | `hpc` |
| Type / unit | float32 / m (XDL `controller-radar-distance`; routed to `hpc`, not used by its CC app, OP-20) |
| Range / resolution | 0 … 50 / 0.01 |
| Cycle / event | cyclic, every simulation tick (50 ms) |
| Default / invalid | 50 / as score-adas |
| Timeout behaviour | unchanged from score-adas |
| ASIL / cyber | QM / – |
| Zenoh key | `adas/radar_sensor/near_obstacle_distance` |
| SOME/IP | service 0x1234, instance 1, eventgroup 30504, event 30504 |
| CAN | — |
| Source | `mapping.json` zenoh_to_someip[4]; `signals_config.json` `adas_near_obstacle_distance` |

#### SIG-06 — `thruttle_req`
| Attribute | Value |
|---|---|
| Producer | `hpc` |
| Consumers | `vcu` |
| Type / unit | float32 (Zenoh string) / scalar = PID output in m/s2 as score-adas (XDL `cruise-output`, route `cruise-throttle`) |
| Range / resolution | -3 … 2 / 0.001 |
| Cycle / event | every CC cycle of 50 ms while CC is engaged; none while disengaged |
| Default / invalid | 0 / as score-adas |
| Timeout behaviour | none in the VCU: the last value is held while engaged, until C or brake; loss of `hpc` ends the run (SYS-22) |
| ASIL / cyber | QM / – |
| Zenoh key | `adas/cruise_control/thruttle_req` |
| SOME/IP | unchanged: service 0x0BB8, instance 1, eventgroup 1, event 30601 |
| CAN | — |
| Source | `mapping.json` someip_to_zenoh[1]; `cc_s-core/tests/integration/gateway_mw_someip_config.json` `adas_throttle_req` |

#### SIG-07 — `adas_cc_target_speed_sts`
| Attribute | Value |
|---|---|
| Producer | `hpc` |
| Consumers | `aaos-cluster`, `carla-sim` |
| Type / unit | float32 / km/h (XDL `controller-target-output`, route `cruise-target`) |
| Range / resolution | 0 … 1000 / 0.1 |
| Cycle / event | every CC cycle of 50 ms while CC is engaged |
| Default / invalid | unchanged from score-adas |
| Timeout behaviour | unchanged in the consumers |
| ASIL / cyber | QM / – |
| Zenoh key | `adas/cruise_control/target_speed` |
| SOME/IP | service 0x0BB8, instance 1, eventgroup 1, event 30600 |
| CAN | — |
| Source | `mapping.json` someip_to_zenoh[0]; `cc_s-core/tests/integration/gateway_mw_someip_config.json` `adas_cc_target_speed_sts` |

#### SIG-08 — `adas_near_obstacle_level`
| Attribute | Value |
|---|---|
| Producer | `hpc` |
| Consumers | `aaos-cluster`, `carla-sim` |
| Type / unit | SOME/IP uint8 → Zenoh string "0"…"3" / scalar (XDL `controller-obstacle-level`, route `obstacle-level`) |
| Range / resolution | 0 … 3 / 1 (levels defined by the radar-fusion CR) |
| Cycle / event | not driven in this UC: declared in XDL `score`, not offered by `hpc`, as on score-adas (OP-20) |
| Default / invalid | 0 / as score-adas |
| Timeout behaviour | unchanged in the consumers (they keep the default 0) |
| ASIL / cyber | QM / – |
| Zenoh key | `adas/radar_fusion/near_obstacle_level` |
| SOME/IP | service 0x0BB8, instance 1, eventgroup 1, event 30602 |
| CAN | — |
| Source | `mapping.json` someip_to_zenoh[2] (uint8 → string); `signals_config.json` `adas_near_obstacle_level` |

#### SIG-09 — `vcu_throttle_cmd`
| Attribute | Value |
|---|---|
| Producer | `vcu` |
| Consumers | `carla-sim` |
| Type / unit | float32 / scalar |
| Range / resolution | 0 … 1 / 1.526e-05 |
| Cycle / event | cyclic with the VCU loop |
| Default / invalid | 0 / unchanged |
| Timeout behaviour | unchanged |
| ASIL / cyber | QM / – |
| Zenoh key | `vcu/control/throttle_cmd` |
| SOME/IP | — |
| CAN | 0x1F2 |
| Source | `signals_config.json` `vcu_throttle_cmd`; `config.yaml vnext.routes` `vcu-throttle`; from `thruttle_req` by the existing VCU mapping |

---

## 5. Functional diagram

### 5.1 Block diagram
```mermaid
flowchart LR
  CS["carla-sim<br/>CARLA 0.9.15, virtual vehicle,<br/>manual control window"]
  V["vcu"]
  CL["aaos-cluster"]
  ST["xverse-studio<br/>card, provider, XDL"]
  subgraph XC["xcom-gateway"]
    ZR(("Zenoh router"))
    B["bridge-e2e<br/>Zenoh ⇄ SOME/IP"]
  end
  H["hpc<br/>QNX 8.0 PVM: S-CORE + CC app"]
  CS -- "SIG-01, SIG-02, SIG-03, SIG-05" --> ZR
  V -- "SIG-04, SIG-09" --> ZR
  ZR -- "SIG-01 … SIG-05" --> B
  B -- "SOME/IP 0x1234: SIG-01 … SIG-05" --> H
  H -- "SOME/IP 0x0BB8: SIG-06, SIG-07 (SIG-08 not driven)" --> B
  B -- "SIG-06, SIG-07" --> ZR
  ZR -- "SIG-02, SIG-06" --> V
  ZR -- "SIG-04, SIG-07, SIG-09" --> CS
  ZR -- "SIG-02, SIG-04, SIG-07" --> CL
  ST -. "enrol, start, readiness" .-> H
```

Source: `03-system-architecture/diagrams/block.mmd`.

### 5.2 Sequence per scenario
Main flow (engage, change target, track, disengage); start-up and faults in §11.5.

```mermaid
sequenceDiagram
  participant CS as carla-sim (+ driver window)
  participant V as vcu
  participant X as xcom-gateway
  participant H as hpc
  participant CL as aaos-cluster
  loop every tick (50 ms)
    CS->>X: SIG-01, SIG-02, SIG-05 (SIG-05 not used by hpc)
    X->>H: SOME/IP 0x1234 (≤ 60 ms p95)
  end
  CS->>V: C key (driver-cruise)
  V->>X: SIG-04 vcu_cc_engage_sts = true (≤ 300 ms)
  X->>H: SIG-04
  X->>CL: SIG-04
  H->>X: SIG-06, SIG-07 every 50 ms CC cycle (≤ 100 ms)
  X->>V: SIG-06 thruttle_req (≤ 60 ms p95)
  X->>CL: SIG-07
  V->>CS: SIG-09 vcu_throttle_cmd (≤ 100 ms p95)
  CS->>X: SIG-03 on X / Z (± 5 km/h)
  X->>H: SIG-03
  H->>X: SIG-07 new target
  CS->>V: C key or brake
  V->>X: SIG-04 = false
  Note over H,V: no CC throttle, the VCU gives control to the driver
```

Source: `03-system-architecture/diagrams/seq-cc.mmd`.

---

## 6. Functional requirements

Functions: F-01 HPC platform · F-02 cruise control on `hpc` · F-03 Studio card and realization · F-04 Studio runtime fixes · F-05 `hpc` readiness handshake.

### 6.1 `hpc`

#### SYS-01 — QNX 8.0 Hypervisor twin hosting S-CORE
| Attribute | Value |
|---|---|
| ECU | `hpc` |
| Function | F-01 |
| Type | constraint |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-01 · guide 08 §2, §5 |
| Verification | boot log shows the QNX Hypervisor host; the PVM process list shows gatewayd, someipd and the CC app · D · SYS.4 |
| Release | PoC |
| Status | draft |

**Requirement:** The hpc shall run as one QNX Neutrino 8.0 x86_64 virtual machine in QEMU/KVM inside one runner container on the X-Verse network, booted as QNX Hypervisor host (PVM) with the S-CORE middleware (mw::com/LoLa, gatewayd, someipd) and the cruise-control app running in the PVM.
**Rationale:** STK-01, layering of guide 08 §2 (`--hyp` variant); a Linux GVM is optional.

#### SYS-02 — Cruise-control interfaces unchanged
| Attribute | Value |
|---|---|
| ECU | `hpc` |
| Function | F-02 |
| Type | interface |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-02 · STK-04 · guide 09 §4 |
| Verification | outputs within §4 ranges (SYS-T-02, SYS-T-07); XDL interface list identical to `score` v1.1.0; no SIG-08 offer and no `throttle_req` publication from `hpc` · T · SYS.4 |
| Release | PoC |
| Status | draft |

**Requirement:** The hpc shall consume `sim_clock_sts`, `ego_velocity_sts`, `ego_delta_speed_sts` and `vcu_cc_engage_sts` and provide `thruttle_req` and `adas_cc_target_speed_sts` with the SOME/IP IDs, units, ranges and wire types of §4, keeping `adas_near_obstacle_distance` and `adas_near_obstacle_level` declared but not used and not offered, as score-adas does, with the throttle request published only as `thruttle_req` (0x0BB8 / 30601), never as `throttle_req`, and `sim_clock_sts` read as float32 milliseconds as delivered by `bridge-e2e`.
**Rationale:** these are the 8 interfaces of the XDL `score` element as score-adas realises them; the obstacle level comes with the radar-fusion CR (OP-20).

#### SYS-03 — Cruise-control behaviour equal to score-adas
| Attribute | Value |
|---|---|
| ECU | `hpc` |
| Function | F-02 |
| Type | functional |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-02, OP-31 |
| Verification | back-to-back to the golden score-adas outputs within 0.05 and 50 ms per sample, pulsed deltas (value, then 0); one unpulsed delta moves the target by exactly its value · T · SYS.4, SYS.5 |
| Release | PoC |
| Status | draft |

**Requirement:** When the hpc receives the recorded score-adas input trace of the default Studio scenario, the hpc shall publish `thruttle_req` and `adas_cc_target_speed_sts` equal to the score-adas outputs of that trace, with a value difference no larger than 0.05 (in the §4 unit) and a time shift no larger than 50 ms per sample, except that the hpc applies each `ego_delta_speed_sts` event once: the CC target changes by exactly its value (clamped as score-adas) and not again until the next event.
**Rationale:** same behaviour as score-adas, checked on identical inputs without CARLA; delta once per event: PO deviation (OP-31).

#### SYS-04 — Cruise-control output cycle and tracking
| Attribute | Value |
|---|---|
| ECU | `hpc` |
| Function | F-02 |
| Type | timing |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-02 · STK-10 |
| Verification | SYS-T-02: both outputs at 18 Hz or more while engaged, no gap above 100 ms; SYS-T-07: studio_run `cruiseTrackingKmh` ≤ 5.0 km/h · T · SYS.5 |
| Release | PoC |
| Status | draft |

**Requirement:** While `vcu_cc_engage_sts` is true, the hpc shall publish `thruttle_req` and `adas_cc_target_speed_sts` once per cruise-control cycle of 50 ms, each computed from the latest `ego_velocity_sts` received, such that the median deviation of the ego speed from `adas_cc_target_speed_sts` is no larger than 5.0 km/h from 8 s after engagement.
**Rationale:** the 50 ms wall-clock loop of score-adas (`kControlPeriodMs`, worst case 100 ms from a sample to its output, §7.1) and the studio_run tracking criterion.

#### SYS-05 — Readiness towards the Studio provider
| Attribute | Value |
|---|---|
| ECU | `hpc` |
| Function | F-05 |
| Type | diagnostic |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-01 · STK-04 · guide 09 §7 · OP-30 |
| Verification | health status healthy within 120 s of the container start; unhealthy within 8 s after someipd is stopped · D · SYS.4 |
| Release | PoC |
| Status | draft |

**Requirement:** The hpc shall report its readiness as the docker health status of its runner container `hpc-qnx-runner` (interface of §7.5): healthy within 120 s of the container start and only while the PVM has booted, gatewayd, someipd and the cruise-control app run and the 0x0BB8 offer is seen, and unhealthy within 8 s after one of these ends.
**Rationale:** Studio treats readiness as a separate fact from a running image (guide 09 §7); replaces the fixed 12 s wait of score-adas.

#### SYS-06 — App extension point on the PVM
| Attribute | Value |
|---|---|
| ECU | `hpc` |
| Function | F-01 |
| Type | constraint |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-03 |
| Verification | a sample app placed at the extension point starts at boot next to the CC app, and SYS-T-02 still passes · D · SYS.4 |
| Release | PoC |
| Status | draft |

**Requirement:** The hpc shall start at boot every app placed at its documented PVM app extension point (one app folder with its start entry and its S-CORE communication configuration), without a change to the QNX image recipe or to the cruise-control app.
**Rationale:** AEB and radar fusion follow as CHANGE requests on `hpc`.

#### SYS-07 — Build inputs and licence hygiene
| Attribute | Value |
|---|---|
| ECU | `hpc` |
| Function | F-01 |
| Type | constraint |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-08 · PO decision (references distil-only) |
| Verification | history scan of the delivery branches finds no QNX binary, image or licence; the build log names only the allowed inputs · I · SYS.4 |
| Release | PoC |
| Status | draft |

**Requirement:** The hpc shall be built only from the factory's sources, the Studio-pinned repositories and the QNX SDP and licence found at the machine paths qnx_sdp and qnx_license, with no QNX binary, image or licence file committed to git.
**Rationale:** educational QNX licence; the PO's reference folders are distil-only and never a dependency of the delivery.

#### SYS-08 — Reproducible setup guide
| Attribute | Value |
|---|---|
| ECU | `hpc` |
| Function | F-01 |
| Type | constraint |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-09 (STK-11, STK-12: delivery items, OP-19) |
| Verification | dry run of the setup guide from a fresh clone with an own SDP · D · SYS.4 |
| Release | PoC |
| Status | draft |

**Requirement:** The hpc shall be delivered with a setup guide that takes a user with an own QNX SDP 8.0 from a clean checkout to passing SYS-T-01 and SYS-T-07.
**Rationale:** open-source community base; the catalogue entry and the harvest are factory delivery items (OP-19).

### 6.2 `xverse-studio`

#### SYS-09 — New example card "Autoverse with HPC"
| Attribute | Value |
|---|---|
| ECU | `xverse-studio` |
| Function | F-03 |
| Type | functional |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-05 |
| Verification | the card is listed by the Studio API with the AEB / radar-fusion note in its description; the "autoverse-platform" blueprint and contract are byte-identical; its run still passes · I · SYS.4 |
| Release | PoC |
| Status | draft |

**Requirement:** The xverse-studio shall offer a new example card "Autoverse with HPC" next to the existing cards, with the example "autoverse-platform" left byte-identical and a card description stating that AEB and radar fusion are not provided on it.
**Rationale:** the teammate's example stays untouched; "autoverse-platform" stays the AEB regression card (Appendix C #6).

#### SYS-10 — XDL realization of the score element on hpc
| Attribute | Value |
|---|---|
| ECU | `xverse-studio` |
| Function | F-03 |
| Type | interface |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-04 · STK-02 · guide 09 §5 |
| Verification | `xdl validate` and `experiment compile` pass; the plan diff to the Linux plan shows only the score target and artifact · A · SYS.4 |
| Release | PoC |
| Status | draft |

**Requirement:** The xverse-studio shall realize the score element of the card on a new virtual-machine Deployment target for hpc, with the System, the Component and its 8 interfaces unchanged and a compiled plan that differs from the Linux plan only in the score target and artifact.
**Rationale:** a second realization is a new Deployment, not a new System element (guide 09 §5).

#### SYS-11 — Card run starts hpc as the only CC provider
| Attribute | Value |
|---|---|
| ECU | `xverse-studio` |
| Function | F-05 |
| Type | functional |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-04 · STK-02 |
| Verification | run log: enrolled `hpc` runner started with its CPU / memory limits, score-adas container not started, vehicle started after healthy; studio_run `cruiseStatusMaxMs` ≤ 300 ms · T · SYS.5 |
| Release | PoC |
| Status | draft |

**Requirement:** When a run of the card starts, the xverse-studio shall start the enrolled hpc runner container, with the CPU and memory limits recorded at its one-time enrolment (OP-26), in place of the score-adas container, and start the vehicle only after its health status is healthy (§7.5).
**Rationale:** one CC provider per run (guide 08 one-offer rule); enrolment is a one-time step (SYS-12, ADR-06).

#### SYS-12 — Refusal when QNX is missing on the machine
| Attribute | Value |
|---|---|
| ECU | `xverse-studio` |
| Function | F-03 |
| Type | diagnostic |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-08 · STK-09 |
| Verification | enrolment with qnx_sdp pointing at a missing folder: refusal message names the path; no container started · D · SYS.4 |
| Release | PoC |
| Status | draft |

**Requirement:** If the QNX SDP or licence is missing at the machine path qnx_sdp or qnx_license, then the xverse-studio shall refuse the hpc enrolment with a message naming the missing path, without starting score-adas instead.
**Rationale:** QNX comes only from the machine; no silent fallback.

#### SYS-13 — Project export with evidence
| Attribute | Value |
|---|---|
| ECU | `xverse-studio` |
| Function | F-03 |
| Type | functional |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-06 |
| Verification | the export re-imports into a fresh Studio data folder and validates; the SYS-T-07 evidence is attached · D · SYS.4 |
| Release | PoC |
| Status | draft |

**Requirement:** When the PO exports the project of the card, the xverse-studio shall produce a project export that re-imports and validates with xdl, with the SYS-T-07 run evidence attached.
**Rationale:** delivery = card, project export and evidence.

#### SYS-14 — X-COM data path and simulation pace (runtime fixes 1–3)
| Attribute | Value |
|---|---|
| ECU | `xverse-studio` |
| Function | F-04 |
| Type | timing |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-07 · STK-10 |
| Verification | studio_run `bridgeP95Ms` ≤ 60 ms, `vcuReactionP95Ms` ≤ 100 ms, `vcuFreezes` = 0, `simSpeedMin` ≥ 0.85 · T · SYS.5 |
| Release | PoC |
| Status | draft |

**Requirement:** The xverse-studio shall, in every run it starts, forward on each X-COM route only the latest value at ingress, give each component pipe a 1 MiB buffer and start CARLA at Low rendering quality, such that the outside-to-VCU hop stays within 60 ms (p95 per direction), the `vcu_throttle_cmd` reaction within 100 ms (p95), no VCU freeze of 0.3 s or longer occurs and `sim_clock_sts` advances by 0.85 s or more per wall-clock second in every 10 s window.
**Rationale:** three of the four local runtime fixes (SYS-15 merged, §2), one work package on the factory's xverse-studio branch; fix 4 is SYS-16 (OP-22).

#### SYS-21 — Start refusal on a conflicting provider
| Attribute | Value |
|---|---|
| ECU | `xverse-studio` |
| Function | F-03 |
| Type | diagnostic |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-04 · STK-02 · Appendix C #1, #2 · ADR-06 |
| Verification | SYS-T-06 conflict cases: refusal names the container or address; nothing of the card started; the user's containers still running · D · SYS.4 |
| Release | PoC |
| Status | draft |

**Requirement:** When a run of the card "Autoverse with HPC" starts, the xverse-studio shall refuse the start with a message naming the conflicting container or address, without stopping it, if within 5 s a service 0x0BB8 offer not from `hpc` is visible on `xverse-someip`, a `bridge-e2e` other than its own instance (172.31.42.2) or a radar-fusion ECU runs, the `bridge-e2e` image digest differs from the enrolled one, or the board address 172.31.42.22 answers.
**Rationale:** one 0x0BB8 provider and one pinned bridge per run; the user's stack is never touched (§1.1, v1.3 no runtime while a board is on the net); 5 s is OP-25.

#### SYS-22 — Run end on hpc readiness timeout or loss
| Attribute | Value |
|---|---|
| ECU | `xverse-studio` |
| Function | F-05 |
| Type | diagnostic |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-02 · STK-04 · OP-29 |
| Verification | no CC app: failed at 120 s, nothing left · D · SYS.4 (SYS-T-06); PVM stopped while engaged: ended ≤ 5 s after unhealthy, nothing left · T · SYS.5 (SYS-T-10) |
| Release | PoC |
| Status | draft |

**Requirement:** If the hpc runner is not healthy within 120 s of its start or turns unhealthy during a run, then the xverse-studio shall end the run with a verdict naming `hpc` readiness, stopping the vehicle loop first and then the processes and the runner it started, within 5 s of that event.
**Rationale:** the unchanged VCU holds the last `thruttle_req` while engaged, so loss of `hpc` must end the run (OP-29); XDL readiness is `failurePolicy: fail-fast`.

### 6.3 `vcu`
Existing, unchanged: one boundary SYS, verified by the system scenarios only (no team, no work package, OP-24).

#### SYS-19 — VCU boundary unchanged
| Attribute | Value |
|---|---|
| ECU | `vcu` |
| Function | F-02 |
| Type | interface |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-02 · STK-10 · OP-24 |
| Verification | SYS-T-07 / SYS-T-09: `vcu_cc_engage_sts` true then false; `vcu_throttle_cmd` at 5 Hz or more; studio_run `vcuReactionP95Ms` ≤ 100 ms, `vcuFreezes` = 0 · T · SYS.5 |
| Release | PoC |
| Status | draft |

**Requirement:** The vcu shall continue to consume `ego_velocity_sts`, `thruttle_req` and the driver inputs and to produce `vcu_cc_engage_sts` and `vcu_throttle_cmd` unchanged, applying the last received `thruttle_req` while `vcu_cc_engage_sts` is true and the driver pedals while it is false.
**Rationale:** `hpc` replaces score-adas without a VCU change (OP-08); the VCU has no `thruttle_req` timeout, so loss of `hpc` ends the run (SYS-22).

### 6.4 `xcom-gateway`
Existing, unchanged (`bridge-e2e` routes of §4, Zenoh router): no code change; its gateway requirements SYS-17 and SYS-18 are in §10.2.

### 6.5 `carla-sim`
Existing; only the vehicle loop of the Studio-pinned copy changes (runtime fix 4, OP-22). Low quality is set by `xverse-studio` (SYS-14).

#### SYS-16 — Vehicle loop at 20 ticks per second (runtime fix 4)
| Attribute | Value |
|---|---|
| ECU | `carla-sim` |
| Function | F-04 |
| Type | timing |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-07 · STK-10 · OP-22 |
| Verification | `ego_velocity_sts` and `sim_clock_sts` at 15 Hz or more on the router; studio_run `simSpeedMin` ≥ 0.85 · T · SYS.5 |
| Release | PoC |
| Status | draft |

**Requirement:** While a run started by the Studio provider is active, the carla-sim shall advance the synchronous simulation at 20 ticks per second (0.05 s per tick), publishing `sim_clock_sts`, `ego_velocity_sts` and `adas_near_obstacle_distance` on every tick and using the latest `vcu_throttle_cmd`, `vcu_cc_engage_sts`, `adas_cc_target_speed_sts` and `adas_near_obstacle_level` received before each tick, with the manual control window publishing `ego_delta_speed_sts` unchanged on each Z / X key press.
**Rationale:** a 60 Hz loop in synchronous mode runs the simulation faster or slower than real time; 20 × 0.05 s = 1 s.

### 6.6 `aaos-cluster`
As §6.3 (OP-24).

#### SYS-20 — Cluster boundary unchanged
| Attribute | Value |
|---|---|
| ECU | `aaos-cluster` |
| Function | F-02 |
| Type | interface |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-02 · STK-10 · OP-24 |
| Verification | SYS-T-07 / SYS-T-09: its inputs on the router (`adas_cc_target_speed_sts` set while engaged); VAL.1 step 2 shows the CC target · T · SYS.5 |
| Release | PoC |
| Status | draft |

**Requirement:** The aaos-cluster shall continue to consume `ego_velocity_sts`, `vcu_cc_engage_sts`, `adas_cc_target_speed_sts` and `adas_near_obstacle_level` unchanged, showing the default obstacle level 0 while `adas_near_obstacle_level` is not driven.
**Rationale:** the cluster HMI stays as today (OP-07); the obstacle level arrives with the radar-fusion CR (OP-20).

---

## 7. Non-functional requirements

### 7.1 Timing
| Chain | Hop | Budget | Measured at |
|---|---|---|---|
| F-02 speed → CC throttle → VCU | `carla-sim` → X-COM → bridge-e2e → `hpc` (`ego_velocity_sts`) | 60 ms (p95) | monitor: outside router → bridge |
| | `hpc` CC cycle (`ego_velocity_sts` in → `thruttle_req` out): 50 ms period plus compute | 100 ms (worst case) | SYS-T-02 bench trace |
| | `hpc` → bridge-e2e → X-COM → `vcu` (`thruttle_req`) | 60 ms (p95) | studio_run `bridgeP95Ms` |
| | `vcu` reaction (`thruttle_req` → `vcu_throttle_cmd`) | 100 ms (p95) | studio_run `vcuReactionP95Ms` |
| | **Total** | **≤ 320 ms** | |
| CC engage status | driver C key → `vcu` → `vcu_cc_engage_sts` on the outside router | **≤ 300 ms** | studio_run `cruiseStatusMaxMs` |

### 7.2 Functional safety
QM (PoC), no safety case. No `thruttle_req` timeout in the VCU (SIG-06); on `hpc` loss Studio ends the run within 13 s (SYS-05, SYS-22, OP-29).

### 7.3 Cybersecurity
Future work: no TARA in the PoC. Basic constraint only: no secrets, licence files or QNX binaries in code, config or git (SYS-07).

### 7.4 Performance and resources
QNX VM in the runner container on host KVM (nested); disk: about 20–30 GB for S-CORE Bazel cache and QNX images (guide 08 §5); the run meets studio_run `simSpeedMin` ≥ 0.85 with `hpc` running (SYS-14).

### 7.5 Availability and startup
Readiness interface (F-05): docker `HEALTHCHECK` of `hpc-qnx-runner`, states starting / healthy / unhealthy, read by the provider (`docker inspect`). Probe passes if PVM `pidin` lists gatewayd, someipd and the CC app and a SOME/IP SD offer of 0x0BB8 instance 1 from `hpc` was seen in the last 2.5 s (constraint: `hpc` someipd `cyclic_offer_delay` ≤ 1000 ms, SCORE-COM, WP-02: one lost offer tolerated, 2 × 1 s < 2.5 s; Linux reference 2000 ms in `cc_s-core/tests/integration/vsomeip.json`); interval 1 s, timeout 1 s, 2 retries, start period 120 s: unhealthy ≤ 2.5 + 1 (last passing probe) + 2 × (1 + 1) = 7.5 s after any probe condition ends, 0.5 s under SYS-05's 8 s (OP-30). Producer SYS-05; consumers SYS-11 (vehicle start only if healthy), SYS-22 (run end on timeout or loss).

---

## 8. Diagnostics

No new DTC; health is the Studio readiness fact.

| ECU | Monitored fault | DTC | Fault reaction | SOVD / UDS service | Freeze frame | Fault-injection hook |
|---|---|---|---|---|---|---|
| `hpc` | QNX VM not booted, or gatewayd / someipd / CC app not running, or CC service not offered | — | unhealthy (SYS-05); Studio ends the run (SYS-22); until then the VCU holds the last `thruttle_req` while engaged | — | — | stop someipd (SYS-T-01); stop the PVM while engaged (SYS-T-10) |
| `xverse-studio` | QNX SDP or licence missing at qnx_sdp / qnx_license | — | enrolment refused, path named (SYS-12) | — | — | point qnx_sdp at a missing folder (SYS-T-06) |

---

## 9. References

| ID | Document | Version / chapter | URL or path |
|---|---|---|---|
| REF-01 | Guide 08: QNX in QEMU/KVM, QNX Hypervisor, S-CORE on QNX | §2, §5 | `~/xverse-factory/knowledge/guides/08-howto-qnx-qemu-hypervisor-score.md` |
| REF-02 | Guide 09: X-Verse Studio and XDL | §4, §5, §7 | `~/xverse-factory/knowledge/guides/09-xverse-studio-and-xdl.md` |
| REF-03 | studio_run.py criteria | v0.21 | `~/xverse-factory/scripts/studio_run.py` |
| REF-04 | X-Verse signal catalog | 2026-11-10 | `~/xverse-factory/cache/catalog/signal-catalog.md` |
| REF-05 | QNX SDP 8.0 documentation | 8.0 | machine path `qnx_sdp` |

---

## 10. Gateway (X-COM) requirements

### 10.1 Routing table
| Signal | Route | From | To | Conversion (type, byte order) | Instance |
|---|---|---|---|---|---|
| SIG-01 `sim_clock_sts` | `carla-sim` → `hpc` | Zenoh `vehicle/status/clock_status` | SOME/IP 0x1234 / 30500 | string s → float32 ms (× 1000), native LE | `bridge-e2e` |
| SIG-02 `ego_velocity_sts` | `carla-sim` → `hpc`; → `vcu`, `aaos-cluster` | Zenoh `vehicle/status/velocity_status` | SOME/IP 0x1234 / 30501; Zenoh | string → float32, native LE; Zenoh unchanged | `bridge-e2e`; router |
| SIG-03 `ego_delta_speed_sts` | `carla-sim` → `hpc` | Zenoh `vehicle/control/delta_speed` | SOME/IP 0x1234 / 30502 | string → float32, native LE; drops 0, dedup, delta then 0 after 100 ms | `bridge-e2e` |
| SIG-04 `vcu_cc_engage_sts` | `vcu` → `hpc`; → `carla-sim`, `aaos-cluster` | Zenoh `vcu/control/cc_engage_sts` | SOME/IP 0x1234 / 30503; Zenoh | string "true"/"false" → bool; Zenoh unchanged | `bridge-e2e`; router |
| SIG-05 `adas_near_obstacle_distance` | `carla-sim` → `hpc` | Zenoh `adas/radar_sensor/near_obstacle_distance` | SOME/IP 0x1234 / 30504 | string → float32, native LE | `bridge-e2e` |
| SIG-06 `thruttle_req` | `hpc` → `vcu` | SOME/IP 0x0BB8 / eg 1 / 30601 | Zenoh `adas/cruise_control/thruttle_req` | float32 native LE → ASCII string | `bridge-e2e`; router |
| SIG-07 `adas_cc_target_speed_sts` | `hpc` → `carla-sim`, `aaos-cluster` | SOME/IP 0x0BB8 / eg 1 / 30600 | Zenoh `adas/cruise_control/target_speed` | float32 native LE → ASCII string | `bridge-e2e`; router |
| SIG-08 `adas_near_obstacle_level` | `hpc` → `carla-sim`, `aaos-cluster` | SOME/IP 0x0BB8 / eg 1 / 30602 | Zenoh `adas/radar_fusion/near_obstacle_level` | uint8 → string "0" … "3" | `bridge-e2e`; router |
| SIG-09 `vcu_throttle_cmd` | `vcu` → `carla-sim` | Zenoh `vcu/control/throttle_cmd` | Zenoh | none | router |
| driver inputs (§4) | `carla-sim` (manual window) → `vcu` | Zenoh `vehicle/control/cc_engage_req`, `vehicle/command/acc_pedal_sts`, `vehicle/command/brake_pedal_sts` | Zenoh | none | router |

The IDs are the Studio `bridge-e2e` ID set (OP-20), kept inside the card (catalogue: "Studio bridge-e2e variant", not a catalog correction). The AEB and radar-fusion CRs choose one ID set (OP-27). One `bridge-e2e` instance per run (SYS-21); AEB routes (0x0BBB / 0x0BBC, REQ-001) stay out of the card's `bridge-e2e` image (enrolled digest, ADR-06).

### 10.2 Gateway requirements

#### SYS-17 — `bridge-e2e` routes of the CC signals
| Attribute | Value |
|---|---|
| ECU | `xcom-gateway` |
| Function | F-02 |
| Type | interface |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-02 · STK-04 · OP-23 |
| Verification | SYS-T-02: the `hpc` outputs appear on their Zenoh keys as strings; SYS-T-07: studio_run `bridgeP95Ms` ≤ 60 ms, image digest equal to the enrolled one · T · SYS.4 |
| Release | PoC |
| Status | draft |

**Requirement:** The xcom-gateway shall route, in its `bridge-e2e` instance, `sim_clock_sts`, `ego_velocity_sts`, `ego_delta_speed_sts`, `vcu_cc_engage_sts` and `adas_near_obstacle_distance` from Zenoh to SOME/IP service 0x1234, and `thruttle_req`, `adas_cc_target_speed_sts` and, when offered, `adas_near_obstacle_level` (not offered by `hpc`, OP-20) from SOME/IP service 0x0BB8 to Zenoh, with the §10.1 conversions, within 60 ms (p95) per direction, using in the card only the `bridge-e2e` image whose digest the hpc enrolment recorded (ADR-06), with the mapping of §4; a different digest is refused (SYS-21) (OP-20).
**Rationale:** the mapping stays unchanged; `hpc` replaces score-adas as the SOME/IP peer.

#### SYS-18 — Zenoh router routes between the X-Verse ECUs
| Attribute | Value |
|---|---|
| ECU | `xcom-gateway` |
| Function | F-02 |
| Type | interface |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-02 · STK-10 · OP-23 |
| Verification | the eight driven §4 keys (all but SIG-08, OP-20) and the three driver-input keys observed on the router in the run; studio_run `vcuReactionP95Ms` ≤ 100 ms · T · SYS.5 |
| Release | PoC |
| Status | draft |

**Requirement:** The xcom-gateway shall forward, in its Zenoh router instance, `sim_clock_sts`, `ego_velocity_sts`, `ego_delta_speed_sts`, `vcu_cc_engage_sts`, `adas_near_obstacle_distance`, `thruttle_req`, `adas_cc_target_speed_sts`, `adas_near_obstacle_level`, `vcu_throttle_cmd` and the driver inputs of §4 between `carla-sim`, `vcu`, `aaos-cluster` and `bridge-e2e` with key and payload unchanged, within the 60 ms (p95) hop budget of §7.1.
**Rationale:** covers the unchanged producers and consumers `vcu`, `carla-sim` and `aaos-cluster` without a code change (OP-23).

---

## 11. System architecture

### 11.1 Deployment view
| ECU | Runs on | OS / partition | Container / image / process | Started by |
|---|---|---|---|---|
| `hpc` | Linux host (KVM, nested), docker net `xverse-someip` 172.31.42.20 (ADR-04) | QNX Neutrino 8.0 x86_64 in QEMU/KVM as QNX Hypervisor host (PVM); GVM optional | runner container `hpc-qnx-runner`; image built locally from factory sources and the machine SDP, never pushed | Studio provider (SYS-11) |
| `xverse-studio` | Linux host | Linux processes | Studio API + provider from the factory `nivi/hpc…` worktree of xverse-studio 382c157 | PO (Studio launcher) |
| `vcu` | Linux host | Linux process | `vecu/vcu_zenoh/src/main.py` (Studio-pinned autoverse, unchanged) | Studio |
| `xcom-gateway` | Linux host: Zenoh router :7447 + `bridge-e2e` 172.31.42.2 | Linux | router process (Studio); container `bridge-e2e` (the enrolled image, pinned by digest, mapping of §4, digest checked at start) | Studio |
| `carla-sim` | Linux host with GPU | Linux processes | CARLA 0.9.15 at Low quality + `bridges/carla/examples/virtual_vehicle.py` (20-tick loop, factory branch) + manual control window | Studio |
| `aaos-cluster` | Linux host, Cuttlefish VM | Android Automotive guest | `cuttlefish-orchestration-cont`, adb `localhost:6520` (unchanged) | Studio |

### 11.2 Network topology
```mermaid
flowchart LR
  subgraph HOST["Linux host (KVM, nested)"]
    STU["xverse-studio<br/>Studio API + provider"]
    ZR(("Zenoh router :7447"))
    CS["carla-sim<br/>CARLA 0.9.15 + virtual_vehicle.py"]
    V["vcu<br/>vcu_zenoh"]
  end
  subgraph NET["docker net xverse-someip 172.31.42.0/24"]
    B["bridge-e2e 172.31.42.2"]
    subgraph HR["hpc runner container 172.31.42.20"]
      Q["QEMU/KVM: QNX 8.0 PVM<br/>someipd, gatewayd, CC app, /data/apps"]
    end
  end
  subgraph CF["Cuttlefish VM"]
    CL["aaos-cluster"]
  end
  CS ---|Zenoh| ZR
  V ---|Zenoh| ZR
  CL ---|"Zenoh (android gateway)"| ZR
  B ---|Zenoh| ZR
  B ---|"SOME/IP UDP 0x1234 (to hpc), 0x0BB8 (from hpc)"| Q
  STU -.->|"docker start, readiness"| HR
```

Source: `03-system-architecture/diagrams/topology.mmd`.

### 11.3 Software stack per ECU
| ECU | Layer | Technology | Owning team |
|---|---|---|---|
| `hpc` | Application | CC app, 1:1 port of `cc_s-core/score/cruise_control` (C++17), built with `--config=score-qnx-x86_64` | sw-app-adas |
| | Middleware: communication | mw::com / LoLa, gatewayd, someipd (vsomeip), `gateway_mw_someip_config.json` with unchanged IDs | SCORE-COM |
| | OS, hypervisor, runner | QNX 8.0 image, QNX Hypervisor PVM, `/data/ecu-start.sh` boot entry, app extension point, readiness probe, runner container + QEMU/KVM, setup guide | XV-HPC |
| `xverse-studio` | Provider, blueprint, XDL | card `autoverse-hpc`, Deployment `local-autoverse-hpc`, `hpc` enrolment / start / readiness, QNX path check, export; runtime fixes 1–3 | XV-STUDIO |
| `xcom-gateway` | Bridge and backbone | `zenoh-someip-bridge` (`bridge-e2e`), Zenoh router; unchanged | XV-XCOM (verification only) |
| `vcu` | Application | `vcu_zenoh` (Python) | none: verification only (SYS-19) |
| `carla-sim` | Application | `virtual_vehicle.py` loop at 20 ticks (Studio-pinned `bridges/carla`) | sw-app-vehicle-motion |
| | Simulator | CARLA 0.9.15 server | unchanged (regression only) |
| `aaos-cluster` | Application and OS | cluster app, AAOS Cuttlefish | none: verification only (SYS-20) |

### 11.4 Component view
| ECU | System element | SW / HW | Interfaces (§4 IDs) | Realises (§6 IDs) |
|---|---|---|---|---|
| `hpc` | runner container + QEMU/KVM QNX 8.0 VM as Hypervisor host (PVM) | SW, virtual HW | — | SYS-01 |
| `hpc` | `HEALTHCHECK` probe (PVM processes alive, 0x0BB8 offered) | SW | docker health status (§7.5) | SYS-05 |
| `hpc` | gatewayd + someipd + mw::com config (0x1234 consumer, 0x0BB8 provider) | SW | SIG-01 … SIG-07 (SIG-05 declared) | SYS-02, SYS-04 |
| `hpc` | CC app (1:1 port) | SW | SIG-01 … SIG-04, SIG-06, SIG-07 | SYS-02, SYS-03, SYS-04 |
| `hpc` | app extension point `/data/apps/<app>/` started by the boot entry | SW | — | SYS-06 |
| `hpc` | build recipe (QNX x86_64 toolchain, image staging from the machine SDP), setup guide, catalogue entry | SW | — | SYS-07, SYS-08 |
| `xverse-studio` | blueprint card `autoverse-hpc` + contract | SW | — | SYS-09 |
| `xverse-studio` | XDL Deployment `local-autoverse-hpc` (target `score-qnx-target`) | SW | SIG-01 … SIG-08 | SYS-10 |
| `xverse-studio` | provider: `hpc` enrolment with QNX path check and CPU / memory limits, start in place of score-adas, conflicting-provider and bridge-digest refusal, readiness wait and run end | SW | docker health status (§7.5) | SYS-11, SYS-12, SYS-21, SYS-22 |
| `xverse-studio` | project export + evidence | SW | — | SYS-13 |
| `xverse-studio` | runtime fixes: latest-value ingress per route, 1 MiB component pipes, CARLA Low quality | SW | SIG-01, SIG-09 | SYS-14 |
| `carla-sim` | `virtual_vehicle.py` vehicle loop at 20 ticks | SW | SIG-01, SIG-02, SIG-04, SIG-05, SIG-07 … SIG-09 | SYS-16 |
| `xcom-gateway` | `bridge-e2e` mapping (unchanged) | SW | SIG-01 … SIG-08 | SYS-17 |
| `xcom-gateway` | Zenoh router | SW | SIG-01 … SIG-09 | SYS-18 |
| `vcu` | `vcu_zenoh`, unchanged | SW | SIG-02, SIG-04, SIG-06, SIG-09 | SYS-19 |
| `aaos-cluster` | cluster app, unchanged | SW | SIG-02, SIG-04, SIG-07, SIG-08 | SYS-20 |

### 11.5 Dynamic view
| Step | Trigger | Behaviour | SYS |
|---|---|---|---|
| 0 | one-time enrolment | QNX path check (refuse, name the path); limits and image digests recorded | SYS-12 |
| 1 | PO starts the card's run | conflict check of SYS-21 (5 s); refuse and name the conflict | SYS-21 |
| 2 | check passed | start order: router → CARLA (Low) → VCU → `bridge-e2e` → enrolled `hpc` runner (score-adas container not started) | SYS-11, SYS-14 |
| 3 | runner started | QNX PVM boots; someipd, gatewayd, CC app, extension apps start; healthy within 120 s, else run fails | SYS-01, SYS-05, SYS-06, SYS-22 |
| 4 | `hpc` healthy | Studio starts vehicle (20 ticks), driver observer, Android, manual window | SYS-11, SYS-16 |
| 5 | driving | CC loop of §5.2 | SYS-02 … SYS-04, SYS-14, SYS-17 … SYS-20 |
| 6 | PVM process down or offer lost | unhealthy within 8 s; VCU holds the last `thruttle_req` while engaged; Studio ends the run within 5 s | SYS-05, SYS-19, SYS-22 |
| 7 | PO stops the run | the provider stops its processes and the `hpc` runner | SYS-11 |

### 11.6 Architecture decisions
| ADR | Decision | Alternative rejected | Reason |
|---|---|---|---|
| ADR-01 | `hpc` = runner container booting the QNX VM in QEMU/KVM | provider drives QEMU directly | provider keeps `docker start` + readiness (guide 09 §5, skill xdl-studio §5) |
| ADR-02 | second realization of `score` = new Deployment `local-autoverse-hpc`; System and Component unchanged | new System element | XDL rule: logical identity separate from realization |
| ADR-03 | new card `autoverse-hpc` with own blueprint entry and contract; the provider selects the `hpc` runner from the card's Deployment | copy of the provider | "autoverse-platform" files stay byte-identical; one provider owns the processes |
| ADR-04 | `hpc` on 172.31.42.20 (outside openDuT .12–.15, .22); SOME/IP SD finds it; only one 0x0BB8 offer per run | reuse 172.31.42.3 | the user's score-adas container stays untouched |
| ADR-05 | runtime-fix package = XV-STUDIO in xverse-studio + sw-app-vehicle-motion in Studio-pinned `bridges/carla` (`carla-sim`), factory `nivi/*` branches | carry the vehicle patch in xverse-studio | the file belongs to `bridges/carla` (OP-22) |
| ADR-06 | enrolment pins the runner image digest, the QNX image hash and the `bridge-e2e` image digest (the card's bridge is the enrolled digest, not a tag); a provider or image change means stop, clear, re-enrol | edit during a run | Studio re-hashes enrolled files every 5 s (`MPX-INSTALLATION-MISMATCH`) |

### 11.7 XDL realization (X-Verse vNext)
| Element | XDL kind | Interfaces (§4 SIG ↔ XDL id) | Target (targetClass) | Realization | Artifact | XDL change |
|---|---|---|---|---|---|---|
| `score` | Component | SIG-01 `controller-clock-milliseconds`, SIG-02 `cruise-input`, SIG-03 `controller-speed-increment`, SIG-04 `controller-cruise-engagement`, SIG-05 `controller-radar-distance` (declared, not used), SIG-06 `cruise-output`, SIG-07 `controller-target-output`, SIG-08 `controller-obstacle-level` (declared, not driven) | `score-qnx-target` (virtual-machine) | virtual | `hpc` runner image + QNX image, `maturity: prototype`; `sha256:` digest pinned at the release candidate | new deployment `local-autoverse-hpc` |
| `someip-bridge` | Device | in → out: SIG-01 `vehicle-clock-seconds` → `controller-clock-milliseconds`, SIG-02 `vehicle-speed` → `cruise-input`, SIG-03 `driver-speed-change` → `controller-speed-increment`, SIG-04 `vcu-cruise-status` → `controller-cruise-engagement`, SIG-05 `radar-distance` → `controller-radar-distance`, SIG-06 `cruise-output` → `cruise-throttle`, SIG-07 `controller-target-output` → `cruise-target`, SIG-08 `controller-obstacle-level` → `obstacle-level` | `someip-bridge-target` (container) | virtual | `bridge-e2e`, enrolled image, pinned by digest (ADR-06) | none |
| `carla` | Device | SIG-01 `vehicle-clock-seconds`, SIG-02 `vehicle-speed`, SIG-05 `radar-distance`, SIG-09 `vcu-throttle`, SIG-04 `vcu-cruise-status`, SIG-07 `cruise-target`, SIG-08 `obstacle-level` | `carla-target` (process) | simulated | `virtual_vehicle.py` with the 20-tick loop | none |
| `driver` | Component | SIG-03 `driver-speed-change`; driver inputs `driver-cruise`, `driver-throttle`, `driver-brake` (§4) | `driver-target` (process) | virtual | manual control window, unchanged | none |
| `vcu` | Device | SIG-02 `vehicle-speed`, SIG-06 `cruise-throttle`, SIG-04 `vcu-cruise-status`, SIG-09 `vcu-throttle` | `vcu-target` (process) | virtual | unchanged | none |
| `android` | Component | SIG-02 `vehicle-speed`, SIG-04 `vcu-cruise-status`, SIG-07 `cruise-target`, SIG-08 `obstacle-level` | `android-target` (container) | virtual | unchanged | none |

---

## 12. Operating modes and lifecycle
| Mode | Feature behaviour | Entry condition | Exit condition |
|---|---|---|---|
| off | `hpc` not running; no CC output | card not running | run of the card starts |
| starting | QNX VM boots, PVM starts gatewayd, someipd, CC app; not ready | runner container started | healthy (SYS-05) → standby; 120 s elapsed → failed (SYS-22) |
| standby | ready; CC disengaged; outputs per score-adas behaviour | ready and `vcu_cc_engage_sts` false | `vcu_cc_engage_sts` true, or unhealthy → unavailable |
| active | CC tracks the target; `thruttle_req` to the VCU | ready and `vcu_cc_engage_sts` true | `vcu_cc_engage_sts` false or unhealthy |
| unavailable | unhealthy; the VCU holds the last `thruttle_req` while engaged; Studio ends the run within 5 s (SYS-22) | from standby or active: a PVM process down or 0x0BB8 offer lost (unhealthy ≤ 8 s) | run ended → off |
| failed | run ended with an `hpc` readiness verdict; card processes and runner stopped (SYS-22) | not healthy 120 s after the runner start | PO starts a new run |
| refused | enrolment refused, missing path named (SYS-12); or run start refused, conflict named (SYS-21) | QNX SDP or licence missing; conflict at run start | cause removed, enrolment or start repeated |

---

## 13. Verification and validation plan
| Test | Requirements covered | Level | Method | Scenario / parameters | Pass criteria |
|---|---|---|---|---|---|
| SYS-T-01 | SYS-01, SYS-05, SYS-06 | SYS.4 | D | Bench: start the `hpc` runner (`--hyp`), sample app at the extension point; then stop someipd | SYS-01 hypervisor host and PVM processes listed; SYS-05 healthy within 120 s, unhealthy within 8 s after someipd stops, no unhealthy in 10 min healthy run; SYS-06 sample app runs next to the CC app |
| SYS-T-02 | SYS-02, SYS-03, SYS-04, SYS-17 | SYS.4 | T | Bench, no CARLA: replay of the golden score-adas input trace of the default Studio scenario, deltas -5 / +5 (no source 0), on the §4 Zenoh keys through bridge-e2e to `hpc` | SYS-02 every output within its §4 range; SYS-03 back-to-back within 0.05 / 50 ms per sample; SYS-04 both outputs at 18 Hz or more while engaged, no gap above 100 ms; SYS-17 the `hpc` outputs arrive on their Zenoh keys as strings |
| SYS-T-03 | SYS-07 | SYS.4 | I | History scan of the delivery branches; build log review | no QNX binary, image or licence in git; only allowed inputs; no reference-folder path |
| SYS-T-04 | SYS-08 | SYS.4 | D | Fresh clone, own QNX SDP 8.0, follow the setup guide | SYS-T-01 and SYS-T-07 pass; OP-19 delivery check (not a SYS-08 criterion) |
| SYS-T-05 | SYS-09, SYS-10 | SYS.4 | A | `xdl validate` + `experiment compile` of both plans; plan diff; Studio API card list; diff of "autoverse-platform" files | SYS-09 card listed with the AEB / radar-fusion note, "autoverse-platform" byte-identical; SYS-10 plans differ only in score target and artifact |
| SYS-T-06 | SYS-12, SYS-21, SYS-22 | SYS.4 | D | Enrolment with qnx_sdp, then qnx_license missing; card start with each of: score-adas, a test 0x0BB8 offerer, a second `bridge-e2e`, a radar-fusion container, a responder on 172.31.42.22, a bridge of another digest; a run with the CC app removed from the boot entry | SYS-12 refusal names the path, no container (nor score-adas) started; SYS-21 refusal within 5 s names the container or address, nothing of the card started, user containers untouched; SYS-22 run failed 120 s after the runner start with the `hpc` readiness message, card processes and runner stopped within 5 s |
| SYS-T-07 | SYS-02, SYS-03, SYS-04, SYS-11, SYS-14, SYS-16, SYS-17, SYS-18, SYS-19, SYS-20 | SYS.5 | T | `studio_run.py run` of the card "Autoverse with HPC", default scenario (W, C, X, Z, C, S); variant latch: C at 40 km/h, one X, no source 0; regression of vcu, xcom-gateway, carla-sim, aaos-cluster | all studio_run verdicts PASS: `simSpeedMin` ≥ 0.85, `bridgeP95Ms` ≤ 60 ms, `vcuReactionP95Ms` ≤ 100 ms, `vcuFreezes` = 0, `cruiseStatusMaxMs` ≤ 300 ms, `cruiseTrackingKmh` ≤ 5.0 km/h; outputs within §4 ranges; bridge digest equal to the enrolled one; SYS-16 vehicle signals at 15 Hz or more; SYS-17/SYS-18 the eight driven §4 keys on the router (SIG-08 not driven); SYS-19 engage true then false, `vcu_throttle_cmd` ≥ 5 Hz; SYS-20 CC target set while engaged; SYS-03 latch: target 45 km/h, then no change |
| SYS-T-08 | SYS-13 | SYS.4 | D | Export the project of the card; re-import into a fresh data folder | re-import validates with xdl; SYS-T-07 evidence attached |
| SYS-T-09 | SYS-09, SYS-14, SYS-16, SYS-19, SYS-20 | SYS.5 | T | `studio_run.py run` of the unchanged card "autoverse-platform" (score-adas) with the runtime fixes | all studio_run verdicts PASS (same thresholds as SYS-T-07); SYS-19 and SYS-20 as in SYS-T-07 |
| SYS-T-10 | SYS-22 | SYS.5 | T | `studio_run.py run` of the card; at about 40 km/h with CC engaged, stop the `hpc` PVM (QEMU process in the runner) | SYS-22 run ended with the `hpc` readiness verdict within 13 s of the stop (unhealthy ≤ 8 s + 5 s); no card process or runner left; the user's containers untouched |

Criteria are the signal-level judges for trace replays and bench tests; the latency metrics of studio_run (named in each `note`) remain the judges of the Studio runs.
```yaml
# nivi-criteria
- {id: C-02-a, req: SYS-02, scenario: SYS-T-02, key: SIG-06, check: all, op: ">=", value: -3}
- {id: C-02-b, req: SYS-02, scenario: SYS-T-02, key: SIG-06, check: all, op: "<=", value: 2}
- {id: C-02-d, req: SYS-02, scenario: SYS-T-07, key: SIG-06, check: all, op: "<=", value: 2}
- {id: C-03-a, req: SYS-03, scenario: SYS-T-02, key: SIG-07, check: all, op: ">=", value: 0, ignore: [-1]}
- {id: C-03-b, req: SYS-03, scenario: SYS-T-02, key: SIG-06, check: max, op: ">", value: 0, note: "plus the SYS-03 back-to-back diff"}
- {id: C-03-d, req: SYS-03, scenario: SYS-T-07, key: SIG-07, check: all, op: ">=", value: 0, ignore: [-1]}
- {id: C-03-e, req: SYS-03, scenario: SYS-T-07, marks: [SYS-T-07-latch], key: SIG-07, check: reaches, value: 45, tol: 0.1, note: "40 + one +5"}
- {id: C-03-f, req: SYS-03, scenario: SYS-T-07, marks: [SYS-T-07-latch], key: SIG-07, check: max, op: "<=", value: 45, tol: 0.1, note: "no further change"}
- {id: C-04-a, req: SYS-04, scenario: SYS-T-07, key: SIG-06, check: max, op: ">", value: 0, note: "studio_run cruiseTrackingKmh <= 5.0"}
- {id: C-04-b, req: SYS-04, scenario: SYS-T-07, key: SIG-07, check: max, op: ">", value: 0, note: "CC target set while engaged"}
- {id: C-04-c, req: SYS-04, scenario: SYS-T-02, marks: [SYS-T-02-cc], key: SIG-06, check: rate, value: 18, note: "engaged window; no gap above 100 ms"}
- {id: C-04-d, req: SYS-04, scenario: SYS-T-02, marks: [SYS-T-02-cc], key: SIG-07, check: rate, value: 18, note: "engaged window"}
- {id: C-11-a, req: SYS-11, scenario: SYS-T-07, key: SIG-04, check: sequence, values: ["true", "false"], note: "studio_run cruiseStatusMaxMs <= 300"}
- {id: C-14-a, req: SYS-14, scenario: SYS-T-07, key: SIG-09, check: rate, value: 5, note: "studio_run bridgeP95Ms <= 60, vcuReactionP95Ms <= 100, vcuFreezes == 0"}
- {id: C-14-c, req: SYS-14, scenario: SYS-T-07, key: SIG-01, check: rate, value: 10, note: "studio_run simSpeedMin >= 0.85"}
- {id: C-09-a, req: SYS-09, scenario: SYS-T-09, key: SIG-04, check: sequence, values: ["true", "false"], note: "autoverse-platform card still runs CC end to end"}
- {id: C-14-b, req: SYS-14, scenario: SYS-T-09, key: SIG-09, check: rate, value: 5}
- {id: C-14-d, req: SYS-14, scenario: SYS-T-09, key: SIG-01, check: rate, value: 10}
- {id: C-16-a, req: SYS-16, scenario: SYS-T-07, key: SIG-02, check: rate, value: 15, note: "20 ticks/s at simSpeedMin >= 0.85 gives 17 Hz or more"}
- {id: C-16-b, req: SYS-16, scenario: SYS-T-09, key: SIG-02, check: rate, value: 15}
- {id: C-17-a, req: SYS-17, scenario: SYS-T-02, key: SIG-06, check: rate, value: 5, note: "SOME/IP 0x0BB8 to Zenoh string"}
- {id: C-17-b, req: SYS-17, scenario: SYS-T-07, key: SIG-07, check: rate, value: 5, note: "studio_run bridgeP95Ms <= 60"}
- {id: C-18-a, req: SYS-18, scenario: SYS-T-07, key: SIG-09, check: max, op: ">", value: 0, note: "studio_run vcuReactionP95Ms <= 100"}
- {id: C-19-a, req: SYS-19, scenario: SYS-T-07, key: SIG-04, check: sequence, values: ["true", "false"]}
- {id: C-19-b, req: SYS-19, scenario: SYS-T-07, key: SIG-09, check: rate, value: 5, note: "studio_run vcuReactionP95Ms <= 100, vcuFreezes == 0"}
- {id: C-19-c, req: SYS-19, scenario: SYS-T-09, key: SIG-04, check: sequence, values: ["true", "false"]}
- {id: C-20-a, req: SYS-20, scenario: SYS-T-07, key: SIG-07, check: max, op: ">", value: 0, note: "cluster input; display checked in VAL.1"}
- {id: C-20-b, req: SYS-20, scenario: SYS-T-09, key: SIG-07, check: max, op: ">", value: 0}
- {id: C-22-a, req: SYS-22, scenario: SYS-T-10, key: SIG-04, check: reaches, value: "true", note: "CC engaged before the PVM stop; provider verdict: run ended within 13 s naming hpc readiness"}
```

### 13.1 VAL.1 demo script (PO)
1. In Studio, open the card "Autoverse with HPC" and start a run; wait until `hpc` is ready.
2. In the manual window, hold W to about 40 km/h, press C: the cluster shows the CC target.
3. Press X, then Z: the target rises and falls by 5 km/h and the vehicle follows.
4. Press C, then hold S: CC disengages and the vehicle brakes under driver control.
5. Stop the run; export the project; open the evidence (studio_run verdicts).

---

## 14. Assumptions, open points and TBDs

| ID | Item | Owner | Due | Status |
|---|---|---|---|---|
| OP-01 | Flow = company (one-ECU pilot, gates only, 120 M budget) | UC author | 2026-11-11 | accepted (autonomous) |
| OP-02 | Scope as §1.1 in / out | UC author | 2026-11-11 | accepted (autonomous) |
| OP-03 | Scenarios = existing Autoverse demo (engage, set/change target, track, brake/cancel disengages); `hpc` unavailable → no CC, VCU keeps driver control (corrected by OP-29) | UC author | 2026-11-11 | accepted (autonomous) |
| OP-04 | Operating conditions: §1.3 | UC author | 2026-11-11 | accepted (autonomous) |
| OP-05 | Signals unchanged: the 8 `score` interfaces, keys of `config.yaml vnext.routes`; no new signal or ID | UC author | 2026-11-11 | accepted (autonomous) |
| OP-06 | Timing: no worse than score-adas; studio_run criteria judge it (§7.1, SYS-04, SYS-14) | UC author | 2026-11-11 | accepted (autonomous) |
| OP-07 | HMI unchanged: cluster shows CC target and status as today | UC author | 2026-11-11 | accepted (autonomous) |
| OP-08 | Arbitration unchanged in the VCU; `hpc` = only CC provider in a run (the new card does not start score-adas) | UC author | 2026-11-11 | accepted (autonomous) |
| OP-09 | Diagnostics: no new DTC; health = QNX VM booted, PVM processes alive, readiness probe for Studio (SYS-05) | UC author | 2026-11-11 | accepted (autonomous) |
| OP-10 | Modes: `hpc` on when the card's run starts it; QNX SDP or licence missing → enrolment refused with a clear message, no fallback to score-adas (SYS-12) | UC author | 2026-11-11 | accepted (autonomous) |
| OP-11 | Safety/security: QM; no TARA in PoC | UC author | 2026-11-11 | accepted (autonomous) |
| OP-12 | Verification: unit + integration in the harness, then a Studio run of the new card judged by studio_run | UC author | 2026-11-11 | accepted (autonomous) |
| OP-13 | Sources: PO request, PO's reference folders (distil-only, never named as a dependency), S-CORE upstream, QNX SDP 8.0 docs | UC author | 2026-11-11 | accepted (autonomous) |
| OP-14 | CC output key = `adas/cruise_control/thruttle_req` (Studio route `cruise-throttle`, bridge-e2e route); catalog's `adas/cruise_control/throttle_req` is not used | UC author | 2026-11-11 | accepted (autonomous) |
| OP-15 | SIG-08 producer and IDs: superseded by OP-20 | UC author | 2026-11-11 | accepted (autonomous) |
| OP-16 | Author values (KB): `hpc` readiness ≤ 120 s; CC cycle 50 ms, 100 ms worst case (SYS-04); back-to-back tolerance 0.05 / 50 ms; criteria rates 5 Hz (`vcu_throttle_cmd`), 10 Hz (`sim_clock_sts`) as proxies; checked on the first golden trace | UC author | 2026-11-11 | accepted (autonomous) |
| OP-17 | `sim_clock_sts` unit: catalog says ms (XDL `controller-clock-milliseconds`), the Studio control names it seconds; SYS.3 confirms the bridge conversion (unchanged 1:1) | system architect | 2026-11-11 | accepted (autonomous) |
| OP-18 | 20-tick fix packaging: superseded by OP-22 | UC author | 2026-11-11 | accepted (autonomous) |
| OP-19 | STK-11, STK-12 (catalogue entry `hpc`, score-adas obsolete replaced_by hpc, knowledge harvest qnx-score) are factory delivery items, not `hpc` behaviour: traced to SYS-08, delivery check in SYS-T-04 (A5 r1 #12) | UC author | 2026-11-11 | accepted (autonomous) |
| OP-20 | Studio's pinned `bridge-e2e` (checked 2026-11-11) routes SIG-05 on 0x1234 / 30504 and SIG-08 on 0x0BB8 / 30602 (uint8); catalog (user's stack): 63272, 0x0BB9 / 63370; §4 uses the Studio IDs (supersedes OP-15). `hpc` = 1:1 port of score-adas (cc_s-core 320508a): no SIG-05 consumed, no SIG-08 computed or offered; XDL `controller-radar-distance` / `controller-obstacle-level` declared, not driven; obstacle level comes with the radar-fusion CR (SYS-02, SYS-03, SYS-20; no §13 SIG-08 criterion) | conductor | 2026-11-11 | accepted (autonomous) |
| OP-21 | ECU catalogue entry `hpc` (config.yaml `liverun.ecu_runtime`, status new): containers [hpc-qnx-runner], stack "QNX 8.0 + QNX Hypervisor · S-CORE", role "HPC: S-CORE ADAS apps (cruise control; AEB / radar fusion later) on the QNX Hypervisor PVM", teams platform [SCORE-COM, XV-HPC], app [sw-app-adas]. SCORE-COM's package is in adas_s-core (`score_communication`, `score_someip_gateway`) | conductor | 2026-11-11 | accepted (autonomous) |
| OP-22 | Runtime fix 4 (20-tick loop) patches `bridges/carla/examples/virtual_vehicle.py` of the Studio-pinned autoverse (repo bridges/carla): SYS-16 on `carla-sim`, team sw-app-vehicle-motion; fixes 1–3: XV-STUDIO in xverse-studio; both on factory `nivi/*` branches, never user checkouts | conductor | 2026-11-11 | accepted (autonomous) |
| OP-23 | Unchanged `vcu`, `carla-sim`, `aaos-cluster`, `xcom-gateway`: covered by SYS-17 / SYS-18, SYS-T-07 / SYS-T-09; no regression SYS or package per ECU; `vcu`, `aaos-cluster`: see OP-24 | conductor | 2026-11-11 | accepted (autonomous) |
| OP-24 | `vcu`, `aaos-cluster` (CHK-03/04): one boundary SYS each ("continues to consume / produce … unchanged", SYS-19, SYS-20), verified by SYS-T-07 / SYS-T-09 only; §3 / §11: verification only, no team, work package or code. factory tool change in the run rejected | conductor | 2026-11-11 | accepted (autonomous) |
| OP-25 | SYS-21 conflict window 5 s (A4f #1, author value) | UC author | 2026-11-11 | accepted (autonomous) |
| OP-26 | CPU / memory limits of the `hpc` runner (SYS-11, A4f #9): values from the first bench, recorded in the enrolment; verdicts `simSpeedMin`, `bridgeP95Ms`, `vcuReactionP95Ms` are the gate | UC author | first bench | accepted (autonomous) |
| OP-27 | Rules for later CRs, not built now (A4f #3, #5, #7, #10): the AEB / radar-fusion CR on `hpc` states its SOME/IP IDs; arbitration AEB brake > driver pedal > CC, CC cancelled and `thruttle_req` ignored by `vcu` during an AEB intervention; cluster shows AEB warning > radar level > CC target; REQ-001 AEB retested at 20 ticks before adopting fix 4; runtime fixes offered to the teammate only on the PO's word | conductor | AEB / radar-fusion CR | accepted (autonomous) |
| OP-28 | SIG-03 range -20 … 20 km/h: the driver window (Studio `controls.py:88`, manual-control script) sends only -5 / +5 per press, never 0; the only 0 is the bridge reset after 100 ms (OP-31); catalog 0 … 20 excludes Z (deviation, as OP-20) | UC author | 2026-11-11 | accepted (autonomous) |
| OP-29 | A5 r1 #1, #3, #4 (b): VCU holds the last `thruttle_req`, so Studio ends the run on `hpc` readiness timeout (120 s) or loss (5 s, SYS-22); values OP-30; corrects OP-03 | conductor (autonomous policy) | H1 | accepted (autonomous): run end, not a VCU timeout; VCU unchanged (regression only) |
| OP-30 | §7.5 `HEALTHCHECK` (A5 r2 #1, r3 #1, #2): values in §7.5 (SD cycle ≤ 1000 ms, offer 2.5 s → unhealthy ≤ 7.5 s); 8 s / 13 s hold | conductor (autonomous policy) | 2026-11-11 | accepted (autonomous): 1 s cycle tolerates one lost SD offer; no interface or ID change |
| OP-31 | A6s #1: deviation from the 1:1 port: `hpc` applies each SIG-03 event once (cc_s-core 320508a re-applies the delta on each input sample until the bridge's 0 reset 100 ms later: one +5 press > +5); score-adas unchanged; PR for score-adas after H2 | PO | 2026-11-11 | accepted (PO, 2026-11-11) |
| OP-32 | A6s #3, #4: SIG-06 value in m/s2, wire unit unchanged; SIG-09 = existing VCU mapping (§4) | UC author | 2026-11-11 | accepted (autonomous) |

---

## 15. Traceability summary
<!-- GENERATED by the ASPICE auditor; do not edit. -->

| STK | SYS | ECU section | SWR | Test | Coverage |
|---|---|---|---|---|---|

---

## Appendix A — Classification legend
<!-- GENERATED from the constitution legend. -->

## Appendix B — OEM requirement acceptance (A2i)
| OEM requirement | Status | Comment | Mapped to |
|---|---|---|---|
| — | N/A | no OEM requirements; PO request only | — |

## Appendix C — Feature-interaction analysis (A4f)
Source: `03-system-architecture/A4f-proposals.md`, decisions `A4f-decisions.md` (recommended option each, 2026-11-11).

| # | Conflict | With deployed feature | Decision | Owner | Resulting requirement |
|---|---|---|---|---|---|
| 1 | Two 0x0BB8 offers (CC events 30600 / 30601) | score-adas (172.31.42.3), user's stack | card start refused while a foreign 0x0BB8 offer is seen; no auto-stop | XV-STUDIO | SYS-21, SYS-11 |
| 2 | Radar fusion (CAPI / QNX twin, Pi 172.31.42.22) on the shared router; second `bridge-e2e` | radar fusion 0x0BB9 / 63370 | covered by the #1 refusal: one bridge, no radar ECU, no Pi on the net | XV-STUDIO | SYS-21 |
| 3 | Studio vs catalog SOME/IP IDs of SIG-05 / SIG-08 | user's bridge (63272, 0x0BB9 / 63370) | Studio IDs stay in the card, pinned image; ID set chosen at the AEB / radar-fusion CR | XV-STUDIO / CR | SYS-17, §10.1 note, OP-27 |
| 4 | Two keys on 0x0BB8 / 30601 (`thruttle_req`, `throttle_req`) | score-adas key on the user's stack | `hpc` writes only `thruttle_req`; harvest registers `hpc` as its provider | SCORE-COM | SYS-02 |
| 5 | Throttle / brake arbitration | REQ-001 AEB (brake = max(pedal, AEB)) | VCU sole writer; for the AEB CR: AEB > pedal > CC | vcu / CR | SYS-19, OP-27 |
| 6 | AEB absent on the hpc card | REQ-001 AEB on score-adas | accepted; card description says so; "autoverse-platform" stays the AEB regression card | XV-STUDIO | SYS-09 |
| 7 | Runtime fixes 1–4 change every card and the AEB sample rate | "autoverse-platform", REQ-001 AEB | only on factory `nivi/*` branches; "autoverse-platform" byte-identical; AEB retested at 20 ticks before adopting fix 4 | XV-STUDIO, sw-app-vehicle-motion | SYS-14, SYS-16, OP-27 |
| 8 | Clock unit s vs ms on the XDL route | `vehicle-clock-seconds` route | no unit change: `hpc` reads bridge float32 ms; confirm on the first golden trace | SCORE-COM | SYS-02, OP-17 |
| 9 | Nested QEMU/KVM VM competes with CARLA for CPU / RAM | CARLA, Studio, VCU, cuttlefish | fixed runner limits from the first bench; studio_run verdicts are the gate | XV-STUDIO | SYS-11, OP-26 |
| 10 | Cluster warning slot priority | AEB warning (REQ-001), radar level | no change now; for CRs: AEB warning > radar level > CC target | aaos-cluster / CR | SYS-20, OP-27 |
| 11 | Single `bridge-e2e` for all ECUs | REQ-001 AEB routes 0x0BBB / 0x0BBC | AEB routes stay off the card's pinned image | XV-STUDIO | SYS-17, SYS-21 |

Regression scope: REQ-001 AEB on "autoverse-platform" with fixes 1–4 (SYS-T-09 plus the AEB sample-rate tests), S-CORE CC on score-adas, `vcu` arbitration, cluster CC target, `bridge-e2e` routes, CARLA rate; radar fusion only as a "not running" check (SYS-21).

## Appendix D — Threat analysis (TARA) summary (A4s)
Future work: A4s is not run in the PoC.
