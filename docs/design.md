---
okf: "1.0"
id: local/xverse-factory-agents-and-steps
title: X-Verse factory — agents and steps (proposal for review, v0.2)
source: local
source_type: design
url: file://~/XVERSE-FACTORY-AGENTS-AND-STEPS.md
retrieved: "2026-10-29"
tags: [x-verse, fabro, speckit, aspice, agents, golden-rule, aeb, safe, art, traceability]
status: DRAFT v0.2 — for review; nothing is built yet unless marked "exists"
---

# The NIVI Factory: agents and steps (v0.3)

> **NIVI, not IVI.** The IVI domain is lost to competitors. The factory bets on everything that feeds the IVI: QNX + Eclipse S-CORE open middleware on RTOS-class ECUs, the hypervisor/core platform and X-COM. Main layer: the platform; the application layer only consumes and demonstrates it.

v0.2 adds your OEM rules:
- every requirement allocated to one ECU; every software requirement to one component and one responsible team (v0.19.23);
- a system requirement that needs several teams split into one derived requirement per team;
- an architect + independent reviewer loop (go or return);
- an SYS.3-vs-SYS.2 review and an end-of-Phase-A readiness review;
- a stack interview per ECU (S-CORE → `score-kb`);
- an ASPICE auditor agent that keeps a bidirectional trace matrix in Excel.

Running example: the AEB pilot.

## 0. Ground rules in every step

| Rule | How it is enforced |
|---|---|
| **Golden rule:** deployed use case untouched | Local `tryout/<feature>` branches cut from `dev/sdv-hackathon-2026` in every affected repo. No push, merge or image publishing until you say so. Golden-rule guard before and after every run |
| Separation of duties | The author agent is never its own reviewer. Test designer ≠ implementer. Reviewer and auditor are read-only |
| Machine verdict per step | Fabro `goal_gate` / `retry_target`; capped loops (`max_visits`) |
| No test weakening | Fixers cannot touch protected test/check paths (guard diff) |
| Grounded | Agents query `xverse-kb` (always) and `score-kb` (when the ECU stack is S-CORE), and cite `path:` / `url` |
| Subscription only | Agent stages run Claude Code via ACP (`fabro-claude-acp`) |
| Fresh context | One stage = one new agent session; inputs come from files |

## 1. Requirement classification (OEM / SAFe scheme)

> **Classification (PO, 2026-11-10, v0.19.23), as between an OEM and a supplier.** A system requirement (UC, Phase A) carries **only its ECU**. A software requirement (TRS, Phase B) carries its **ECU**, its **Component** (SWE.2) and its **Responsible team**. The **Layer** (Application / Platform) follows from the team. History: ART · feature domain · sub-ART were renamed IT · ITD · SIT; the ITD was removed in v0.19.22, IT and SIT on system requirements in v0.19.23. Old documents still parse (lint warning CLS-14).

| Attribute | On | Values |
|---|---|---|
| **ECU** (Allocated to) | SYS and SWR | The ECU (or vECU / HPC VM) the requirement is meant for, e.g. `aeb-ecu`, `adas-score`, `cluster`, `hpc-gvm-ivi`, and `xcom-gateway` for X-COM. **There is no multi-ECU tag** (lint CLS-13): a function spanning ECUs is written as one requirement per ECU plus the gateway requirement, linked by a shared function ID `F-nn` |
| **Component** | SWR | The part of the ECU's software the requirement changes, from `swe2-architecture.md` (e.g. `S-CORE persistency (KVS)`, `AEB app`) |
| **Responsible team** | SWR | Exactly **one** team of that ECU's stack (UC §11.3; checked in B2): an app team (`sw-app-…`, §1.1) or a platform team (§1.2). Never `NA` (CLS-11) |
| *Layer* | derived | Application (app team) or Platform (platform team); never written |

A system requirement that needs several teams (e.g. restore a setting after a restart: SCORE-LCM, SCORE-PER and the app team) is **allocated by the SW architect to each team**; each derives its own SWR with that parent and its share of the time budget, and the reviewer checks that the parts cover the parent.

The same team code can exist in several ECUs (e.g. `SCORE-COM` on `aeb-ecu` and on `adas-score`); each ECU × team is its own work package and AI crew. **Every ECU has its own platform**: the teams of its stack (an S-CORE ECU has SCORE-COM, SCORE-LCM, …; `xcom-gateway` has XV-XCOM (bridges, Zenoh router and their security hardening) and the host team XV-HPC; it runs no S-CORE, so no SCORE-* team; a Linux Zenoh client ECU has XV-XCOM for the client; an Android Automotive ECU has XV-AAOS; an AUTOSAR Adaptive ECU has the AP-* teams; the simulator has XV-SIM; an MCU has XV-MCU). Key of a work package: `<ecu>/<team>`, e.g. `aeb-ecu/SCORE-COM` (before v0.19.22: `<ecu>/<IT>/<ITD>/<SIT>`).

**ECU catalogue (v0.19.25):** the teams an ECU may have are written once in `config.yaml liverun.ecu_runtime.<ecu>.teams` (platform + app): the minimum to classify it. UC §11.3 must stay inside it (CHK-27), work packages too (B2); a UC ECU not in the catalogue is warning CHK-28 and the PO extends the catalogue. The factory's focus is S-CORE ADAS / AD; the other ECUs are classified peers.

The ECU tag is set provisionally in SYS.2 and confirmed by the SYS.3 allocation (`allocation.yaml`), which the SYS.3 reviewer checks. Work is organised **per ECU, then per team**: one ECU can host several teams (e.g. S-CORE teams on an HPC VM), and one team can work on several ECUs, each as a separate work package.

### 1.1 App teams (SITs of IT sw-xverse-app)

| App team | Scope | X-Verse components today |
|---|---|---|
| `sw-app-hmi` | Infotainment | AAOS Cuttlefish / RPi Android |
| `sw-app-cluster-hmi` | Cluster | AAOS cluster app, HDMI cluster |
| `sw-app-adas` | ADAS and automated driving (AD) functions: CC, AEB, radar fusion, FCW and the AD functions (PO, 2026-11-10: AD stays in this team, no separate AD team) | S-CORE ADAS vECU (`score-adas`), CAPI radar fusion |
| `sw-app-vehicle-motion` | Propulsion and brake arbitration, VCU logic | `vcu_zenoh`, `vcu_can` |
| `sw-app-body` | Lights, body control | BCM (Zephyr), ThreadX zonal lights |
| `sw-app-diagnostics` | Diagnostic applications, DTC logic | SOVD console, OpenSOVD apps |
| `sw-app-connectivity` | OTA client apps, RTCU functions | OTA vECU / RTCU |

(Until v0.19.21 these were also ITDs (Implementation Team Domains), next to platform domains such as
`sw-xverse-platform-communication`. The platform domains `-safety` (E2E, watchdogs) and `-update` (UCM-like update
management) had no team yet: a feature that needs them first proposes a new team.)

### 1.2 Platform SITs (teams inside the middleware)

S-CORE is the middleware stack. The teams follow S-CORE's own feature split (`score-kb`, `features/*` in eclipse-score.github.io/score), plus the non-S-CORE stacks that X-Verse ECUs run. X-Verse-specific teams use the `XV-` prefix; S-CORE teams use `SCORE-`.

| Platform team | Owns | S-CORE feature / repo |
|---|---|---|
| `SCORE-COM` | IPC (mw::com / LoLa), SOME/IP gateway, service discovery | `communication` (ipc, some_ip_gateway), `inc_mw_com`, `inc_someip_gateway` |
| `SCORE-PER` | Key-value store, persistent data | `persistency` |
| `SCORE-CFG` | Configuration management and model | `configuration` (config_mgmt, config_model), `config_management` |
| `SCORE-LCM` | Launch manager, lifecycle, health monitoring | `lifecycle` |
| `SCORE-ORC` | Orchestration, execution frameworks (FEO fixed execution order, DAAL) | `orchestration`, `frameworks` (feo, daal), `kyron` |
| `SCORE-LOG` | Logging and tracing | `log_and_trace` (logging, tracing), `inc_mw_log` |
| `SCORE-DIAG` | Diagnostics (SOVD / UDS, DTC, fault memory) | `diagnostics`, `inc_diagnostics` |
| `SCORE-SEC` | Security and crypto | `security_crypto`, `inc_security_crypto` |
| `SCORE-TIME` | Time base and synchronisation | `time` |
| `SCORE-BASE` | Base libraries, code generation, ABI-compatible datatypes | `baselibs`, `code_generation`, `inc_abi_compatible_datatypes` |
| `SCORE-INT` | Reference integration, integration test framework | `reference_integration`, `itf` |
| `XV-XCOM` | Zenoh backbone and bridges (SOME/IP, CAN, serial2can, ROS 2), developed in **C++** | not S-CORE: `bridges/*`, `core/zenoh` |
| `XV-MCU` | Basic software on MCUs: RTOS (FreeRTOS, Zephyr, ThreadX), drivers, CAN stack, bootloader | not S-CORE: `vecu/vcu_can`, `vecu/bcm_can`, ThreadX |
| `XV-HPC` | HPC core platform: hypervisor, **PVM/GVM** configuration and resource partitioning, OS images and BSP, boot, clock sources and per-VM time base, **platform health monitoring** and watchdog, inter-VM transport (e.g. vdev/virtio). Absorbs the former `SCORE-OS` | S-CORE `operating_system`, `os_autosd`, `qnx_sdp`, toolchains; X-Verse `vecu/adaptive_autosar_ecus/qnx/image/hyp/*.qvmconf`, QNX RPi4 / SA8755P hypervisor targets |
| `XV-SIM` | Simulation: CARLA 0.9.15 server, carla bridge, scenarios and the simulated world (v0.19.24, was in XV-HPC) | not S-CORE: `bridges/carla`, the CARLA container |
| `XV-AAOS` | Android Automotive platform: framework, VHAL, CarService, system image, system services (v0.19.24, was in XV-HPC) | not S-CORE: `vecu/aaos_cuttlefish` |
| `AP-COM` | AUTOSAR Adaptive communication: ara::com, SOME/IP binding and daemon (`nsomeipd`), service discovery | CAPI Machine1, `vecu/adaptive_autosar_ecus/capi` |
| `AP-LCM` | Execution Management (`emd`), State Management (`smd`), Platform Health Management (`phmd`) | CAPI Machine1 |
| `AP-LOG` | ara::log, `logd` | CAPI Machine1 |
| `AP-SEC` | crypto (`cryptod`), intrusion detection (`idsmd`) | CAPI Machine1 |
| `AP-UCM` | Update and Configuration Management on the ECU (`ucmd`) | CAPI Machine1 |
| `AP-BASE` | ara::core, code generation (ara::gen), the ARXML model and manifests | `capi/qnx/model` |
| `AP-INT` | Platform integration: the CAPI port to QNX, its patches and image | `capi/qnx/patches`, `capi-qnx` |

Optional, only if a feature needs it: `SCORE-AI` (`ai_platform`, gen_ai).

**Planned teams** (v0.19.24; the PO creates one when a feature needs it, lint warning CLS-15 until then): `XV-OTA` (OTA backend, RTCU client, update management across the vehicle), `XV-SAFETY` (functional-safety mechanisms: E2E, watchdogs, plausibility), and the AUTOSAR Adaptive clusters not seen in the X-Verse CAPI yet: `AP-PER` (ara::per), `AP-DIAG` (ara::diag), `AP-TIME` (time sync). `XV-ADAPTIVE` was split into the AP-* teams (old documents: warning CLS-16).

**Who owns the code:** the responsible team is the team that owns the code that changes (its package's `owned_paths`). On Android: code inside an app belongs to the app team, code in the Android platform to XV-AAOS; XV-HPC owns only the Cuttlefish VM and the host.

Boundaries where teams touch (the SW architect and reviewer apply these):
- **Health monitoring:** `XV-HPC` supervises VMs, the platform and the watchdog; `SCORE-LCM` supervises processes inside a VM (S-CORE launch manager / health monitor).
- **Time:** `XV-HPC` owns clock sources and the per-VM time base; `SCORE-TIME` owns the time-sync middleware and its API to apps.
- **Communication across VMs:** `XV-HPC` owns the transport between PVM and GVM; `SCORE-COM` / `AP-COM` own the services on top of it (SOME/IP, ara::com).
- **OS:** `XV-HPC` owns the HPC OS and hypervisor; `XV-MCU` owns the RTOS on MCUs.

Rule: every software requirement has exactly **one** responsible team. If the work needs two teams, the SW architect allocates the system requirement to both and each writes its own SWR.

AEB example: *"When TTC < Y, the score-adas shall request full braking"* is a system requirement on ECU `score-adas`. The architect allocates it to `score-adas/sw-app-adas` (decision logic) and `score-adas/SCORE-COM` (the brake-request event), each with its own SWR.

## 2. Phase A: specification, interactive with you (Claude session + spec-kit)

| # | Step (ASPICE) | Agent | Output (in `specs/NNN-<feature>/`) | Exit check |
|---|---|---|---|---|
| A1 | Constitution (once) | `/nivi-constitution` | Rules: golden rule, ID scheme, classification scheme, review gates | Approved once |
| A2 | **SYS.1** Elicitation | **Interviewer agent**. Interviews the PO and stakeholders in rounds, **including the stack question per ECU** (S-CORE, Adaptive AUTOSAR/CAPI, Classic/RTOS, Linux/Zenoh-native, Android, QNX) and the target HW | `sys1-stakeholder-needs.md` (STK-xx, scenarios, operating conditions, stack decisions) | No `[NEEDS CLARIFICATION]` |
| **A2i** | **Intake of OEM / customer requirements** (when an OEM spec arrives) | **Requirements-intake agent** | Supplier acceptance status + comment for every OEM requirement (`accepted` · `accepted with comment` · `not accepted` · `not applicable` · `clarification needed`), returned to the OEM as ReqIF | Every OEM requirement has a status; only accepted ones flow into SYS.2; clarifications become interview questions |
| A3 | **SYS.2** System requirements | **System-requirements agent** | SYS-xx with **ECU (provisional)**, type, safety class (ASIL) and cybersecurity relevance, verification criteria + method + level, source and rationale, release/variant, owner | Every SYS-xx is testable, fully classified and traced to STK or an accepted OEM requirement |
| **A3q** | **Requirements-quality lint** (after every write of SYS-xx, also after each RETURN) | **Requirements-quality linter** [S] + LLM rewrite suggestions to the author | `lint-report.md`: rule ID, requirement, finding, suggested rewrite (§16.1) | 0 errors; warnings accepted by the author with a reason |
| A4 | **SYS.3** System architecture | **System-architect agent**. Uses `xverse-kb`, plus `score-kb` for S-CORE ECUs | `sys3-architecture.md` (ECUs, element type SW/HW, allocation of SYS-xx to ECUs, sequences, timing per hop, fault reactions) + `allocation.yaml` (**confirms each requirement's ECU section, with ASIL decomposition where a function is split across ECUs**) + `interface-contract.yaml`; fills UC §3, §4, §5, §7 timing, §10 and the §11 architecture diagrams | Contract validator: no ID, IP or key collision with the baseline; every cross-ECU signal has a §10 gateway requirement |
| **A4f** | **Feature-interaction analysis** | **Feature-interaction analyst** (reads the UC + the registry of deployed features and signals) | UC Appendix C + arbitration / ownership requirements proposed into §6 and §10 (§16.2) | No unresolved conflict; every actuator request has an arbitration rule; every signal has exactly one writer |
| **A4s** | **Cybersecurity analysis** (ISO/SAE 21434) | **Cybersecurity engineer** | TARA in UC Appendix D, cybersecurity goals, security requirements into §7.3 (and §6 / §10 where functional, e.g. message authentication on X-COM) (§16.3) | Every asset and interface rated; every risk above the threshold has a goal and a requirement or an accepted rationale |
| **A5** | **SYS.3 ↔ SYS.2 review** | **System-architecture reviewer** (independent, read-only) | `review-sys3.md`, verdict **GO / RETURN** with findings | Lint clean; Appendix C and D closed; every SYS-xx is allocated to exactly one ECU (after split); ECU splits cover the parent and keep ASIL integrity; no architecture element without a requirement; interfaces consistent with the contract; timing budgets add up; stack choice fits each ECU |
| | RETURN | → A4 (max 3 rounds, then you decide) | | |
| A6 | Plan | `/nivi-plan` | `plan.md` (repos, teams, environments) | — |
| **A7** | **Phase A readiness review** ("definition of ready" for SWE) | **Readiness reviewer** (independent) + **ASPICE auditor** (first trace snapshot) | `readiness.md` GO/RETURN + `trace/traceability.xlsx` v1 | All SYS-xx classified, allocated and verifiable; no open questions; contract complete; trace STK ↔ SYS ↔ SYS.3 complete both ways |
| **H1** | **Your approval** | You | Recorded in `approvals.md`; **baseline `BL-REQ-<feature>`** tagged locally (SUP.8). Any later change to a SYS-xx needs a change request with impact analysis (SUP.10) | — |

## 3. Phase B: SWE levels (Fabro, unattended until a gate)

### 3.1 Derivation and allocation (SWE.1 / SWE.2), with a review loop

| # | Step | Agent | Output | Exit check |
|---|---|---|---|---|
| B0 | Try-out workspace | [S] `tryout-create` | `tryout/<feature>` branches + `baseline-manifest.json` | Exists |
| B1 | Golden-rule guard (pre) | [S] | Baseline regression green | Else stop (environment, not the change) |
| **B2** | **SWE.1 + SWE.2 software architecture of the new ECU(s)** | **SW-architect agent** (per ECU; S-CORE → `score-kb`, IDs `feat_req__`/`comp_req__` mapped to ours) | (a) `swe2-architecture.md`: all components of the ECU and their interfaces; (b) **derived SW requirements**: every SYS-xx allocated to the team(s) that implement it (one SWR per team when several) and refined into SWRs; each SWR assigned to **one** ECU, **one** component and **one** team; (c) **work packages per ECU × team** in `10-teams/<ecu>/<team>/`, each with its **`TRS-<ecu>-<team>.md`** (§17) | Every SYS-xx allocated to this ECU is covered; **every SYS-xx shared by several teams is fully split (no residue)**; every SWR has exactly one owner component and team; every SWR touching an interface cites a contract ID |
| **B3** | **SWE.1/SWE.2 review** | **SW-architecture reviewer** (independent) | `review-swe2.md` **GO / RETURN** | Derivation complete and non-overlapping; components consistent with SYS.3; interfaces consistent with the contract; feasible on the chosen stack |
| | RETURN | → B2 (max 3, then H) | | |
| B4 | Auditor snapshot | **ASPICE auditor** | `traceability.xlsx` v2 (SYS → SWR → component → team) | No orphan, no missing link |

### 3.2 Per team (one team package = one AI team; runs per component, in parallel only when runtimes are isolated)

| # | Step | Agent | Exit check |
|---|---|---|---|
| B5 | **SWE.3** detailed design | Team designer | Design references only own SWRs and contract IDs |
| B6 | Test design (SWE.4 unit; SWE.5 integration specs for the team's interfaces) | Team test designer (≠ implementer) | Every SWR has a test |
| B7 | Red check | [S] | New tests fail before code |
| B8 | Scaffold from template | [S] | Builds, `ctl.sh` works |
| B9 | **SWE.3** implement | Team implementer (one task per session) | Builds |
| B10 | **SWE.4** unit verification + fix loop | [S] tests/linters ⇄ fixer (max 5, tests protected) | Green |

### 3.3 Integration and qualification (whole ECU, then system)

| # | Step | Agent | Exit check |
|---|---|---|---|
| B11 | **SWE.5** SW integration (components of the new ECU together) | [S] + integration fixer | ITC for every internal interface |
| B12 | **SWE.6** SW qualification (the ECU against its SWRs) | [S] | Every SWR passes |
| B13 | **SYS.4** system integration (`--carla-mock`, then real CARLA, with all other ECUs over X-COM) | [S] + test analyst | Every SYS.3 interface verified; other ECUs' existing ITC still green |
| B14 | **SYS.5** system verification (AEB scenarios, timing p50/p99 per hop and end to end, fault injection) | [S] + test analyst | Every SYS-xx verified; budgets met; no regression |
| **B14v** | **VAL.1 validation** (ASPICE 4.0): prepare an attended demo of the STK scenarios in X-Verse | System validator prepares the validation pack; run with the PO at H2 | Every STK-xx has a validation scenario and a recorded PO verdict |
| B15 | Documentation | Documentation agent + `generate_report.py` | Docs + ASPICE work products |
| B16 | Independent code/safety review | Reviewer | No blocker |
| **B17** | **Final ASPICE audit** | **ASPICE auditor** | `traceability.xlsx` final: 100% both ways, consistency findings = 0 critical |
| B18 | Golden-rule guard (post) | [S] | Baseline untouched, nothing pushed, baseline suite green |
| **H2** | **Your evidence review + validation demo** | You (PO) | Approve / revise; **baseline `BL-RC-<feature>`** tagged locally |
| B19 | Promotion | Only on your command | — |

## 4. ASPICE auditor agent and the trace matrix

**Source of truth (v0.6):** the Markdown requirement documents — the UC document and the team requirement documents (§17) — in the repo, diffable, previewable. Scripts parse them into generated YAML (`90-traceability/generated/`).

The auditor generates two deliverables from the parsed Markdown at A7, B4 and B17. Agents never edit either one directly.

| Deliverable | For | Content |
|---|---|---|
| **`requirements.reqif`** (ReqIF 1.2) | **Polarion, DOORS, DOORS Next** import | STK, SYS and SWR as SpecObjects. Attributes: ID, text, rationale, ECU, component, responsible team, layer, safety class, component, team, status, verification method. Parent→derived and requirement→test links as SpecRelations. Stable identifiers, so re-imports update instead of duplicating |
| **`traceability.xlsx`** | Reading, review, audits | The sheets below plus **charts**: coverage % per level (SYS→SWR→design→code→tests, both directions), per ECU, then layer / responsible team, verification status per test level, open findings over time |

| Column group | Columns |
|---|---|
| Requirement | ID, level (STK/SYS/SWR), text, rationale, status |
| Classification | ECU, component, responsible team, layer (derived), safety class |
| Derivation | parent ID(s), derived ID(s), derivation complete? (for a SYS shared by several teams) |
| Architecture | SYS.3 element, SWE.2 component, interface/contract IDs |
| Implementation | repo, branch `tryout/<feature>`, files, commit (local) |
| Verification | UT IDs (SWE.4), ITC (SWE.5), SWE.6 case, SYS.4 case, SYS.5 case; method; result; evidence link; date |
| Audit | trace complete ↓, trace complete ↑, consistency finding, auditor verdict |

Sheets:
- **`Legend`** (first sheet, see §4.1)
- `Requirements`
- `Derivation` (shared SYS → per team)
- `Allocation` (component × requirement)
- `Verification` (requirement × test level)
- `Findings`
- `Summary` (coverage % and charts)

### 4.1 Legend (Excel `Legend` sheet, header of every spec file, and a ReqIF attribute-definition description)

| Code | Meaning |
|---|---|
| `STK-nn` | Stakeholder need (SYS.1) |
| `SYS-nn` | System requirement (SYS.2) |
| `SWR-nn` | Software requirement (SWE.1); derived SWRs name their parent, e.g. `SWR-21 ← SYS-04` |
| `UT-…` | Unit verification case (SWE.4) |
| `ITC-nn` | Integration test case (SWE.5 software integration; SYS.4 system integration, marked by level) |
| `QTC-nn` | Qualification test case (SWE.6 software; SYS.5 system, marked by level) |
| ECU | **Top-level tag.** Target ECU / vECU / HPC VM / `xcom-gateway`, e.g. `aeb-ecu`; equals the UC §6 subsection the requirement lives in |
| Component | SWR only: the part of the ECU's software, from the SWE.2 architecture |
| Responsible team | SWR only: one app team (`sw-app-…`, §1.1) or platform team (§1.2) of the ECU's stack; the layer follows from it |
| Safety class | `QM`, `ASIL-A`…`ASIL-D` (ISO 26262) |
| Verification method | `T` test · `A` analysis · `R` review · `D` demonstration |
| Status | `draft` · `reviewed` · `approved` (H1/H2) · `implemented` · `verified` · `rejected` |
| Trace ↓ / ↑ | Downward (requirement → design/code/test) / upward (test/code → requirement) complete |

IDs keep the existing `aspice/` scheme (STK/SYS/SWR/ITC/QTC), confirmed on 2026-10-29. S-CORE `feat_req__` / `comp_req__` IDs are kept as an extra attribute when an SWR maps to an S-CORE requirement.

Auditor checks (read-only, never fixes; findings go back to the owning agent):
1. Every system requirement has exactly one ECU and sits in that ECU's subsection of the UC document; every software requirement has one ECU, one component and one responsible team of that ECU's stack.
2. Every SYS-xx allocated to several teams has one derived SWR per team, and the union of the derived SWRs covers the parent (consistency, not just a link).
3. Every SWR has one component, one team, ≥1 design element, ≥1 implementation reference and a test at each required level.
4. No orphans: no test, code or design element without a requirement.
5. The upward trace is complete: SYS.5 → SYS.2, SYS.4 → SYS.3, SWE.6 → SWE.1, SWE.5 → SWE.2, SWE.4 → SWE.3.
6. Every verification result has evidence (a file or log, not a statement).

## 5. Agent roster

| Agent | Phase | Writes | Never allowed to |
|---|---|---|---|
| Interviewer (SYS.1) | A | STK, scenarios, stack decisions | Invent answers |
| **Requirements-intake agent** | A | Supplier acceptance status + comments per OEM requirement, ReqIF back to the OEM | Accept on your behalf when unclear (asks instead) |
| System-requirements (SYS.2) | A | SYS-xx + classification | Write design |
| System architect (SYS.3) | A | Architecture, contract | Use IDs outside the registry |
| **Requirements-quality linter** (script + LLM suggestions) | A + B | `lint-report.md` for SYS-xx and SWR-xx | Change requirements itself (the author fixes) |
| **Feature-interaction analyst** | A | Appendix C, proposed arbitration / ownership requirements | Edit requirements directly (proposes to the authors) |
| **Cybersecurity engineer** | A + B | TARA (Appendix D), cybersecurity goals, security requirements, security test cases | Lower a risk rating without rationale |
| **System-architecture reviewer** | A | GO/RETURN | Edit |
| **Readiness reviewer** | A | GO/RETURN | Edit |
| **SW architect (SWE.1/SWE.2)** | B | ECU architecture, derived SWRs, team packages | Change SYS-xx |
| **SW-architecture reviewer** | B | GO/RETURN | Edit |
| Team crew (designer, test writer, implementer, fixer, **code reviewer** fed by static analysis §8.5), **one crew per ECU × team**, in parallel (§8.1) | B | Design / tests / code / fixes for its own team | Cross team boundaries; fixer edits tests |
| **Integrator** (§8.2) | B | Merge, real-component build, SWE.5/SWE.6 results, replayable test bundles (§8.4) | Fix code itself (routes failures to the owning team) |
| **System validator** (§8.3) | B | SYS.4/SYS.5 results in full X-Verse, timing, faults, regression, replayable test bundles (§8.4) | Fix code itself |
| Test analyst | B | Failure classification; every failure becomes a tracked problem record (SUP.9) until closed | Change code |
| **System Integration Architect (SIA, v0.29, P-006)** | A (A4i) + B | Integration map, verified contract (each interface field measured / contradicted / assumed + evidence), integration acceptance test, boundary-desk answers, shared facts, CR drafts for contract changes, cross-ECU failure analyses (§22) | Change a team's code, tests, TRS, the UC or the contract file; write to the PO's running X-Verse; copy an existing ECU without the PO's go |
| Documentation | B | Docs, ASPICE, KB | Change code |
| Code/safety reviewer (cross-team, at H2) | B | Findings across all teams' merged code | Edit |
| **ASPICE auditor** | A + B | `traceability.xlsx`, findings | Edit anything else |
| Scripts | B | Branches, manifests, evidence, Excel generation | Push, merge, retag baseline images |

## 6. Open questions for you

Answered on 2026-10-29:
- **Platform teams:** §1.2 (S-CORE `SCORE-*`, AUTOSAR Adaptive `AP-*`, X-Verse `XV-*`; no OEM codes).
- **App teams:** use the list in §1.1 (the ITDs (Implementation Team Domains) were removed in v0.19.22).
- **Requirements tools:** Polarion / DOORS / DOORS Next via ReqIF, plus Excel with charts.
- **IDs:** keep STK/SYS/SWR/ITC/QTC, with a legend (§4.1).

Still open:
1. ~~Models per role~~ (proposed in §11), parallel teams, loop limits.
2. Real-CARLA runs: unattended or only while you're present?

## 7. Artifact folder structure (mirrors DOORS Next modules)

One feature = one folder. Each requirements folder = one DNG module = one ReqIF file. Code stays in the component repos on their `tryout/<feature>` branches; artifacts link to paths and local commits.

**Location:** `~/xverse-tryout/<feature>/` is a **local clone** of autoverse and its component repos on the local branch `tryout/<feature>` (cut from `dev/sdv-hackathon-2026`). Nothing is written into `~/autoverse`, not even its `.git` (see §10).

```
specs/NNN-<feature>/                         e.g. specs/001-aeb/
├── 00-legend.md                              codes, classification values, statuses (§4.1)
├── 01-stakeholder-needs/          SYS.1     ── DNG module "Stakeholder Needs"
├── UC-NNN-<feature>.md                       ★ THE system input: UC document (§14), source of truth for SYS.1–SYS.3
│   ├── needs.md                              STK-xx (source, also summarised in UC §1)
│   └── interview-log.md                      questions and your answers, dated
├── 02-subsystem-requirements/     SYS.2     ── DNG module "Subsystem Requirements" (= UC §6–§8, §10, §12)
│   ├── lint-report.md                        A3q
│   └── reviews/
├── 03-system-architecture/        SYS.3     ── DNG module "System Architecture" (= UC §3–§5, §11)
│   ├── diagrams/                             draw.io / Mermaid / PlantUML sources, rendered into the UC
│   ├── interface-contract.yaml               GENERATED from UC §4 + §10 (for stubs and the validator)
│   └── reviews/review-sys3.md                SYS.3 ↔ SYS.2, GO/RETURN
├── 04-readiness/                             readiness.md (GO/RETURN), approvals.md (H1)
├── 10-teams/                      SWE.1–SWE.4, one folder per ECU, then one per team ── one DNG module per ECU × team
│   ├── aeb-ecu/
│   │   ├── app.sw-app-adas/
│   │   ├── platform.SCORE-COM/
│   │   └── platform.XV-HPC/
│   ├── cluster/
│   │   └── app.sw-app-cluster-hmi/
│   └── gateway/
│       └── platform.XV-XCOM/
│       ├── README.md                         team scope, ECU, stack, inbox from the SW architect
│       ├── TRS-<ecu>-<team>.md               ★ team requirement specification (§17): allocated + derived requirements, full classification, own version
│       ├── architecture/                     SWE.2 component(s), interfaces (contract IDs), diagrams
│       ├── design/                           SWE.3 detailed design
│       ├── tests/                            SWE.4 unit specs, SWE.5 interface test specs
│       ├── reviews/review-swe2.md            GO/RETURN from the SW-architecture reviewer
│       └── evidence/                         unit results, links to local commits
├── 20-ecu-integration/            SWE.5/SWE.6 for each new ECU: specs, results
│   └── runs/<run-id>/                        replayable test bundle, one per integrator run (§8.4)
├── 30-system-verification/        SYS.4/SYS.5: test specs, CARLA scenarios, timing and fault-injection evidence
│   └── runs/<run-id>/                        replayable test bundle, one per validator run (§8.4)
└── 90-traceability/               auditor output (generated, never hand-edited)
    ├── traceability.xlsx                     Legend, matrices, charts
    ├── reqif/                                one .reqif per module: 01, 02, 03, each team
    └── audit-findings.md
```

Rules:
- **Folders are `10-teams/<ecu>/<team>/`.** Team folder names are the responsible team (`sw-app-adas`, `SCORE-COM`, …). A team working on two ECUs has two folders (two work packages). Transversal requirements stay in `02-subsystem-requirements/`; only their derived SWRs go to team folders.
- **Each requirement is owned in exactly one place:** SYS-xx in 02, SWR-xx in its team folder. All other places reference it by ID, the same as a DNG base artifact reused across modules.
- **No hand-written YAML for requirements:** the auditor builds the trace by parsing the UC and TRS Markdown files (plus tests and evidence); YAML / Excel / ReqIF are generated.
- **Folder ↔ DNG:**

  | Folder | DNG |
  |---|---|
  | feature folder | component or folder |
  | each numbered or team requirements folder | module |
  | IDs + `parent` | link types *Derives from* / *Satisfies* / *Validated by* |

## 8. Multi-team execution model (refines §3.2 and §3.3)

After the SWE.1/SWE.2 architecture is GO (B3), Fabro starts **one child run per ECU × team folder** in `10-teams/<ecu>/<team>/`, all from the same team template workflow. Branches are `tryout/<feature>--<ecu>--<team>`.

```
                       ┌─ child run: app.sw-app-adas ───────┐
 B3 GO ─► fan-out ─────┼─ child run: app.sw-app-vehicle-motion ┼─► fan-in ─► INTEGRATOR ─► SYSTEM VALIDATOR ─► audit ─► H2
                       ├─ child run: platform.SCORE-COM ─────┤     (SWE.5/6)   (SYS.4/5 in X-Verse)
                       └─ child run: platform.XV-XCOM ──────┘
```

### 8.1 Team crew (one per team, runs in parallel)

| Role in the crew | Does | Never |
|---|---|---|
| Team designer | SWE.3 detailed design for the team's SWRs | Code |
| Team test writer | SWE.4 unit tests + team integration tests, run against **stubs generated from `interface-contract.yaml`** for every other team | See or write the implementation |
| Team implementer | Code, one task per session | Edit tests or the contract |
| Team fixer | Fixes from failing evidence (max 5 loops) | Edit tests; touch another team's paths |
| **Team code reviewer** | Gives each change a verdict: **APPROVE** or **REJECT**, with findings (§8.1.1) | Edit code or tests; approve its own crew's open REJECT findings without a fix |

#### 8.1.1 Team code reviewer

An expert in the team's domain **and** in the language/stack it delivers, with a profile set at fan-out from the team README:

| Team | Expertise profile |
|---|---|
| `platform.SCORE-*` | Modern C++ (C++17) / Rust as used in S-CORE, S-CORE coding guidelines and safety rules (`score-kb`), Bazel, the team's S-CORE feature (e.g. mw::com for SCORE-COM) |
| `platform.AP-*` | C++14, AUTOSAR Adaptive (CAPI: ara::com, ara::exec, ara::log …), ARXML manifests, AUTOSAR C++14 guidelines, QNX port |
| `platform.XV-SIM` | CARLA 0.9.15 (Python API, server, scenarios), the carla bridge, deterministic simulation |
| `platform.XV-AAOS` | Android Automotive: Kotlin/Java, AOSP, VHAL, CarService, Cuttlefish |
| `platform.XV-MCU` | Embedded C, RTOS/board BSP, CAN, MISRA C:2012, memory and timing constraints |
| `platform.XV-XCOM` | **C++** (X-COM is developed in C++: modern C++17, CMake, vsomeip, zenoh-c/zenoh-cpp, CAN socket APIs, C++ Core Guidelines, clang-tidy/sanitizers) for the bridges, Zenoh, SOME/IP wire format (service/eventgroup/event IDs, endianness), `mapping.json` |
| `platform.XV-HPC` | Hypervisor/PVM-GVM config, Linux/QNX BSP, boot, clocks, health monitoring, shell/systemd |
| `app.sw-app-adas`, `-vehicle-motion` | Python/C++ control logic, CARLA 0.9.15 API, functional-safety reasoning (plausibility, fail-safe states, AEB arbitration) |
| `app.sw-app-hmi`, `-cluster-hmi` | The HMI stack in use (Qt/QML or web), UX timing, signal binding |

What it checks, per change (diff of the team branch vs. the previous approved state):
1. **Requirements:** every changed function traces to an SWR of this team; nothing implemented that no SWR asks for.
2. **Contract:** uses only interface IDs from `interface-contract.yaml` slice; types, ranges, units, rates match.
3. **Correctness:** logic, edge cases, error handling, concurrency, resource and timing behaviour.
4. **Language/stack rules:** the profile's coding guideline (MISRA, AUTOSAR C++14, S-CORE rules, clippy/clang-tidy clean), plus static analysis run by a script stage, whose output it must interpret.
5. **Safety and security** for the requirement's safety class: fault reactions, defaults on signal loss, no secrets, no unsafe inputs.
6. **Tests quality:** tests really assert the SWR (not just coverage), boundary values present; reported as finding to the test writer.
7. **Golden rule:** only own paths changed, no change to deployed configs or baseline images.

Verdict rules:
- **APPROVE** only when no finding is *major*; minor findings are logged and may be accepted.
- **REJECT** sends findings (file, line, rule, why, suggested direction) to the implementer, or to the test writer for test findings. Max 3 review rounds, then H (you decide).
- The verdict and findings are written to `10-teams/<ecu>/<team>/reviews/code-review-<n>.md`; the auditor links each SWR to the approving review.
- It runs on a **different model/session** from the implementer (separation of duties), and never sees the implementer's reasoning, only the diff, the SWRs, the contract and the tool output.

**Team knowledge pack** (`10-teams/<ecu>/<team>/knowledge.md`, generated at fan-out) gives each crew its team-specific context:
- the team's requirements view;
- its contract slice (interfaces it provides and consumes);
- its stack and template;
- coding rules;
- KB query presets:
  - `xverse-kb q … --tag <component>` for every team;
  - `score-kb` filtered to the team's S-CORE feature for `SCORE-*` teams (e.g. `features/communication` for SCORE-COM);
  - AUTOSAR Adaptive (CAPI) docs for the AP-* teams;
  - RTOS/board docs for XV-MCU;
  - guide 01 and `mapping.json` for XV-XCOM.

**Exit of a team child run:** unit tests and team integration tests green (on stubs), **team code reviewer APPROVE**, team trace complete (every SWR has design, code, tests and an approving review), team guard OK (only own paths changed).

**Isolation:** each team works on `tryout/<feature>--<team>` in its own local clone of the repos it owns (§10). A repo shared by two teams has one owner team per path, set by the SW architect in the team README.

### 8.2 Integrator (SWE.5 / SWE.6), after all team runs are green

| Step | Does | Exit |
|---|---|---|
| Merge | Merges the team branches into `tryout/<feature>` (local) | No conflicts; a conflict goes back to the path-owning team |
| Replace stubs | Builds the new ECU(s) with the real components of every team | Builds |
| SWE.5 | Runs **all** team integration tests again, now against the real components, plus the ECU-internal interface tests | Green |
| SWE.6 | ECU qualification against all SWRs | Every SWR passes |
| Route failures | A failing test → its SWR → its team (from the trace) → that team's fixer | Back to green, or H |
| Record | Writes the replayable test bundle of this run (§8.4), passed **and** failed | Bundle complete, `replay.sh --dry-run` OK |

### 8.3 System validator (SYS.4 / SYS.5), the full solution inside X-Verse

| Step | Does | Exit |
|---|---|---|
| Bring-up | Full X-Verse with the try-out ECU(s) and **all existing ECUs**: `--carla-mock` first, then real CARLA | Everything up (`ctl.sh status`, ITC-01/02) |
| SYS.4 | Every SYS.3 interface end to end over X-COM (Zenoh ⇄ SOME/IP / CAN) | Green |
| SYS.5 | Feature scenarios (AEB: stationary, moving and braking lead vehicle at several speeds), timing p50/p99 per hop and end to end, fault injection, **regression of the existing use cases** (CC, radar, lights, OTA, SOVD) | Every SYS-xx verified, budgets met, no regression |
| Route failures | Failure → SYS-xx → allocation → team | Back to the team, or H |
| Record | Same replayable bundle as the integrator (§8.4), plus CARLA scenario files and seeds | Bundle complete |

The integrator and the system validator use the shared X-Verse runtime (fixed ports, subnet, GPU), so they run under a **run lock**, one at a time. Team crews do not need the runtime and run in parallel.

### 8.4 Replayable test bundles (human in the loop can rerun any test)

Every integrator and system-validator run keeps what it ran, so you can replay it later at H2 or any time after. One run = one immutable folder; a rerun creates a new `run-id` (`YYYYMMDD-HHMM-<short-sha>`), nothing is overwritten, and failed runs are kept too.

```
20-ecu-integration/runs/<run-id>/            (same layout in 30-system-verification/runs/)
├── README.md            what was run, verdict summary, how to replay (generated)
├── manifest.yaml        exact inputs: local commit SHA of every repo/branch, Docker image digests,
│                        tool versions (CARLA 0.9.15, vsomeip, zenoh), env vars, ports, seeds, run mode (mock/real CARLA)
├── tests.yaml           every test: ID (ITC/QTC/UT), parent SWR/SYS, command, timeout, expected verdict
├── replay.sh            one command to rerun the bundle
├── results/             recorded verdicts (JUnit XML), per-test logs
├── captures/            Zenoh traces, SOME/IP/CAN pcaps, container logs
├── timing/              p50/p99 per hop and end to end (CSV), budget comparison
└── scenarios/           validator only: CARLA scenario files, spawn points, weather, seeds
```

`replay.sh` usage:
- `./replay.sh` reruns everything; `--test ITC-07`, `--swr SWR-12` or `--sys SYS-04` rerun a subset; `--dry-run` only checks the inputs still exist.
- It rebuilds from the SHAs and image digests in `manifest.yaml` in a **fresh local clone** under `~/xverse-tryout/replay/<run-id>`, runs the tests, and prints a diff of new vs. recorded verdicts and timing.
- `--attended` pauses before each test so you can watch CARLA / the HMI; `--keep-up` leaves the system running afterwards for manual poking.

Golden-rule constraints: replay takes the run lock, uses only local `tryout/*` branches and the recorded image digests, never switches `~/autoverse`, never pushes, and stops the containers it started.

Traceability: the auditor links each test in `traceability.xlsx` (Verification sheet) and in ReqIF to its `run-id`, so from any SWR or SYS-xx you can jump to the exact bundle that proved it and replay it.


### 8.4b Demo bundle: see the use case running (v0.8, 2026-10-30, proposed)

Besides the test bundles, the system validator keeps one **demo bundle** per feature version, so the PO can watch the whole use case in simulation (VAL.1, H2) and replay it any time:

```
30-system-verification/demo/<run-id>/
├── demo.sh              start → run the UC §13.1 demo script → stop (options: --attended, --keep-up, --record)
├── manifest.yaml        try-out commits + image digests of every ECU, CARLA 0.9.15 map, seeds
├── scenarios/           CARLA scenario per UC §13 row (spawn points, obstacle, speed, weather)
├── expected.md          what you should see, step by step (e.g. "cluster shows warning level 2 at TTC 2.5 s")
├── recording/           video of the CARLA view (via carla_webstream) + HMI screenshots, a timeline of key signals
└── captures/            Zenoh / SOME/IP traces of the run
```

- **Command:** `/nivi demo <feature> [--version v] [--attended]` runs `demo.sh` from a fresh replay clone.
- **No runtime needed to watch:** the recorded video and timeline are viewable at H2 without running anything.
- **Golden rule:**
  - the demo needs X-Verse's fixed ports and the GPU, so it takes the run lock;
  - it **refuses to start while the deployed stack is running**, and asks you to stop it first;
  - it uses only `xverse-tryout/*` images and try-out clones (including a clone of the autoverse launcher repo);
  - it never touches `~/autoverse`.

### 8.5 Static analysis in the flow (tools first, reviewer second)

Static analysis runs as **Fabro command nodes** (scripts, no LLM), never as an agent's opinion. The code reviewers get the tool reports as input and must rule on every finding. A reviewer cannot say "clean" without a report.

```
implementer ─► build ─► [S] static analysis ─┬─ blocking errors ─► fixer (no review spent)
                                             └─ report (SARIF) ─► team code reviewer ─► APPROVE / REJECT
```

**Tool set per language** (pinned in one local image `xverse-sa:<version>`; never pushed, baseline images untouched):

| Language / artefact | Teams | Tools |
|---|---|---|
| C++ (C++17) | XV-XCOM, AP-*, SCORE-* C++ | clang-tidy (bugprone, cert, cppcoreguidelines, performance, modernize, concurrency), cppcheck, clang-format check, lizard (complexity); ASan/UBSan/TSan builds for the unit and integration tests |
| C (embedded) | XV-MCU | cppcheck + MISRA C:2012 addon, clang-tidy, `gcc -fanalyzer`, `-fstack-usage` (stack budget) |
| Rust | SCORE-* Rust parts | `cargo clippy -D warnings`, `cargo fmt --check`, `cargo deny` / `cargo audit` |
| S-CORE / Bazel | SCORE-* | S-CORE's own lint setup through Bazel (taken from `score-kb`, so we follow their rules, not ours) |
| Python | app.* producers (CARLA), tools | ruff (the repo already has `bridges/can/serial2can-bridge/ruff.toml`), mypy, bandit |
| Shell, Dockerfiles, images | all | shellcheck, hadolint, trivy (image CVEs) |
| Secrets | all | gitleaks on every team diff |
| X-Verse config | XV-XCOM, all | contract validator: `mapping.json`, `signals_config.json`, `interface-contract.yaml` against the ID registry (service/event/CAN IDs, Zenoh keys, types, ranges) |

**Gate rules:**
- **Only new findings count.** Each run is compared with the same analysis of `dev/sdv-hackathon-2026`, so legacy findings in deployed code never block a try-out and are never "fixed" by it (golden rule).
- **Errors** (crash risk, undefined behaviour, secrets, contract violations, sanitizer reports) block and go straight to the fixer.
- **Warnings** go to the code reviewer, who must give each one a disposition: *fix* (REJECT) or *deviation* with rule, reason and risk in `10-teams/<ecu>/<team>/reviews/deviations.yaml` (the MISRA / AUTOSAR-style deviation record).
- **Limits** (set in the constitution): cyclomatic complexity, function length, and stack budget for MCU.

**Where it runs:**
- **Team level:** on every implementer change, before the code reviewer.
- **Integrator:** whole-ECU run (cross-file checks, TSan on the real integration tests).
- **Cross-team review at H2:** aggregated report of all teams.

**Evidence and trace:** reports are kept as SARIF in `10-teams/<ecu>/<team>/evidence/static-analysis/<n>/` and in the replay bundles (§8.4). The auditor adds a **Static analysis** sheet to `traceability.xlsx` with findings per team and severity, deviations, and a trend chart; it is SWE.4 static-verification evidence.

**Safety note:** open-source tools are fine for try-outs and QM code. For ASIL code an OEM will expect a **qualified** tool (ISO 26262-8 §11), e.g. Polyspace, Helix QAC, Coverity or Parasoft. The stage has a slot for one; the reports keep the same SARIF format.

## 9. Orchestration: who connects the steps

There is no "boss" LLM agent. The steps are known in advance, so **deterministic orchestrators** run them, and LLM agents only do the work inside a step. This makes runs reproducible and auditable (ASPICE), avoids drift, and spends less of the Pro usage limit.

| Part | Orchestrator | How it works |
|---|---|---|
| Phase A (SYS.1–SYS.3, A1–A7) | **`/nivi "<free text>"`** command in your Claude session (the conductor, §19) | Creates `specs/NNN-<feature>/`, then calls each step agent (interviewer, system requirements, system architect, plan) as a subagent in order. It runs reviewers (A5, A7) and the auditor as separate, independent subagents, loops on RETURN (max 3), and stops only to ask you questions. Its state is the files in the spec folder, so it can resume after a break (`/nivi resume <request>`). |
| Handover (H1) | The same command | On your approval it records `approvals.md`, freezes the spec (local commit on `tryout/<feature>`), and starts `fabro run xverse-feature --input specs/NNN-<feature>`. **The spec folder is the handover contract.** |
| Phase B (SWE.1 → SYS.5, B0–B18) | **Fabro workflow graph** `xverse-feature.fabro` | Edges and conditions order the steps; `goal_gate` / `retry_target` / `max_visits` drive the loops; child runs fan out one per team folder; the run lock protects the shared runtime; human nodes stop at H2. Agents run on ACP (Claude subscription). |

**Decision (v0.9, 2026-10-31, built):** Phase B runs on **`~/xverse-factory/scripts/phaseb.py`**, a deterministic Python orchestrator, instead of a Fabro graph. Each LLM node is a fresh headless `claude -p` session (same Claude subscription, API keys stripped) with a role prompt from `roles/`, a per-role tool allowlist and the `agent-guard.py` hook (write area, frozen tests, no `~/autoverse`, no push, Docker only via the harness). Reasons: one less server and wrapper layer (Fabro server + ACP + Node), resumable state in the spec folder, the same separation of duties and loop caps. A Fabro graph can wrap the same steps later without changing the roles or scripts.
| Failure routing | Test analyst agent (the only LLM judgement in the control flow) | Classifies a failure and names the owning SWR/team from the trace; Fabro then follows the edge to that team. |

What is automated, and where you are in the loop:
- **Phase A:** the agents draft everything automatically, but you answer interview questions and approve at H1. This is on purpose: requirements need the PO.
- **After H1:** fully unattended until H2 (unless a loop limit is hit, then a human node asks you).
- **After H2:** promotion (push, merge) only on your command.

**Role of spec-kit (v0.7, 2026-10-30).** Spec-kit is the thin front end of Phase A, not the backbone. The spine is the UC / TRS format plus the scripts (linter, contract validator, auditor, round-trip check) and the Fabro graph. Naming (decided 2026-10-30): you type only `/nivi`; the internal steps are `nivi-*`; the design credits GitHub spec-kit as the method. The existing `/speckit-sdx-*` and `/speckit-trade-*` stay unchanged. This is our own fork: pin its version and do not expect upstream updates to flow in. **No gate may depend on a prompt alone:** every gate is a script or a reviewer with an exit code.

| Spec-kit command | NIVI step | Use in the NIVI Factory |
|---|---|---|
| `constitution` | `nivi-constitution` | Keep: golden rule, ID scheme, classification, gates |
| `specify` | `nivi-uc` | Keep, reshaped: writes `UC-NNN-<feature>.md` (not `spec.md`) |
| `clarify` | `nivi-interview` | Keep: the interview loop (A2) |
| `analyze` | `nivi-analyze` | Keep as an extra consistency pass; the real gate is scripts + readiness reviewer |
| `plan` | `nivi-plan` | Only the repos / teams / environments plan (A6); architecture is UC §11 |
| `tasks` | — | **Dropped:** TRS files + Fabro graph replace it (a second task list would drift) |
| `implement` | — | **Dropped:** Fabro implements (one implementation path) |

Option: Phase A can also run as a Fabro workflow with human nodes for the interview, so one pipeline covers everything. Recommendation: keep Phase A in the Claude session, because interviews work better as a conversation, and let H1 start Fabro automatically.

## 10. Where everything lives (nothing inside `~/autoverse`)

`~/autoverse` is the deployed baseline. The factory only **reads** it (as the clone source) and never writes to it: no new branches, no worktree metadata, no files, no `git checkout`. The component repos are nested inside it (`bridges/*`, `core/*`, `vecu/*`, each its own git repo), so a `git worktree` would still write into their `.git` folders; local clones avoid that.

```
~/autoverse/                          DEPLOYED BASELINE + your working area: read-only for the factory

~/score-kb/, ~/xverse-kb/             shared KBs (xverse-kb moved out of ~/autoverse on 2026-10-30); the factory reads them, never copies them

~/xverse-factory/                     the factory itself (own local git repo, never pushed)
├── .fabro/workflows/                 xverse-feature.fabro, team template, replay workflow
├── scripts/                          tryout-create, golden-guard, contract validator, auditor (xlsx + ReqIF), replay
├── templates/                        per-stack ECU templates (S-CORE, CAPI, vsomeip, CAN/RTOS, Zenoh-native)
│   └── spec/                         UC-000-TEMPLATE.md, TRS-TEMPLATE.md (§14, §17)
├── registry/                         ID registry + signal dictionary (seeded from autoverse/UseCases/*.xlsx)
└── docker/xverse-sa/                 static-analysis image (§8.5)

~/xverse-tryout/                      all try-out work
├── aeb/                              workspace clone: autoverse + component repos, branch tryout/aeb
│   ├── specs/001-aeb/                the §7 tree (requirements, teams, integration, verification, traceability)
│   ├── bridges/…, vecu/…             component repos on tryout/aeb (integrator merges here)
│   └── vecu/aeb-ecu/                 new ECU(s)
├── aeb--teams/<team>/<repo>/         team clones on tryout/aeb--<team> (§8.1)
└── replay/<run-id>/                  fresh clones for replays (§8.4), deleted after use

~/.claude/commands/                   /nivi + nivi-* commands (global, like the existing ones)
~/.fabro/                             Fabro server state and run logs (existing)
```

Clone rules (enforced by `tryout-create`):
- `git clone --no-hardlinks ~/autoverse/<repo>` for every repo, then `git switch -c tryout/<feature>` from `dev/sdv-hackathon-2026`.
- `origin` keeps the GitHub fetch URL, but the **push URL is set to `DISABLED`**, so a push fails until you re-enable it on your command (promotion).
- Docker: try-out images are tagged `xverse-tryout/<feature>/*`; baseline tags are never rebuilt or retagged; nothing is pushed to Docker Hub.
- Runtime: the integrator and the system validator need X-Verse's fixed ports and networks. They take the run lock, and they **refuse to start if the deployed stack is running**, so a try-out never disturbs it.

Promotion later (only when you say so): push the `tryout/*` branches from the clones, or fetch them into `~/autoverse` from the clone.


## 11. Model per role

Rule: use the strongest model where an error is **expensive and hard to detect later** (requirements, architecture, tests, reviews), and a cheaper one where an error is **caught automatically** (code checked by tests, static analysis and a strong reviewer).

| Role | Model | Why |
|---|---|---|
| Interviewer, system requirements, system architect (Phase A) | **Opus** | A wrong requirement passes every later test |
| System-architecture, readiness, SW-architecture reviewers | **Opus** | Must catch what the authors missed |
| SW architect (SWE.1/SWE.2 derivation) | **Opus** | Allocates every SYS to the teams and splits shared ones; mistakes spread to every team |
| Team designer | Opus for safety-relevant or SCORE-* teams, else Sonnet | Design is the implementer's only guide |
| Team test writer | **Opus** | Tests define "correct" for the cheaper implementer |
| Team implementer | **Sonnet** | Narrow task, detailed design, tests and tools check it |
| Team fixer | **Sonnet**, escalates to Opus after 3 failed attempts (§20) | Most fixes are simple; stubborn ones need more reasoning |
| Team code reviewer | **Opus** | A different, stronger model than the implementer (separation of duties) |
| Test analyst (failure routing) | Opus | Wrong routing wastes whole loops |
| Documentation, knowledge-pack generation | Sonnet (or Haiku) | Low risk, checked by the auditor scripts |
| Integrator, validator, auditor, static analysis, guards | Scripts; LLM parts on Sonnet | Mostly deterministic |

How it is set:
- **Phase A (Claude session):** the conductor runs on Opus (`/model opus`); its subagents set `model:` in their definitions.
- **Phase B (Fabro, ACP):** one subgraph per model, each with its own `acp.command`, e.g. `acp.command="env ANTHROPIC_MODEL=claude-opus-5-5 fabro-claude-acp"` and `...claude-sonnet-5-5...` (the `ANTHROPIC_MODEL` override was verified on this host).
- Measure after the AEB pilot: if Sonnet code needs many review rounds in a team, move that team's implementer to Opus. Opus uses up the subscription's usage limits faster, so the split also keeps long unattended runs going.

## 12. Classification additions for an OEM / ASPICE assessor (v0.4, adopted 2026-10-29)

ECU is adopted (§1). The attributes and practices below are what an experienced OEM requirements manager or ASPICE assessor would also ask for. Status: **adopted** and built into the flow (§2, §3, §13); each can still be dropped.

| # | Attribute / practice | Values / content | Why an assessor asks |
|---|---|---|---|
| P1 | **Supplier acceptance status** for every incoming OEM requirement (intake step before SYS.2) | `accepted` · `accepted with comment` · `not accepted` · `not applicable` · `clarification needed`, plus supplier comment | Standard OEM ⇄ supplier ReqIF round trip in DOORS/Polarion; nothing is worked on unless accepted |
| P2 | **Requirement type** | functional · performance/timing · interface · safety · security · diagnostic · constraint | Different review and verification rules per type |
| P3 | **Cybersecurity relevance** | `CS-relevant` / no, link to TARA / cybersecurity goal (ISO/SAE 21434) | Required next to ASIL in OEM specs |
| P4 | **ASIL decomposition** when a safety requirement is split per ECU or team | e.g. `ASIL-B(D)` + independence argument | Splitting must not silently lower the ASIL |
| P5 | **Verification criteria + verification level** | acceptance criterion and the level that verifies it (SWE.4/5/6, SYS.4/5) | ASPICE 4.0 requires verification criteria with each requirement |
| P6 | **Source and rationale** | OEM document + chapter, stakeholder, regulation (e.g. UN R152 for AEB) | Upward trace beyond STK; impact analysis |
| P7 | **Release / PI and variant** | target release or Program Increment; vehicle line / configuration | Planning per team cadence; variant-specific testing |
| P8 | **Element type at SYS.3** | SW · HW · SW+HW (board, sensor) | SYS.3 allocates to all system elements, not only software |
| P9 | **Change request link** (SUP.10) | CR ID + impact analysis for every change after H1 | Changes after a baseline must be controlled |
| P10 | **Baselines** (SUP.8) | H1 = requirements baseline, H2 = release-candidate baseline, tagged locally | Reproducible states for audits |
| P11 | **Validation** (VAL.1, new in ASPICE 4.0) | PO demo in X-Verse against the stakeholder needs (STK), separate from SYS.5 | Verification proves "built right", validation proves "right thing built" |
| P12 | **Problem resolution and QA** (SUP.9, SUP.1) | every failure routed by the test analyst becomes a tracked problem; auditor reports as independent QA | Assessors check that failures are tracked to closure |
| P13 | **Owner** per requirement | team / role | Accountability in reviews |
| P14 | **ASPICE 4.0 naming** | e.g. SWE.5 = SW component verification and integration verification, SYS.4 = system integration and integration verification | Align terminology with current assessments |

## 13. Overall flow of the NIVI Factory (v0.4)

```
OEM spec / PO feature request
  │
  ▼  PHASE A — Claude session, conductor /nivi (you answer, agents draft)
  A1  constitution (once)
  A2  SYS.1 interview: needs, scenarios, stack per ECU, target HW
  A2i intake: supplier acceptance status per OEM requirement  ──► ReqIF back to the OEM
  A3  SYS.2: SYS-xx allocated to an ECU
              + type · ASIL · cyber · verification criteria/level · source · release/variant · owner
  A3q requirements-quality lint (INCOSE + EARS) ── fix until 0 errors
  A4  SYS.3: architecture, allocation.yaml (ECU confirmed, ASIL decomposition per function F-nn),
             element type SW/HW, interface contract
  A4f feature-interaction analysis (vs deployed features)   A4s cybersecurity TARA (ISO/SAE 21434)
  A5  SYS.3 ↔ SYS.2 reviewer ── GO / RETURN (max 3)
  A6  plan    A7 readiness reviewer + auditor trace v1 ── GO / RETURN
  H1  YOUR APPROVAL of the UC document v1.0 (§14) ──► baseline BL-REQ (later changes only via change request + impact analysis)
  │
  ▼  PHASE B — Fabro dark factory, unattended
  B0–B1  try-out clones + golden guard
  B2–B4  SW architect per ECU: SWE.1 derivation + SWE.2 architecture → work packages 10-teams/<ecu>/<team>
         SW-architecture reviewer GO / RETURN · auditor trace v2
  ┌──────── fan-out: one crew per ECU × team, in parallel ────────┐
  │ designer → test writer → implementer → static analysis →      │
  │ code reviewer (APPROVE / REJECT) ⇄ fixer   [SWE.3 / SWE.4]    │
  └───────────────────────────────────────────────────────────────┘
  integrator (per ECU): merge, real components, SWE.5 / SWE.6, replay bundle
  system validator (all ECUs in X-Verse): SYS.4 / SYS.5, timing, faults, regression, replay bundle
  test analyst: every failure → problem record (SUP.9) → owning ECU × team
  docs · cross-team code/safety review · auditor final trace (Excel + ReqIF) · golden guard
  B14v validation pack (VAL.1)
  H2  YOUR EVIDENCE REVIEW + VALIDATION DEMO ──► baseline BL-RC
  │
  ▼  promotion (push / merge) only on your command
```

Agent count: **16 fixed roles** (13 + requirements-intake + feature-interaction analyst + cybersecurity engineer; the linter is a script) **+ 5 per ECU × team work package**. Example: AEB with 5 work packages = 41 roles.

## 14. The Use Case (UC) specification: the single output of the SYS levels (v0.5, 2026-10-29)

Phase A (SYS.1–SYS.3) produces **one document per feature: `UC-<nnn>-<name>`** (e.g. `UC-001-AEB`). It is the full, versioned specification that is enough to build the whole feature. H1 approves a UC version; Phase B starts from it.

### 14.1 Structure

| § | Section | Content | Filled by |
|---|---|---|---|
| — | Cover / document control | UC ID, title, version, status (draft / in review / approved), owner, approvers, baseline tag | conductor |
| 1 | **Introduction** | 1.1 purpose and scope (in / out of scope) · 1.2 use-case description: actors, preconditions, main flow, alternative and exception flows · 1.3 operating conditions (speed range, weather, road) · 1.4 stakeholders · 1.5 abbreviations | interviewer |
| 2 | **Revision notes** | version, date, author, change summary, change request ID, affected requirement IDs. Every new version = new baseline | conductor (from CRs) |
| 3 | **ECUs involved** | per ECU: role in the UC, new / modified / existing (regression only), stack (S-CORE, Adaptive AUTOSAR/CAPI, RTOS, Zenoh-native, QNX…), HW or vECU / VM, platform teams (SITs, Sub Implementation Teams) | interviewer → system architect |
| 4 | **Signals involved** | signal dictionary: name, producer, consumers, type, unit, range, resolution, cycle / event, default and invalid value, timeout behaviour, ASIL, transport IDs (Zenoh key, SOME/IP service / event group / event, CAN ID) | system architect (= `interface-contract.yaml`) |
| 5 | **Functional diagram** | 5.1 block diagram: ECUs as blocks, signals as arrows, X-COM gateway in the middle (generated from §3 + §4) · 5.2 sequence diagram per scenario | system architect |
| 6 | **Functional requirements** | **one subsection per ECU** (6.1 `aeb-ecu`, 6.2 `cluster`, …); each requirement: ID, text, ECU, function ID `F-nn`, ASIL, verification criteria + method + level, source, parent STK | system requirements agent |
| 7 | **Non-functional requirements** | 7.1 timing: end-to-end and per-hop budgets · 7.2 functional safety: safety goals, safe states, fault-tolerant time interval, degradation · 7.3 cybersecurity · 7.4 performance and resources (CPU, memory, bus load) · 7.5 availability and startup time | system requirements agent + architect |
| 8 | **Diagnostics** | per ECU: monitored faults, DTCs, fault reactions, SOVD / UDS services, freeze frames, fault-injection hooks for testing | system requirements agent |
| 9 | **References** | OEM documents and chapters, standards (ISO 26262, ISO/SAE 21434, UN R152 for AEB), S-CORE docs (score-kb URLs), X-Verse guides | all (auto-collected citations) |
| 10 | **Gateway (X-COM) requirements** | routing table: every cross-ECU signal with source → X-COM → destination, protocol conversion (Zenoh ⇄ SOME/IP ⇄ CAN ⇄ serial), `mapping.json` entries, data-type and endianness conversion, rate / QoS, timeout and invalid handling, bridge instance; ECU = `xcom-gateway` (the SW architect allocates them to XV-XCOM) | system architect |
| 11 | *(added)* **System architecture** | 11.1 deployment view: which ECU runs where (board, vECU container, HPC VM), hypervisor PVM / GVM, QNX / Linux / RTOS · 11.2 network topology: Zenoh backbone, SOME/IP subnets, CAN buses, serial links, X-COM bridge instances, addresses and ports · 11.3 software stack per ECU: layers (application, S-CORE / AUTOSAR middleware, OS / RTOS, hypervisor) with the responsible team per layer · 11.4 component view per ECU: system elements (SW / HW), their interfaces (§4 IDs) and which §6 requirements each element realises · 11.5 dynamic view: startup sequence, fault-reaction and degradation sequences · 11.6 architecture decisions: decision, alternatives, rationale (ADR style) | system architect |
| 12 | *(added)* **Operating modes and lifecycle** | power and vehicle modes, startup / shutdown order, behaviour per mode, feature on/off conditions | system requirements agent |
| 13 | *(added)* **Verification and validation plan** | per requirement: test level (SYS.4 / SYS.5), CARLA scenarios with parameters, pass criteria, VAL.1 demo script for the PO | system requirements agent → system validator |
| 14 | *(added)* **Assumptions, open points and TBDs** | each with owner and due date; must be empty or explicitly accepted before H1 | readiness reviewer checks |
| 15 | *(added)* **Traceability summary** | generated: STK → SYS → ECU section → (later) SWR, test; coverage figures | ASPICE auditor |
| A | *(appendix)* Classification legend | the four tags and all codes | generated |
| B | *(appendix)* OEM requirement acceptance | intake status per OEM requirement (A2i) | requirements-intake agent |
| C | *(appendix)* **Feature-interaction analysis** | conflicts found with deployed features, decisions, resulting requirements (A4f) | feature-interaction analyst |
| D | *(appendix)* **Threat analysis (TARA) summary** | assets, threat scenarios, attack paths, risk ratings, cybersecurity goals (A4s) | cybersecurity engineer |

### 14.2 Rules

- **No multi-ECU tag.** A requirement lives in exactly one §6 ECU subsection. A function that spans ECUs (e.g. "warn the driver") is written as one requirement per ECU plus a §10 gateway requirement for every signal crossing X-COM, all linked by the same function ID `F-nn`.
- **X-COM is treated as an ECU** (`xcom-gateway`) with its own §10, so routing is specified, owned (XV-XCOM) and tested like any other function.
- **Consistency checks** (system-architecture reviewer and readiness reviewer):
  - every ECU in §3 has a §6 subsection and appears in §5;
  - every signal in §4 has a producer and at least one consumer requirement, appears in §5, and has a §10 entry if it crosses ECUs;
  - every timing budget in §7.1 adds up end to end;
  - every requirement has a §13 verification entry;
  - §14 is empty or accepted;
  - the §11 architecture matches §3–§6: every ECU is deployed somewhere (11.1), every cross-ECU signal has a network path (11.2), every §6 requirement is realised by a system element (11.4), and every layer has an owning team (11.3).
- **§5 vs §11:** §5 shows *what* flows between ECUs (logical); §11 shows *how* it is built and deployed (physical, software stacks, components). The SWE.2 architecture of each ECU in Phase B refines §11.4 and lives in the team folders, not in the UC.
- **Diagrams** are kept as sources (draw.io / Mermaid / PlantUML) in `03-system-architecture/diagrams/` and embedded as rendered images; where possible they are generated from the parsed UC tables (ECUs, signals, allocation, topology), so they cannot drift from the requirements.
- **One source, several outputs (v0.6).** The UC **Markdown** file is the source: you preview it directly. Every requirement and signal is written in a fixed Markdown block (§17.2) that scripts parse, so the generated YAML, Excel and ReqIF (one module per UC section) always match it. Word/PDF are exports for reading.
- **Versioning.** UC v0.x = draft; H1 approves v1.0 (= baseline `BL-REQ`). After that every change goes through a change request, a new version and a §2 revision note.
- **Phase B input.** The SW architect derives SWRs per ECU from §6 / §7 / §8 / §10, builds the work packages per ECU × team, refines §11.4 into the SWE.2 architecture per ECU, and takes §13 as the start of the SYS.4 / SYS.5 test specification.

### 14.3 Location

`specs/NNN-<feature>/UC-NNN-<feature>.md` (source) and `UC-NNN-<feature>.docx` / `.pdf` (exports). The folders 01–04 hold supporting material (interview log, lint and review reports, diagram sources, generated contract).

## 16. Adopted additions (2026-10-29): quality linter, feature interaction, cybersecurity

Adopted: requirements-quality linter, feature-interaction analyst, cybersecurity engineer. **Safety engineer (ISO 26262 HARA, safety concepts, FMEA / FTA, safety case): future work, not now.** **Update 2026-11-02: the cybersecurity engineer (A4s, TARA) is future work too.** The NIVI Factory is a PoC run on a personal subscription. The agent file stays, but `/nivi` does not run it, and UC §7.3 and Appendix D state "future work". ASIL stays as an attribute only, and the risk table flags that no safety case is produced yet.

### 16.1 Requirements-quality linter (A3q; also on SWRs in B2)

A script with rule IDs, so results are repeatable; an LLM only suggests rewrites, and the author agent applies them.

| Rule group | Checks (examples) |
|---|---|
| **EARS pattern** | Each requirement matches one template: ubiquitous "The <ECU> shall …" · event "When <trigger>, the <ECU> shall …" · state "While <state>, …" · unwanted behaviour "If <fault>, then the <ECU> shall …" · optional "Where <feature>, …" · complex combinations |
| **INCOSE quality rules** | exactly one "shall" · one requirement per statement (no "and / or" bundles) · active voice with a named subject (the ECU of its §6 section) · no vague terms (*fast, appropriate, user-friendly, sufficient, as possible, etc., normally, approximately*) · no "should / may / will" · no open lists ("including but not limited to") |
| **Verifiability** | numbers carry units and tolerances · timing has a reference point (from trigger X to output Y) · ranges match the §4 signal definition · a verification criterion and method exist |
| **Consistency** | signal names and IDs exist in §4 · the subject ECU equals the §6 section · function ID `F-nn` exists · no duplicate or contradictory requirements (same signal, different values) |

Output `lint-report.md` (error / warning per rule); errors block A5. The same rules run on derived SWRs in Phase B (B2 → B3).

### 16.2 Feature-interaction analyst (A4f)

Input: the UC (§3, §4, §6, §10, §12) and a **registry of deployed features and signals**, seeded from `autoverse/UseCases/*.xlsx` (interface lists, message maps), `mapping.json` and `signals_config.json`.

Checks:
- **Signal ownership:** every signal has exactly one writer; a new writer to an existing signal is a conflict.
- **Actuator arbitration:** every request to an actuator (brake, torque, steering, HMI warning slot) has an arbitration rule against existing requesters. AEB pilot: AEB vs cruise control vs driver brake.
- **Mode conflicts:** the feature's active modes vs other features' modes (e.g. AEB active while cruise control holds speed).
- **Resource conflicts:** bus load, Zenoh / SOME/IP bandwidth, CPU on shared ECUs or VMs.
- **HMI conflicts:** warning priorities on the cluster.
- **Regression scope:** which existing use cases must be retested in SYS.5.

Output: UC Appendix C (conflict, decision, owner) and proposed arbitration / ownership requirements for §6 and §10 (the authors accept or RETURN). Unresolved conflicts block A5.

### 16.3 Cybersecurity engineer (A4s; Phase B follow-up)

Phase A, per ISO/SAE 21434:
1. assets (signals, keys, configurations, the X-COM gateway, OTA and diagnostic channels);
2. threat scenarios per interface (STRIDE);
3. attack paths and feasibility, impact rating, risk level;
4. cybersecurity goals and **security requirements**: §7.3, plus §6 / §10 where functional (e.g. message authentication or rate limiting on the gateway, diagnostic access control);
5. classification: requirement type `security` and ECU; the SW architect allocates it to SCORE-SEC on an S-CORE ECU or to XV-XCOM on the gateway.

Output: UC Appendix D (TARA summary); every risk above the threshold has a goal and a requirement, or an accepted rationale.

Phase B: security requirements flow to the owning teams like any other SWR, and the cybersecurity engineer adds **security test cases** to the system validator's SYS.5 set: malformed and fuzzed inputs on X-COM, authentication failures, replay attempts, diagnostic access without rights. Static analysis (gitleaks, trivy) already covers secrets and image CVEs.

### 16.4 Future work

| Item | Note |
|---|---|
| **Safety engineer** (ISO 26262) | HARA → safety goals, functional / technical safety concepts, FMEA / FTA, ASIL decomposition review, safety case at H2 |
| Other proposals not yet adopted | Change-impact agent (incremental runs), release / SBOM manager, target-readiness (QNX / MCU cross-build), ASPICE mock assessor, OEM liaison, retrospective agent, AI-usage / data-classification clearance |

## 17. Markdown as the source; one requirement document per team (v0.6, 2026-10-29)

### 17.1 Two kinds of requirement documents, both Markdown

| Document | Level | Owner | Content |
|---|---|---|---|
| **`UC-NNN-<feature>.md`** | System (SYS.1–SYS.3) | Phase A agents, approved at H1 | The whole use case (§14): preview it as the system input |
| **`TRS-<ecu>-<team>.md`** (team requirement specification), one per ECU × team | Software (SWE.1, refined in SWE.2) | Written by the SW architect at B2, reviewed at B3, then owned by the team | Everything that team must deliver, with full classification |

### 17.2 Requirement block format (same in UC and TRS)

Every requirement is a heading plus an attribute table, so it previews well and scripts parse it reliably:

```markdown
#### SWR-21 — Publish AEB warning event
| Attribute | Value |
|---|---|
| ECU | aeb-ecu |
| Component | S-CORE communication (mw::com) |
| Responsible team | SCORE-COM |
| Type | functional |
| ASIL / cyber | QM / CS-relevant |
| Parent | SYS-07 (UC-001 §6.1) · function F-03 |
| Verification | T · SWE.5 · ITC-12 |
| Status | approved |

**Requirement:** When the AEB decision changes to WARN, the aeb-ecu shall publish `aeb_warning` within 10 ms.
**Rationale:** Cluster warning budget 100 ms end to end (UC §7.1).
```

The linter (A3q) also checks the block format: a malformed block is a lint error, so parsing never silently drops a requirement.

### 17.3 Structure of a team requirement specification

| § | Section | Content |
|---|---|---|
| — | Cover | `TRS-<ecu>-<team>`, version, status, team, parent UC and version |
| 1 | Scope | what this team delivers on this ECU; out of scope |
| 2 | Revision notes | own versioning: a new version when the UC changes (change request) or the derivation changes |
| 3 | Classification summary | ECU, layer, responsible team, stack; requirement counts by type and status |
| 4 | Allocated system requirements | SYS-xx allocated as-is to this team, **copied read-only** from the UC with source version and checksum; a script refreshes them, and edits here are rejected |
| 5 | Derived software requirements | SWR-xx owned by this team, each with the full classification and its parent SYS-xx |
| 6 | Interfaces | the team's slice of UC §4 / §10: signals provided and consumed, with IDs |
| 7 | Non-functional slice | timing budgets for this team's hops, security requirements, resource limits |
| 8 | Diagnostics slice | the team's faults, DTCs, reactions |
| 9 | Verification | each requirement → unit / integration test IDs and level |
| 10 | Traceability | parents up (SYS, UC section, function F-nn), children down (design, code, tests); generated |
| 11 | Open points | must be empty before the team run exits |

### 17.4 Rules

- **Each requirement is owned in exactly one file:** SYS-xx in the UC, SWR-xx in its TRS. A TRS shows allocated SYS-xx as read-only copies with source version + checksum; the auditor flags any copy that differs from the UC.
- **Versions:** the UC and each TRS have their own version and revision notes. A UC change runs change impact (which TRS files are affected) and bumps only those.
- **The team crew reads only its TRS** (plus the knowledge pack). That is its complete, classified input.
- **Round-trip check:** Markdown → generated YAML → re-rendered Markdown must match the source, so the parser can never drop or alter a requirement. ReqIF changes coming back from Polarion / DOORS are imported into the Markdown, never edited in the generated files.
- **Templates:** `~/xverse-factory/templates/spec/UC-000-TEMPLATE.md` and `TRS-TEMPLATE.md`.
- **Previews:** both files preview directly (VS Code, GitHub, any Markdown viewer); Word / PDF exports are for people outside the repo; ReqIF modules (one per UC section and one per TRS) are for Polarion / DOORS / DNG.


## 18. From design to pilot: right-sizing, factory evaluation, independence, accountability (v0.7, 2026-10-30, proposed)

Answers to an honest review of the design against Anthropic's published agent guidance (start simple; workflows before autonomous agents; evaluate the system, not just its outputs).

### 18.1 Roles are not running agents; the token cost is in the loops

"41" counts **roles** (prompts), not sessions running at once. The cost of a run is roughly *invocations × context size × loop rounds*. The expensive parts are implement/fix loops with large contexts and reviewers re-reading whole repos, not the number of role names. Levers:

| Lever | Rule |
|---|---|
| Scripts before LLMs | Build, unit tests, static analysis and contract checks run first; the code reviewer only sees diffs that already pass them |
| Small, fresh contexts | Every node starts a fresh session with only its inputs: crew = TRS + knowledge pack; reviewer = TRS + diff, never the whole repo or a long transcript |
| Pre-built knowledge packs | Built once per ECU × team from the KBs and reused; no repeated RAG dumps per call |
| Model tiering | Opus where errors are expensive (§11); Sonnet for code; **Haiku** for docs, log summaries and first-pass failure triage |
| Loop caps and escalation | 3 review rounds, 5 fix rounds, then a human node, never an endless Opus loop |
| Concurrency cap | At most **2 crews in parallel** (configurable); the rest queue. Keeps unattended runs under the subscription usage limits; long runs overnight |
| Incremental reruns | Change impact reruns only affected TRS packages; replays (§8.4) call no LLM |
| Budget kill switch | Per-run budget of LLM node visits; the run pauses at a human node when it is reached |

**Fewer LLM roles in the full design (proposed):**
- **Merged crew, 5 → 3 roles:** test writer (Opus), builder = designer + implementer + fixer (Sonnet, escalates to Opus), code reviewer (Opus). A separate designer only for large or SCORE-* packages (> 10 SWRs).
- **Scripts with an LLM only on failure:** ASPICE auditor, integrator and system validator harnesses.
- **Template-driven docs** on Haiku.

Full AEB with 5 packages: **13 LLM roles + 3 per package = 28**, instead of 41 (the 13: interviewer, intake, system requirements, system architect, feature interaction, cybersecurity, A5 and A7 reviewers, SW architect and reviewer, test analyst, cross-team reviewer, docs on Haiku). Of these, at most 2 crews (6 roles) run at the same time.

### 18.2 Staged rollout: widen only on evidence

| Stage | Scope | LLM roles | Switched on | Exit criterion to widen |
|---|---|---|---|---|
| **S0 vertical slice** | One small UC (one AEB signal end to end), **one ECU × team** package. Recommended: `xcom-gateway / XV-XCOM`, which has existing C++ code, tests and a known-good fix history | **7**: spec author (your session), combined spec reviewer, SW architect, SW reviewer, test writer, builder, code reviewer | Linter, contract validator, auditor, golden guard, static analysis, integrator + validator harnesses, replay (all scripts) | Hidden acceptance tests green, trace 100 %, usage and time measured, golden guard clean |
| **S1 one ECU** | All teams of one ECU (e.g. `aeb-ecu`) | ~12 + 3 per team | Feature-interaction analyst, cybersecurity engineer, test analyst, separate A5/A7 reviewers | Per-package first-pass yield and usage stable; factory evals (§18.3) pass |
| **S2 full AEB** | All ECUs, 5 packages | 28 (max 6 crew roles at once) | Cross-team reviewer at H2 | KPIs vs baseline (§18.5) |

### 18.3 Testing the factory itself (factory evals)

Location: `~/xverse-factory/evals/`, run in try-out clones (golden rule). Run on **every change** of prompts, models, Fabro version or knowledge packs; results kept per factory version.

- **Golden set from features already built by hand in X-Verse** (known-good behaviour):
  - fault simulation: speed-publish inhibit ("I" key) with its DTC;
  - a Zenoh ⇄ SOME/IP signal route (the bridge event-group case);
  - a CARLA signal to an ECU (guide 07).
  For each, you approve a **reference UC** once.
- **Phase A eval:** replay a recorded interview transcript → compare the produced UC with the reference: requirement coverage, classification (ECU per SYS; component and team per SWR), lint errors, §14 consistency checks.
- **Phase B eval:** give the reference UC → the crews build → **hidden acceptance tests** the crews never see decide pass / fail. This is the objective score.
- **Seeded defects:** inject known bugs into specs and code and measure the reviewers' catch rate per reviewer role.
- **Metrics per eval run:** pass rate on hidden tests, classification accuracy, trace coverage, loop rounds, LLM node visits / usage, wall time, human interventions.
- LLM-graded rubrics (e.g. requirement wording) are calibrated against your own grading on a sample before they count.

### 18.4 Independent evidence (reviewer blind spots)

A Claude reviewer checking Claude output shares its blind spots. So:
- **Objective evidence first:** hidden acceptance tests, **mutation testing** of agent-written tests (Mull for C++, cargo-mutants for Rust, mutmut for Python; minimum mutation score per team), coverage, static analysis, system validator in CARLA.
- **Make the reviewer as independent as possible:**
  - a different model from the author (Opus vs Sonnet);
  - a fresh context without the author's reasoning, seeing only the spec and the diff;
  - checklist-driven, with every finding citing a requirement ID;
  - catch rate measured with seeded defects (§18.3).
- **In the ASPICE record,** LLM reviews are marked *supporting*. Independent verification evidence = tests, tools and human approvals (H1, H2).

### 18.5 Measuring the speed claim

- Fabro and the conductor log per node: wall time, model, loop rounds and usage where Claude Code reports it. The gates log the human minutes spent at H1 and H2. Everything goes to a "Factory metrics" sheet in `traceability.xlsx`.
- **Baseline:** the effort of comparable hackathon work (PR history), estimated with the team.
- **Reduce the human bottleneck:** the conductor prepares an H1 / H2 review pack (what changed, top risks, open points, evidence summary), so reviews are short.
- "~10×" stays a labelled hypothesis until S2 numbers exist.

### 18.6 Accountability and tool confidence

- **A named human owner signs every baseline:** you as PO for BL-REQ (H1) and BL-RC (H2), plus a named package owner per TRS (one person may hold several in the pilot). Every generated work product records the agent role, model, prompt version and factory version, and is marked *AI-assisted, human-approved*.
- **The factory is under configuration management** (SUP.8): prompts, workflows, scripts and knowledge packs are versioned and tagged in `~/xverse-factory`. The factory eval results (§18.3) are the validation evidence for each factory version.
- **ISO 26262-8 §11 tool classification of the factory itself:**
  - it can introduce errors (TI2);
  - the aim is high error detection (TD1/TD2) through independent tests, tools and human approval, giving TCL1 or a TCL2 argument backed by validation of the tool (§18.3);
  - this is needed only once safety work starts (future work).
- **Data use:** confirm that the internal Capgemini material may be processed with the Claude subscription (AI-usage / data-classification clearance, §16.4), before the pilot.

## 19. One entry command: `/nivi` (v0.8, 2026-10-30, proposed)

The user types one command with free text. The factory works out whether it is a new feature, a change to a feature it already built, or a problem, and drives every step. It stops only where a human is needed.

```
/nivi "<what you want, in your own words>"

 0 TRIAGE ── reads the text + feature registry ──► NEW feature | CHANGE to UC-nnn | PROBLEM | QUESTION (→ /xverse-ask)
   └─ echoes its understanding, you confirm once ("yes" / correct it)
 1 WORKSPACE ─ NEW: tryout-create        CHANGE/PROBLEM: same workspace, branch from the feature's last baseline
 2 PHASE A ─── NEW: A1 → A2 interview (only gaps the text leaves open) → A2i → A3 → A3q → A4 → A4f → A4s → A5 → A6 → A7
               CHANGE: impact analysis (trace: SYS, signals, TRS, tests) → targeted questions → UC v1.x + CR + §2 note
                       → lint / interaction / TARA on the delta → delta review → A7
   └─ H1: you approve the UC version (BL-REQ)
 3 PHASE B ─── Fabro starts automatically: NEW = all ECU × team packages; CHANGE = only affected TRS packages
               integrator + validator: the feature's tests + regression of every touched ECU
   └─ H2: you review the evidence pack + demo (BL-RC)
 4 PROMOTE ─── only on `/nivi promote <feature>` and your explicit yes
```

| Command | Purpose |
|---|---|
| `/nivi "<text>"` | Start: new feature, change or problem, from free text |
| `/nivi status [feature]` | Where every request is: state, current step, open questions, quota used |
| `/nivi resume <request>` | Continue after a break or a human node |
| `/nivi approve <request>` | H1 or H2 approval (records name, date and baseline) |
| `/nivi replay <run-id>` | Replay recorded tests (§8.4) |
| `/nivi promote <feature>` | Push or merge, only with your explicit confirmation |

**Request types:**
- **New feature:** a full Phase A, then Phase B for all packages.
- **Change:** a change request `CR-nnn` against an existing UC. Only the delta is specified, reviewed and rebuilt; unaffected TRS files keep their version; the regression scope comes from the trace.
- **Problem:** a problem record `PR-nnn` (SUP.9). The test analyst reproduces it in the try-out (replay or a new test). If the requirement is wrong, it becomes a change; if the code is wrong, it goes to the owning team's fix loop with a new regression test.

**Feature registry** (`~/xverse-factory/registry/features.yaml`): per feature, the UC ID and version, the baselines, the workspace path, the ECUs and packages, the state, and the open CRs and PRs. Triage matches free text against it (feature names, signals, ECUs).

**Request states:** intake → clarifying → specifying → H1 → building → verifying → H2 → baselined → promoted. They are stored in `requests/<id>/state.yaml`, so every step is resumable.

**Human touchpoints:** confirm the triage, answer the interview gaps, H1, H2, promote. Everything else is automatic, with the S0 → S2 limits (§18) and the golden guard before and after each run.

**Examples:**
- `/nivi "AEB: warn the driver on the cluster when TTC < 2.5 s and brake automatically below 1.5 s if the driver does not react"` → NEW
- `/nivi "AEB warning should also show on the HUD"` → CHANGE to UC-001 (adds HUD consumer; affects UC §3, §4, §6, §10; packages xcom-gateway/XV-XCOM + vehicle HMI)
- `/nivi "AEB warning flickers around 10 m"` → PROBLEM → PR-001

## 20. A factory that learns: journal, escalation, lessons (v0.8, 2026-10-30, proposed)

"Learning" here means **curated memory and routing statistics outside the model**. The model weights do not change. Every improvement is evaluated and approved before it is used, so the factory improves without drifting. This is also ASPICE PIM.3 (process improvement) with evidence.

### 20.1 Journal (automatic, append-only)

`~/xverse-factory/journal/YYYY-MM.jsonl`: one line per task attempt, written by the Fabro hooks and the conductor.

| Field | Example |
|---|---|
| run, request, feature | `run-0007`, `REQ-003`, `UC-001` |
| package, task class | `xcom-gateway/XV-XCOM`, `someip-route` (classes: someip-route, zenoh-key, score-mwcom, cmake, unit-test, uc-section, …) |
| role, model, attempt | `builder`, `claude-sonnet-5-5`, `2` |
| outcome, failure category | `fail`: `compile` · `test` · `static` · `review-reject` · `timeout` · `budget` |
| cost | LLM node visits, usage where reported, wall time |
| summary | what failed, what fixed it, the reviewer findings (IDs) |

### 20.2 Escalation ladder (per task)

```
Haiku (docs, summaries only) ─► Sonnet: up to 3 attempts ─► Opus: up to 3 attempts ─► human node (/nivi resume)
```
- An attempt fails when the build, tests, static analysis or the code reviewer fail. The next attempt always gets the previous failure as input.
- **Adaptive start tier:** if the journal shows Sonnet solving a task class in fewer than 50 % of its last 5 or more tasks, that class starts directly on Opus, so quota is not wasted on attempts likely to fail. Every 10th task of such a class tries Sonnet again, so the rule can be relaxed when models improve.
- Opus-only roles (spec, architecture, test writer, reviewers, §11) do not step down.

### 20.3 Lessons (curated, scoped)

`~/xverse-factory/lessons/<team-or-topic>.md`: short entries, each with:
- **evidence:** journal references;
- **scope:** team, task class or stack;
- **status:** proposed / approved / retired.

Example: "SOME/IP routes: event_group must equal the eventgroup the consumer subscribes to, else delivery is silently dropped (journal run-0003, run-0005)."

Approved lessons go into the knowledge pack of matching packages only, never into every prompt.

### 20.4 Retrospective agent (after each run / H2)

Reads the journal and proposes a **factory change proposal**: new lessons, routing-rule changes, prompt edits, new linter rules or reviewer checklist items, new regression tests, and KB or guide gaps.

```
journal ─► retrospective agent ─► change proposal ─► factory evals (§18.3) ─► you approve ─► new factory version (tag)
```

### 20.5 Guardrails

- **No self-modification during a run.** Prompts, rules and lessons change only between runs, as a new factory version.
- **Evaluated before use:** a change ships only if the factory eval scores do not drop. A lesson that does not improve the metrics is retired.
- **Bounded authority:** lessons never override the UC, the constitution or the golden rule. Every lesson cites evidence.
- **Clean, traceable journal:** no secrets or customer data in it, and every artifact records the factory version that produced it (SUP.8).

## 21. Token discipline (v1.0, 2026-11-02, built in factory v0.3.0)

**Measured on REQ-001 (AEB), 2026-11-01:** Phase A (the `/nivi` conductor session) used 56 M context tokens over 324 turns, because the conductor wrote the 136 KB UC itself and its context grew to 367k tokens. On top of that, its subagents used 30 M; A4f alone took 14 M and 116 turns, searching for signals. In Phase B, B2 used 10.4 M context and 170k output tokens in one 98-turn session, writing TRS files for all 11 packages when S0 builds one. It also lost turns on blocked commands. The run hit the 5-hour subscription limit in the next step.

**Principles** (Anthropic, *Effective context engineering for AI agents* and *Building effective agents*): the smallest high-signal context; just-in-time retrieval by pointer; subagents with a clean context that return condensed results; scripts for everything deterministic; the cheapest model and effort that does the job.

| Cut | Where | How |
|---|---|---|
| The conductor never holds the UC | Phase A | `nivi-uc-writer` writes and fixes the UC in a fresh context and returns ≤ 12 lines. The conductor uses `uc_tools.py stats/index/blocks`. Agents receive paths, not contents. Analysts and reviewers write their own output files and return summaries. `/clear` at H1. |
| UC size budget | Phase A | ≤ 70 KB (`uc_tools.py stats` flags OVER BUDGET). One SYS per testable behaviour; merged families; one-line rationales; diagrams and appendices as tables. |
| Signal catalog | A4, A4f, A5, B2, B3 | `~/xverse-factory/cache/catalog/signal-catalog.json/.md`, generated from `message_map.xlsx` and the bridge configs, with used and free IDs and the cases where the sources disagree. CHK-20 checks collisions by script. |
| Models and effort | all | A4f, A4s and A7 on Sonnet; test writer on Sonnet (Opus on rework); `--effort` per role. |
| Delta reviews | A5, A7, B3, C6 | Round 2 and later get the previous review plus the diff only. Only majors cause RETURN. |
| Mechanical work scripted | B2 | Package allocation seeded from the classification. TRS skeletons with the §4 copies and checksums are generated. `phaseb.py check-arch` is allowed for agents. |
| Stage scoping | B2 | TRS, contract and harness only for the in-stage packages. The rest get an allocation only. |
| Split sessions | B2 | Architect (decisions) → one TRS writer per in-stage package, each with its own brief. |
| Lean crew briefs | B5 | TRS without §4 (45k instead of 77k characters for AEB). |
| Verified bench template + runbook | B13 | `templates/system/zenoh-someip/` (from self-test v2). Demo sources only at B14, on demand. |
| Run meter and budget | Phase B | Turns, context and output tokens per session in `events.log`; human node `token-budget` at `limits.max_context_tokens`. |

### 21.4 Shorter sessions (factory v0.4.0, 2026-11-02)

Cost of a session ≈ turns × context, and the context grows on every turn. So the cuts below aim at fewer and shorter turns, not at sharing more context. A shared live memory loaded by every agent would cost more, not less.

| Cut | How | Quality guard |
|---|---|---|
| Thin S0 slice | `check_packages`: an S0 in-stage package with more than `s0_max_sys` (12) SYS is an error. The architect keeps the thinnest end-to-end path and defers the rest to `<key>#S1` | Scope unchanged: the deferred SYS stay allocated and are built in S1 with the same gates. The contract lists the deferred signals (`stage: S1`) so S1 extends instead of reworking |
| Turn cap + continuation | `TURN_CAP` per role (`--max-turns`, 35–40) plus a soft rule to stop cleanly with `status: continue`; `Run.llm_c` starts up to 3 fresh sessions from the handoff, the facts file and the work on disk; no attempt is consumed | Stops only at a clean point (soft rule); the hard cap leaves the work on disk, and the continuation lists the uncommitted files |
| Repo card | `repo_card()` regenerated for every crew brief: harness build/test, Bazel/CMake targets, existing test names, declared API with lines, files | Generated from the clone, never stale |
| Shared facts | `10-teams/shared/facts.md`, appended by any writing role, included in crew briefs | Facts only, no opinions or progress |
| UC budget | 70 KB is a target that warns, not a cut: the UC writer never drops or blurs a need to meet it | A5/A7 coverage reviews |
| Interface-first red (v0.4.1) | The test writer writes the API skeleton (declarations and stub bodies) as well as the tests; `red_without_build()` rejects a red caused by a build or load failure. On AEB, frozen tests that did not compile cost the builder 79 turns and 8.9 M tokens, plus 2 returns to the test writer | The tests stay frozen; the builder may extend the skeleton but keeps the signatures |
| Cheaper retries (v0.4.1) | Test-writer fixes on Sonnet (Opus after 2 failed rounds); system validator Sonnet → Opus; harness retries network failures twice; a network red check goes to a human node | Code review stays on Opus (its REJECT on AEB found a real data race) |

### 21.5 Fast harness check (factory v0.5.1, 2026-11-02)

Measured on AEB (S-CORE, Bazel). Each `harness.py check` took about 17 min: a full `bazel build` inside `docker build` after `COPY . .` (no cache, ~7.5 min), then the export of a 20+ GB image (7–10 min). A harness file can now declare `check: {mode: mount}`. The check then uses:
- a base image (toolchain only), built once per Dockerfile hash;
- the working tree, copied in from a read-only mount;
- a persistent per-feature cache volume `xvt-<feature>-<image>-cache`, which also holds the Bazel binary through `BAZELISK_HOME`;
- the build run with network, and the test run with `--network none`;
- a host `flock`, so only one build runs per volume.

Results: the cold check took 11 min (it fills the cache); a warm check takes 13 s to build and about 2 min 20 s to test, instead of about 17 min. No image is written per check. `harness.py build` (B11 integration images) is unchanged.


### 21.6 Thin system level and fast lane (factory v0.7.0, 2026-11-03)

**Why.** AEB (UC-001) had 99 SYS for 133 SWR, nearly one to one: the same detail was written, reviewed and traced at both levels. §13 had 91 one-per-requirement system tests, and 84 of them needed CARLA, so they never ran. Phase B token shares measured on AEB: builder 32 %, SW architect 28 %, test writer 13 %, code reviewer 10 %, architecture reviewer 9 %, system validator 7 %. Removing the system level or the validator would save little and lose the cross-ECU contract, the classification parent, a reviewable H1 and the ASPICE claim. So the system level stays, but thin.

| Change | Where | Rule |
|---|---|---|
| Thin profile | UC template control row `SYS profile \| thin` | only behaviour visible at the vehicle / ECU boundary; detail goes to the team SWRs |
| Caps | `uc_tools.py check` CHK-22 / 23 / 24, `config.yaml thin:` | ≤ 8 SYS per ECU (gateway excluded), ≤ 30 SYS in all, ≤ 15 §13 rows; errors in the thin profile, warnings for older UCs |
| Scenario tests | template §13, CHK-25, system-validator role | rows `SYS-T-nn` with "Requirements covered"; prefer SYS.4 replay; SYS.5 only where vehicle dynamics matter |
| Software words | CHK-26 (warning) | `file.cpp`, `function()`, thread, struct … in a SYS |
| Gateway | template §10.2 | one requirement per bridge instance naming its §10.1 rows |
| Derivation | `roles/trs-writer.md` | in the thin profile the TRS writer derives the internal behaviour from SYS, §7, §12 and §14 "for SWE.1" rows |
| Review | `nivi-sys-reviewer` point 8 | internal detail at SYS is a minor finding; only missing boundary behaviour adds a SYS |
| Fast lane | `/nivi` §5, `scripts/fastlane.py`, readiness reviewer fast-lane mode, uc-writer task `trs` | a CHANGE/PROBLEM confined to one built team package with the UC unchanged skips the UC edit, A5, A7 and H1; it still gets tests, code review, integration, system tests and H2 |

`fastlane.py check REQ` is the deterministic gate: the UC and the architecture (packages, contract, §03) are unchanged since the latest `BL-*` tag, the TRS changes belong to exactly one package, that TRS lints clean, the package is `done` in Phase B, and no run is active. Tested on a throwaway repo: no change → NO; one TRS edited → OK; UC edited → NO; package not built → NO.

Expected effect for an AEB-sized feature: ~25–30 SYS instead of 99, ~12 scenarios instead of 91 rows, a UC of ~30 KB instead of 138 KB (it is read by every later agent), and a shorter architect session. Not measured yet: the first thin UC will show it.

### 21.7 Lean briefs, journal queries and model routing (factory v0.7.1, 2026-11-03)

**Measured (AEB, 30 Phase B sessions):** about 90 % of each session's context is cached re-reads, so cost ≈ turns × context size. A session starts at ~11–12 k tokens (Claude Code prompt + 6 tools + role) and grows to ~52 k. Half of all tool-result text the agents pulled in (943 k of 1.93 M characters) was **their own brief**, read whole (≈ 50 KB, ~13 k tokens) and then re-read on every later turn. Within a brief: code excerpts 12 KB, contract YAML 8 KB, full SWR text 9 KB, facts 4 KB.

| Change | Rule | Effect (measured on AEB briefs, before step-specific sections) |
|---|---|---|
| Lean brief | the brief keeps the SWR **index** (ID · parent · verification · title), TRS §6/§9, contract IDs, `file:line` hits, repo card, latest 8 facts, handoff; the full TRS, contract YAML, code excerpts and all facts go to `<brief>.ref.md` with `Read offset/limit` pointers | SCORE-COM 45 → 12 KB (−73 %), sw-app-adas 67 → 34 KB (−50 %) |
| Journal | `scripts/notes.py q --ws <ws> <words>` returns matching lines from shared facts, team `knowledge.md` and handoffs with `path:line`; `notes.py add` records a fact; on the allowlist of every role | agents ask instead of searching or carrying |
| Config crew | a package whose owned files are all configuration (`is_config_package`) gets one Sonnet session (low effort) that writes config + tests and runs the harness to green, then code review; after 2 failed rounds the normal TDD crew | AEB S1 spent 6 test-writer sessions (3.3 M) on two config packages |
| Reviewer routing | code reviewer on Sonnet for config packages, diffs ≤ 200 changed lines (`limits.small_diff_lines`) and delta rounds; Opus for larger logic diffs | review cost about halved for those packages |
| Runtime step | when later-delivery ECUs are not built, or the existing demo would be refused, the B14 question says so and lists **Skip** first | saves the demo writer's ~1.5 M when the tests cannot pass |

The config crew trades the independent test writer for cost. The guard is the code reviewer, which must check that `tests.yaml` maps every SWR to a test that checks the required value. A missing or hollow test is a major finding.

### 21.8 Per-requirement test results (factory v0.7.5, 2026-11-04)

Script only, no LLM. `scripts/results.py` parses JUnit as XML from the latest integration run of each repo and the latest crew build of each package, and links every `tests.yaml` entry to its result, by test case name or, for a test file that runs as one whole Bazel target (py_test / sh_test), at target level (marked). B17 (trace v2) and the board's Kanban use it. Root cause of the AEB "unknown" results: the old regex read `classname=` as the test name. On AEB: 62 SWRs pass, 8 partly not run, 4 not run, 0 fail (before: 110 gaps, all "no result"). The "not run" ones are the container tests (`container/ITC-*.sh`) of SCORE-COM / SCORE-LCM: written, but no harness or integration step runs them.

### 21.9 Company flow, ECU bench tests and autonomy (factory v0.8.0, 2026-11-04)

**Delivery flow** (`config.yaml flow`, per request `requests/REQ/settings.yaml`, or the board's Modes tab):

| Flow | How the software side of the one V-model is cut | Fixed passes (architecture review, integration, system tests, H2) |
|---|---|---|
| **company** (default) | spec + interface contract frozen at H1 (the OEM's part); the teams of every impacted ECU build in parallel against the contract (the suppliers); each ECU signs off automatically when its integrated image is green (B11, `ecu_signoff` in state); one system integration (ECU bench tests + SYS.4 + SYS.5) and one H2 | 1 |
| increments | S0 app → S1 one ECU → S2 all ECUs, each increment with its own B2…H2 (`phaseb.py widen`) | 3 |

**Note for the future (when more tokens are available):** the increments flow S0 / S1 / S2 stays implemented and selectable. It costs about **3–5 M tokens more per increment** (measured on AEB S1: architect 1.7 M plus 2 architecture reviews 1.7 M, plus integration and system fixes). In exchange it gives working end-to-end feedback earlier. Use it for a stack or ECU the factory has never built (as a one-ECU pilot), or when quota is not the constraint. To switch: `flow: increments` and `stage: S0` (or choose it in the Modes tab before step 5; the flow of a request is fixed once packages.yaml exists).

**ECU bench tests** (`ecu_bench_tests`, B13): `tests.yaml` entries under `*/container/*` start the ECU's containers or probe live SOME/IP, so they run on the isolated bench while it is up, with the system tests' OUT / COMPOSE / PROJECT contract, the BAD_SCRIPT check and the run lock. Results go to `results/container.xml` (JUnit) for the trace and the Kanban. A failure is a visible trace gap at H2, never an LLM routing loop: no tokens. On AEB these 12 tests had never run (one is static and passes when run by hand).

**Autonomy** (`autonomy: human | autonomous`): human (default) asks the PO at every human node. autonomous answers with a scripted policy, no LLM: one automatic answer per node per run (`AUTO_MAX`), never "Accept …" (unreviewed work) or a CARLA run; B14 → Skip; H2 only when `h2_blockers()` is empty (integration and system green, no failing test). Never automatic: usage limit, budgets, merge conflicts, environment faults (`NEVER_AUTO`). Decisions: `AUTO DECISION` in events.log, `auto_decisions` in state.yaml, the Modes tab. Phase A: the /nivi conductor answers the interview from the KB as recorded assumptions and approves H1 only on A5 + A7 GO and clean scripts.

**v0.8.1 (2026-11-04): interview round 1 is fixed.** It is always asked, also in autonomous mode (it is where the PO chooses that mode): delivery flow, autonomy, which ECUs are new / modified / existing (the conductor's KB classification is the recommended answer), and the stack of each new or modified ECU. Increments is recommended instead of company when an ECU is new or its stack has never been built by the factory. Recorded with `nivi_state.py settings REQ --flow … --autonomy … --ecu <ecu>=new|modified|existing`; read by `/nivi`, `phaseb.py` (the architect's brief lists the ECU inventory; a new ECU needs a repo scaffold and a harness), the UC writer (UC §3) and the board's Modes tab (which merges, never overwrites, the inventory). CHANGE requests ask autonomy and "does it touch a new ECU?"; their flow is fixed.

### 21.10 Delivery bundle and one-command deploy (v0.9)

- **Where:** `<spec folder>/50-delivery/`, written by `delivery.py` at B15 and again at H2 (no LLM).
- **Specs together:** `specs/` holds every specification, system level first (SYS.1 needs, SYS.2/SYS.3 UC +
  architecture + interface contract), then the SWE levels (SWE.1 TRS per ECU/team, SWE.2 SW architecture + designs).
- **Per team, per ASPICE level:** `teams/<ecu>/<team>/SWE.3-code/` (patches), `SWE.4-unit-tests/` (tests.yaml +
  per-SWR results); per ECU `SWE.5-integration/` (sign-off, integration fixes, JUnit); `system/SYS.4-SYS.5-verification/`.
- **Cut:** first-parent walk of `tryout/<feature>` from its fork with the base branch; a B11 merge
  `integrate <key>` → that team, `<type>(<team>): …` → that team, anything else → the ECU's integration. Proven by
  replay on a throw-away `git clone --shared` (no worktree): the tree must equal the tested tip (`verified`).
- **Deploy:** `deploy.sh check | apply | status | undo [--target]`. Checks per repo: git repo present, no user edits
  in touched files, combined patch applies. Apply copies what it applies to `patches/<feature>/deployed/` and logs
  `APPLIED`; a failing patch rolls the applied ones back. Undo first proves the combined reverse applies.
  Working tree only; the golden rule (v1.2) is unchanged.

### 21.11 Token cuts from measurement (v0.10)

Basis: `tokens.py` on AEB delivery 1. builder 15.7 M (16 sessions, 289 turns), sw-architect 12.1 M (3 sessions; the
first 98 turns / 9.1 M), test-writer 8.4 M, code-reviewer 5.0 M, sw-reviewer 4.2 M, system-validator 3.0 M. Builder
tool results: 650 KB of Read, mostly briefs (pre-v0.7.1, ~40 KB each) and `constitution.md` (7 reads); harness output
only 10 KB over 20 runs, so log trimming is a small lever and file reads are the large one.
Cuts: no constitution / factory-source reads (rules in `_common.md`); `plan_repo` + `factory_harness` seed
packages.yaml; `FACTORY_FACTS` in the architect brief; architect rework on Sonnet (last round Opus); config crew
round 1 and the test analyst on Haiku with escalation; `harness.digest()` for red runs. Not measured yet: the next
run's `tokens.py` compared with this one (`tokens.py <before> <after>`).

### 21.12 Expert skills and imported sources (v0.12)

- Skills are factory knowledge packs, not Claude Code slash skills (factory sessions run with
  `--disable-slash-commands`): `skills/<name>/SKILL.md` goes into the brief (≈4 KB), references are read on demand.
- Detection is scripted (`skills_of`): Gradle settings + an `AndroidManifest.xml` → android.
- Test strategy for Android in the offline harness: JVM unit tests + Compose UI tests on Robolectric (Google
  testing-setup: UI tests in `test`, run with Robolectric); instrumented tests are system/runtime level only.
- `tryout-import.sh` for PO sources without git; secrets untracked and blocked by `agent-guard.py` (now also on reads).

### 21.13 Skills for every stack, disk guard, hub architecture view (v0.13)
- **Skills.** Knowledge packs in `~/xverse-factory/skills/`: `android`, `score-cpp`, `xcom-bridge`, `python-zenoh`, `test-design`.
  - A KB holds the *facts* (what exists: IDs, keys, paths); a skill holds the *craft* (how to build and test on that stack, and the known pitfalls).
  - Stack skills are selected by build files: Gradle + manifest, `MODULE.bazel` + `score/`, `config/mapping.json`, Python importing zenoh or carla.
  - `test-design` goes to the test writer, code reviewer and test analyst on every stack, because frozen tests block every later builder attempt (REQ-001: 18 builder sessions ended blocked).
- **Disk guard.** `diskguard.py` runs before every docker build or run and every agent session.
  - It cleans in tiers: factory-owned items, then rebuildable leftovers, then unused build cache when critical. It never touches the deployed use case.
  - If the disk is still too full, the run pauses at the human node `disk-full`.
- **Board.** The architecture view is a hub: the gateway (X-COM) is at the bottom, and every ECU sits above it with its own send and receive wires.
- **Full-flow token analysis (v0.13).** On REQ-001, 16 % of tool calls were refused, and frozen-test defects blocked 18 builder sessions.
  - Fixes: a read-only Bash allowlist plus a one-command rule; the scripted `freeze_gate`; test-only review findings go straight to the test writer, keeping the implementation; brief diet v2.
  - Next, if measurement confirms: TRS skeletons by script, an evidence pack for reviewers, lower turn caps, and spec-writing / spec-review skills that replace the constitution and design-doc reads in Phase A.
- **Phase A, spec skills (v0.13).** The `/nivi` commands and agents moved into `~/xverse-factory/claude/` (linked from `~/.claude`). `spec-writing` and `spec-review` replace the constitution and design-doc reads. Each Phase A agent's loaded guidance is 30–55 % smaller, with the same rules.


## 22. System Integration Architect: the link between the teams (v0.29, P-006, 2026-11-15)

**Why.** In REQ-002 every defect that cost a live run sat on a boundary between ECUs, not inside a team's package
(routing host, bridge config path, SD route, SOME/IP major, a build option set by one team and never built by another,
the artefact chain into the QNX image). Each team tested its box against mocks of the others, so all teams were green and
the system was not. SYS.3 was a document and SYS.4 happened only at B11–B14, the most expensive place to find an
interface fault. Evidence table: `docs/proposals/P-006-system-integration-architect.md`.

**The role.** One factory role that knows, reaches and runs every ECU of X-Verse and settles facts *between* boxes by
experiment: it owns SYS.3 evidence and SYS.4 integration. It decides nothing inside a box; a fact that changes what a
team builds against becomes a contract change (CR) through the conductor, never a private agreement.

**Three entries.**
1. **A4i integration spike** (after A4f, before A5/A7, H1): map → read-only live probe → experiments → stand-ins (bench
   with the PO's go) → spike report. Gate: `sia.py check` (A7 and H1 line "interfaces proven: n of m hops"); a
   contradicted field is a SYS.3 finding fixed in the UC before H1; an assumed field on a route is a readiness finding.
2. **Owner of cross-ECU failures** (B11/B13/B14): the test analyst's cause `integration` routes the bundle to the SIA,
   which reproduces it with access to every side and names the owning package; the failing probe joins the acceptance
   test. B14 runs the frozen acceptance test (`SIA-ACCEPT`) on the deployed release candidate.
3. **Boundary desk** (every team session): `"status": "blocked", "reason": "boundary", "boundary_question": "…"` →
   `10-teams/<pkg>/boundary-q-<n>.md` → the SIA answers by experiment (`sia.py answer`: fact → shared facts file,
   lesson → harvest, contract change → CR draft) → the same team session runs again with the answer (no attempt counts;
   max 2 rounds; unsettled → the normal blocked routing).

**Architecture (generic by construction).**

| Part | What | Stack-specific? |
|---|---|---|
| `scripts/sia.py` | map, probe, exp, bench, stub, replay, delta, accept, ask/desk/answer, check, report, selftest; short output, files in `03-system-architecture/sia/` | no |
| `scripts/sia_adapters.py` | one adapter per ECU kind: `container`, `qnx-runner`, `host-process`, `android`, `studio`, `stub-only` (state, exec, logs, netns, bench up/down; live exec refuses state-changing commands) | yes, isolated here |
| ECU catalogue `sia:` | per ECU: adapter, transports (zenoh / someip), router, adapter parameters | data |
| `scripts/sia_stub.py` | contract stand-ins: stdlib SOME/IP offerer (OfferService, Ack/Nack like vsomeip, events), Zenoh publisher/subscriber | no |
| Probes | Zenoh: key seen, rate, value range/type. SOME/IP (sniffer in the ECU's network namespace): offer, major, instance, subscriber major, ACK/NACK, event id, payload size. Experiments: any command inside any ECU with an expected result | no |
| `roles/system-integration-architect.md`, agent `nivi-sia` (Opus) | plans the experiments and interprets failures; scripts do the measuring | no |

A new stack is a new adapter class plus its catalogue entry; the agent, the core and the probes stay unchanged.

**Safety.** Live probes are read-only (constitution rule 3b). A bench (`xvt-<feature>-sia`, own network and image tags)
copies existing ECUs only with the PO's go, also in autonomous mode (constitution 3c), recorded in `bench.json`; its
images are removed through `diskguard.remove_image` (bench tags only). Nothing is pushed or retagged.

**Self-check.** `sia.py selftest` replays the REQ-002 D4 major mismatch on real sockets with stand-ins only: a subscriber
with major 1 must give `subscriber_major` and `subscription` contradicted, one with major 0 every field measured.

**Bench as a test rig (v0.30).** The bench also runs system tests that need no CARLA. `bench --release ECU=DIR` boots
an ECU from its released artefacts (the enrolled image is run, never retagged, never removed); catalogue `companions`
start what the ECU needs beside it (the hpc card's own bridge, with a netns holder for the PVM subnet address the bridge
image has no tool for) and `bench_copy` runs the installed ECU as-is with read-only mounts (the untouched baseline). The
bench has its own Zenoh router. `replay` plays a recorded trace open-loop into the bench (the inputs with their original
timing), records the outputs and judges them (UC §13 criteria, back-to-back with the trace, once-per-event); `delta`
applies the PO's baseline-delta rule over N candidate runs and N baseline runs (L-30). First use: REQ-002 SYS-T-02.

**Limits (honest).** Hops through a host process (vcu, CARLA) or Android are observed on Zenoh only; CAN has no probe
adapter yet; an ECU with no stand-in possible gets a weaker spike (the readiness reviewer says so). A replay is open
loop: outputs that feed back into the inputs (vehicle dynamics) are judged on CARLA (B14), not on the bench.
