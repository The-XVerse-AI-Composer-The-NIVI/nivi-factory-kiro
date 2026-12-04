# UC-902 — Cruise control on QNX Hypervisor (vNext sample)

| Document control | |
|---|---|
| UC ID | UC-902 |
| Version | 0.2 |
| Status | draft |

## 3. ECUs involved

| ECU | Role in this UC | New / modified / existing | Stack | HW / vECU / VM | Platform teams (sub-ARTs) |
|---|---|---|---|---|---|
| `score-adas` | cruise controller | modified | S-CORE | QNX PVM in QEMU | SCORE-COM |

## 4. Signals involved

#### SIG-01 — `ego_velocity_sts`
| Attribute | Value |
|---|---|
| Producer | `carla-sim` |
| Consumers | `score-adas` |
| Type / unit | float / km/h |
| Range / resolution | 0 … 250 / 0.1 |
| Zenoh key | `vehicle/status/velocity_status` |

#### SIG-02 — `adas_cc_target_speed_sts`
| Attribute | Value |
|---|---|
| Producer | `score-adas` |
| Consumers | `aaos-cluster` |
| Type / unit | float / km/h |
| Range / resolution | 0 … 180 / 1 |
| Zenoh key | `adas/cruise_control/target_speed` |

#### SIG-03 — `aeb_status`
| Attribute | Value |
|---|---|
| Producer | `score-adas` |
| Consumers | `aaos-cluster` |
| Type / unit | uint8 enum / — |
| Range / resolution | 0 OFF, 1 STANDBY |
| Zenoh key | `adas/aeb/status` |

## 6. Functional requirements

### 6.1 `score-adas`

#### SYS-01 — Hold the target speed
| Attribute | Value |
|---|---|
| ECU | `score-adas` |
| Function | F-01 |
| Type | functional |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-01 |
| Verification | speed within 2 km/h of target · T · SYS.5 |
| Release | PI-01 |
| Status | draft |

**Requirement:** While cruise control is engaged, the score-adas shall keep `ego_velocity_sts` within 2 km/h of `adas_cc_target_speed_sts`.
**Rationale:** 1:1 port of the Linux controller.

## 11. System architecture

### 11.7 XDL realization (X-Verse vNext)
| Element | XDL kind | Interfaces (§4 SIG ↔ XDL id) | Target (targetClass) | Realization | Artifact | XDL change |
|---|---|---|---|---|---|---|
| `score` | Component | SIG-02 ↔ `controller-target-output` | `score-qnx-target` (virtual-machine) | virtual | qnx-score-cc image v0.1.0 sha256:1f0b7c2e4d5a6b8c9d0e1f2a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e | new deployment `local-autoverse-score-qnx` |

## 13. Verification and validation plan

| Test | Requirements covered | Level | Method | Scenario / parameters | Pass criteria |
|---|---|---|---|---|---|
| SYS-T-01 | SYS-01 | SYS.5 | T | Town10, cruise at 50 km/h | speed within 2 km/h of target |

```yaml
# nivi-criteria
- {id: C-01-tgt, req: SYS-01, scenario: SYS-T-01, key: adas/cruise_control/target_speed, check: reaches, value: 50, tol: 1, within_s: 20}
- {id: C-01-v, req: SYS-01, scenario: SYS-T-01, key: SIG-01, check: min, op: ">=", value: 48}
- {id: C-01-aeb, req: SYS-01, scenario: SYS-T-01, key: aeb_status, check: never, value: "OFF"}
```
