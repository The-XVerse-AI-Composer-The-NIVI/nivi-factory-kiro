# UC-900 — Sample

| Document control | |
|---|---|
| UC ID | UC-900 |
| Version | 0.1 |
| Status | draft |

## 3. ECUs involved

| ECU | Role in this UC | New / modified / existing | Stack | HW / vECU / VM | Platform teams (sub-ARTs) |
|---|---|---|---|---|---|
| `aeb-ecu` | decides | new | S-CORE | vECU | SCORE-COM |
| `cluster` | shows | existing | Android | vECU | NA |
| `xcom-gateway` | routes | modified | Zenoh + bridges | container | XV-XCOM |

## 4. Signals involved

#### SIG-01 — `aeb_warning`
| Attribute | Value |
|---|---|
| Producer | `aeb-ecu` |
| Consumers | `cluster` |
| Type / unit | uint8 / level |
| Range / resolution | 0 … 3 / 1 |
| Cycle / event | on change |
| Default / invalid | 0 / 255 |
| Timeout behaviour | after 3 missed cycles → invalid |
| ASIL / cyber | QM / not CS-relevant |
| Zenoh key | `adas/aeb/warning_level` |
| SOME/IP | service 0x0BBA, event group 1, event 0xF790 |
| CAN | — |

#### SIG-02 — `aeb_status`
| Attribute | Value |
|---|---|
| Producer | `aeb-ecu` |
| Consumers | `cluster` |
| Type / unit | uint8 enum / — |
| Range / resolution | 0 OFF, 1 STANDBY, 3 WARNING, 5 BRAKE_FULL |
| Cycle / event | cyclic 50 ms |
| Default / invalid | 0 / > 5 |
| Timeout behaviour | 500 ms → unavailable |
| ASIL / cyber | QM / not CS-relevant |
| Zenoh key | `adas/aeb/status` |
| SOME/IP | service 0x0BBB, event group 1, event 30800 |
| CAN | — |

#### SIG-03 — `near_vehicle_distance`
| Attribute | Value |
|---|---|
| Producer | `carla-sim` |
| Consumers | `aeb-ecu` |
| Type / unit | float / m |
| Range / resolution | -1 (no target), 0 … 120 / 0.1 |
| Cycle / event | cyclic 50 ms |
| Zenoh key | `adas/radar_sensor/near_vehicle_distance` |

#### SIG-04 — `velocity_status`
| Attribute | Value |
|---|---|
| Producer | `carla-sim` |
| Consumers | `aeb-ecu` |
| Type / unit | float / km/h |
| Range / resolution | 0 … 250 / 0.1 |
| Zenoh key | `vehicle/status/velocity_status` |

#### SIG-05 — `brake_cmd`
| Attribute | Value |
|---|---|
| Producer | `aeb-ecu` |
| Consumers | `vcu` |
| Type / unit | float / — |
| Range / resolution | 0 … 1 / 0.01 |
| Zenoh key | `vcu/control/brake_cmd` |

## 6. Functional requirements

### 6.1 `aeb-ecu`

#### SYS-01 — Publish AEB warning
| Attribute | Value |
|---|---|
| ECU | `aeb-ecu` |
| Function | F-01 |
| Type | functional |
| ASIL / cyber | QM / not CS-relevant |
| Source | STK-01 |
| Verification | level shown on cluster · T · SYS.5 |
| Release | PI-01 |
| Status | draft |

**Requirement:** When the time to collision drops below 2.5 s, the aeb-ecu shall publish `aeb_warning` = 2 within 10 ms.
**Rationale:** UC §7.1 budget.

#### SYS-02 — Bad one
| Attribute | Value |
|---|---|
| ECU | `cluster` |
| Function | F1 |
| Type | functional |
| ASIL / cyber | QM |
| Source | STK-01 |
| Verification | looks ok |
| Release | PI-01 |
| Status | draft |

**Requirement:** The system should react fast and/or show the warning within 100.

### 6.2 `cluster`

## 10. Gateway (X-COM) requirements

### 10.1 Routing table
| Signal | Source ECU | Source protocol / ID | Destination ECU | Destination protocol / ID | Conversion | Rate / QoS | Bridge instance |
|---|---|---|---|---|---|---|---|
| SIG-01 | `aeb-ecu` | SOME/IP | `cluster` | Zenoh | uint8→string | event | `bridge-e2e` |

## 13. Verification and validation plan

CARLA scenarios:
- **S1:** stationary vehicle 80 m ahead, ego 50 km/h.
- **S1b:** S1 at 30 km/h.

| Requirement | Level | Method | CARLA scenario / parameters | Pass criterion |
|---|---|---|---|---|
| SYS-01 | SYS.5 | T | S1 | level 2 shown, status WARNING then BRAKE_FULL |

```yaml
# nivi-criteria
- {id: C-01-seq, req: SYS-01, scenario: S1, key: adas/aeb/status, check: sequence, values: [WARNING, BRAKE_FULL], within_s: 10}
- {id: C-01-lvl, req: SYS-01, scenario: S1, key: SIG-01, check: max, op: ">=", value: 2}
- {id: C-01-b, req: SYS-01, scenario: S1b, key: aeb_status, check: never, value: BRAKE_FULL}
```
