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
| Requirement | Level | Method | CARLA scenario / parameters | Pass criterion |
|---|---|---|---|---|
| SYS-01 | SYS.5 | T | Town10 | level 2 shown |
