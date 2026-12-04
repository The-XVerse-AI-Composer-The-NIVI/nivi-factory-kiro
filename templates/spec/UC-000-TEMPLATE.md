<!--
  NIVI Factory: Use Case (UC) specification template, v0.6 (2026-10-29).
  This Markdown file is the SOURCE. YAML, Excel and ReqIF are generated from it; never edit those by hand.
  Copy to specs/NNN-<feature>/UC-NNN-<feature>.md and replace every <…> placeholder.
  Requirement and signal blocks have a fixed format (design §17.2): the linter (A3q) rejects malformed blocks.
  Delete these comments in the real document; keep the headings and their numbering.
-->

# UC-<NNN> — <Feature name>

| Document control | |
|---|---|
| UC ID | UC-<NNN> |
| Title | <Feature name> |
| Version | 0.1 |
| Status | draft <!-- draft · in review · approved --> |
| SYS profile | thin <!-- vehicle / ECU-boundary behaviour only: ≤ 8 SYS per ECU, ≤ 30 in all, ≤ 15 §13 scenarios; the detail goes to the team SWRs (uc_tools.py check CHK-22..26) --> |
| Owner | <PO name / role> |
| Approvers | <PO>, <system architect> |
| Baseline | — <!-- BL-REQ-UC-<NNN>-v1.0 after H1 --> |
| Constitution | `.specify/memory/constitution.md` v<x.y> |

---

## 1. Introduction

### 1.1 Purpose and scope
<What the feature does and why.>

| In scope | Out of scope |
|---|---|
| <…> | <…> |

### 1.2 Use-case description
- **Actors:** <driver, ECUs, backend…>
- **Preconditions:** <…>
- **Main flow:**
  1. <…>
- **Alternative flows:** <…>
- **Exception flows:** <…>

### 1.3 Operating conditions
<Speed range, weather, road type, CARLA town / scenario family.>

### 1.4 Stakeholders

| Stakeholder | Interest |
|---|---|
| <…> | <…> |

### 1.5 Abbreviations

| Term | Meaning |
|---|---|
| <…> | <…> |

---

## 2. Revision notes

| Version | Date | Author | Change summary | CR ID | Affected requirements |
|---|---|---|---|---|---|
| 0.1 | <YYYY-MM-DD> | <agent / person> | Initial draft | — | — |

---

## 3. ECUs involved

| ECU | Role in this UC | New / modified / existing | Stack | HW / vECU / VM | Teams on this ECU (app and platform) |
|---|---|---|---|---|---|
| `<ecu-id>` | <…> | new | <S-CORE · Adaptive AUTOSAR/CAPI · RTOS · Zenoh-native · QNX> | <board / container / HPC GVM> | <SCORE-COM, XV-HPC, …> |
| `xcom-gateway` | Routes all cross-ECU signals | modified | Zenoh + bridges (C++17) | container | XV-XCOM |

<!-- Existing ECUs touched only for regression are listed with "existing". -->

---

## 4. Signals involved

<!-- One block per signal. This section + §10 generate interface-contract.yaml. -->

#### SIG-<nn> — `<signal_name>`
| Attribute | Value |
|---|---|
| Producer | `<ecu-id>` |
| Consumers | `<ecu-id>`, `<ecu-id>` |
| Type / unit | <float32 / m/s> |
| Range / resolution | <0 … 100 / 0.01> |
| Cycle / event | <cyclic 20 ms · on change> |
| Default / invalid | <0 / 0xFFFF> |
| Timeout behaviour | <after 3 missed cycles → invalid, DTC-xx> |
| ASIL / cyber | <QM / CS-relevant> |
| Zenoh key | `<xverse/…>` |
| SOME/IP | <service 0x…, event group 0x…, event 0x…> or — |
| CAN | <ID 0x…, DLC, start bit, length, factor/offset> or — |

---

## 5. Functional diagram

### 5.1 Block diagram
<!-- Generated from §3 + §4 where possible; edit the source in 03-system-architecture/diagrams/. -->

```mermaid
flowchart LR
  A[<ecu-a>] -- SIG-01 signal_name --> X((xcom-gateway))
  X -- SIG-01 --> B[<ecu-b>]
```

### 5.2 Sequence per scenario

```mermaid
sequenceDiagram
  participant A as <ecu-a>
  participant X as xcom-gateway
  participant B as <ecu-b>
  A->>X: SIG-01 (Zenoh)
  X->>B: SIG-01 (SOME/IP)
```

---

## 6. Functional requirements

<!-- One subsection per ECU, no multi-ECU tag. A function spanning ECUs = one requirement per ECU
     + a §10 gateway requirement for each crossing signal, all with the same function ID F-nn.
     Use EARS: "When <trigger>, the <ECU> shall …" / "If <fault>, then the <ECU> shall …" / "While <state>, …".
     THIN: only what is visible at the ECU boundary (signal values and timing on the network, driver-visible states,
     failure reactions, diagnostics others read). How the ECU does it (algorithms, internal states, per-input
     tables, files, threads) is the team's SWR, derived at SWE.1. Aim for 3-8 SYS per ECU. -->

### 6.1 `<ecu-id>`

#### SYS-<nn> — <Short title>
| Attribute | Value |
|---|---|
| ECU | `<ecu-id>` |
| Function | F-<nn> |
| Type | <functional · timing · interface · safety · security · diagnostic · constraint> |
| ASIL / cyber | <QM / not CS-relevant> |
| Source | <STK-xx · OEM doc + chapter · regulation> |
| Verification | <criterion> · <T/A/I/D> · <SYS.4 / SYS.5> |
| Release | <PI-xx> |
| Status | draft |

**Requirement:** When <trigger>, the <ecu-id> shall <response> within <t> ms.
**Rationale:** <why; reference to §7.1 budget or source>

### 6.2 `<ecu-id>`

<!-- repeat blocks -->

---

## 7. Non-functional requirements

### 7.1 Timing
| Chain | Hop | Budget | Measured at |
|---|---|---|---|
| <F-nn end to end> | <ecu-a → xcom-gateway> | <x ms> | <SYS.4 trace point> |
| | **Total** | **<≤ y ms>** | |

### 7.2 Functional safety
<!-- Safety engineer is future work: ASIL is an attribute only; no safety case yet. -->
<Safety goals if known, safe states, fault-tolerant time interval, degradation.>

### 7.3 Cybersecurity
<!-- Cybersecurity engineer (TARA, ISO/SAE 21434) is future work in the PoC. -->
Future work: no TARA in the PoC. Basic constraints only (no secrets in code or config, inputs range-checked), as SYS blocks of type `security` if the request needs them.

### 7.4 Performance and resources
<CPU, memory, bus load, Zenoh / SOME/IP bandwidth per ECU.>

### 7.5 Availability and startup
<Startup time, availability targets.>

---

## 8. Diagnostics

| ECU | Monitored fault | DTC | Fault reaction | SOVD / UDS service | Freeze frame | Fault-injection hook |
|---|---|---|---|---|---|---|
| `<ecu-id>` | <…> | <0x…> | <…> | <…> | <…> | <ctl.sh key / Zenoh key> |

<!-- Diagnostic requirements are written as requirement blocks in §6 of the owning ECU (Type = diagnostic). -->

---

## 9. References

| ID | Document | Version / chapter | URL or path |
|---|---|---|---|
| REF-01 | <OEM spec> | <…> | <…> |
| REF-02 | ISO/SAE 21434 | 2021 | — |
| REF-03 | <S-CORE doc> | — | <score-kb url> |
| REF-04 | X-Verse guide | — | `~/xverse-factory/knowledge/guides/…` |

---

## 10. Gateway (X-COM) requirements

### 10.1 Routing table
| Signal | Source ECU | Source protocol / ID | Destination ECU | Destination protocol / ID | Conversion | Rate / QoS | Bridge instance |
|---|---|---|---|---|---|---|---|
| SIG-<nn> | `<ecu-a>` | Zenoh `<key>` | `<ecu-b>` | SOME/IP <svc/eg/ev> | <type, endianness, scaling> | <20 ms, reliable> | `bridge-e2e` |

### 10.2 Gateway requirements

<!-- THIN: one requirement per bridge instance that names its §10.1 rows, not one per route. -->

#### SYS-<nn> — `<bridge instance>` routes the §10.1 signals between `<ecu-a>` and `<ecu-b>`
| Attribute | Value |
|---|---|
| ECU | `xcom-gateway` |
| Function | F-<nn> |
| Type | interface |
| ASIL / cyber | <QM / CS-relevant> |
| Source | §4 SIG-<nn> |
| Verification | <criterion> · T · SYS.4 |
| Release | <PI-xx> |
| Status | draft |

**Requirement:** When a §10.1 signal of `<bridge instance>` (`<signal_a>`, `<signal_b>`) is received on its source, the xcom-gateway shall forward it to its destination within <t> ms, converted as defined in §10.1.
**Rationale:** <…>

---

## 11. System architecture

### 11.1 Deployment view
| ECU | Runs on | OS / hypervisor partition | Container / image |
|---|---|---|---|
| `<ecu-id>` | <board / host> | <QNX GVM · Linux · RTOS> | `xverse-tryout/<feature>/<name>` |

### 11.2 Network topology

```mermaid
flowchart LR
  subgraph Zenoh backbone
    X((xcom-gateway))
  end
  A[<ecu-a>] ---|Zenoh| X
  X ---|SOME/IP 192.168.x.x| B[<ecu-b>]
  X ---|CAN vcan0| C[<mcu>]
```

### 11.3 Software stack per ECU
| ECU | Layer | Technology | Responsible team |
|---|---|---|---|
| `<ecu-id>` | Application | <…> | <app team sw-app-…> |
| | Middleware | <S-CORE mw::com, lifecycle…> | <SCORE-COM, SCORE-LCM> |
| | OS / hypervisor | <QNX GVM> | XV-HPC |

### 11.4 Component view
| ECU | System element | SW / HW | Interfaces (§4 IDs) | Realises (§6 IDs) |
|---|---|---|---|---|
| `<ecu-id>` | <component> | SW | SIG-<nn> | SYS-<nn> |

### 11.5 Dynamic view
<Startup sequence, fault-reaction and degradation sequences (Mermaid sequence diagrams).>

### 11.6 Architecture decisions
| ADR | Decision | Alternatives | Rationale |
|---|---|---|---|
| ADR-01 | <…> | <…> | <…> |

### 11.7 XDL realization (X-Verse vNext)
<How each touched element appears in XDL (skill `xdl-studio` §3). Base project: `studio-xdl` (Autoverse with X-Verse platform). Omit rows for elements the UC does not touch.>

| Element | XDL kind | Interfaces (§4 SIG ↔ XDL id) | Target (targetClass) | Realization | Artifact | XDL change |
|---|---|---|---|---|---|---|
| `<element>` | <Component · Device> | SIG-<nn> ↔ `<interface-id>` | `<target-id>` (<container · virtual-machine · physical>) | <virtual · physical · simulated> | <image / build, revision> | <none · new deployment `<name>` · new interface · new component> |

---

## 12. Operating modes and lifecycle
| Mode | Feature behaviour | Entry condition | Exit condition |
|---|---|---|---|
| <off / standby / active / degraded> | <…> | <…> | <…> |

---

## 13. Verification and validation plan
<!-- THIN: one row per scenario (≤ 15), each covering every SYS it checks; every SYS appears in at least one row.
     SYS.4 = isolated bench (no CARLA); SYS.5 = X-Verse runtime with CARLA. Prefer SYS.4 where a replay can drive it. -->
| Test | Requirements covered | Level | Method | Scenario / parameters | Pass criteria |
|---|---|---|---|---|---|
| SYS-T-01 | SYS-<nn>, SYS-<nn>, SYS-<nn> | SYS.4 | T | <replay: obstacle 80 m, ego 50 km/h> | <WARNING at TTC ≤ 2.6 s; brake request within 30 ms of BRAKE; …> |
| SYS-T-02 | SYS-<nn> | SYS.5 | T | <CARLA Town10, 50 km/h, stationary car at 80 m> | <stops ≥ 1 m before the obstacle> |

<!-- v0.19 EXECUTABLE PASS CRITERIA (criteria.py; uc_tools.py check runs its lint CRT-*): every SYS of a T row above
     gets at least one machine-checkable criterion over a §4 signal. The same block is the judge of the offline trace
     replays, the team bench tests and the B14 live run. Keys: §4 Zenoh key, SIG-ID or signal name (never invented);
     enum values by name. check: reaches | never | sequence | max | min | all | rate (+ op, tol, within_s, ignore,
     values, marks). scenario: the SYS-T row ID (or an S-ID listed in this section). -->
```yaml
# nivi-criteria
- {id: C-<nn>-a, req: SYS-<nn>, scenario: SYS-T-01, key: <zenoh/key/of/SIG>, check: sequence, values: [<STATE_A>, <STATE_B>], within_s: <s>}
- {id: C-<nn>-b, req: SYS-<nn>, scenario: SYS-T-02, key: <SIG-nn>, check: min, op: ">=", value: <number>}
```

### 13.1 VAL.1 demo script (PO)
1. <…>

---

## 14. Assumptions, open points and TBDs
<!-- Must be empty or explicitly accepted before H1. -->

| ID | Item | Owner | Due | Status |
|---|---|---|---|---|
| OP-01 | <…> | <…> | <YYYY-MM-DD> | open |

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
| <OEM-ID> | <accepted · accepted with comment · not accepted · N/A · clarification> | <…> | SYS-<nn> |

## Appendix C — Feature-interaction analysis (A4f)
| Conflict | With deployed feature | Decision | Owner | Resulting requirement |
|---|---|---|---|---|
| <…> | <…> | <…> | <…> | SYS-<nn> |

## Appendix D — Threat analysis (TARA) summary (A4s)
Future work: A4s is not run in the PoC.
