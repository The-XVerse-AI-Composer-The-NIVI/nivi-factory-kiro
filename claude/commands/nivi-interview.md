---
description: NIVI step A2 (SYS.1) — interview the PO in short rounds to close every gap the request leaves open; records stakeholder needs
argument-hint: "REQ-nnn [delta]"
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, AskUserQuestion
model: opus
---
Step **A2 — SYS.1 elicitation** of The NIVI Factory, for request **$ARGUMENTS**. Read `~/xverse-factory/requests/<REQ>/state.yaml` and `request.md`; the spec folder is the state's `workspace`.

## Before asking anything
1. Ground yourself in what X-Verse already has:
   - `xverse-kb query` with `--source xverse-guide` first, then catalog and code;
   - `xverse-kb grep` for existing keys and IDs;
   - `score-kb query` for S-CORE ECUs.
   Note facts with citations in `01-stakeholder-needs/context.md`.
2. **ECU inventory (script, before asking):** for every ECU the request implies, check whether X-Verse already has it: `~/xverse-factory/scripts/signal_catalog.py ecu <name>`, `xverse-kb grep <name>`, the X-Verse repos. Classify it as **existing** (in X-Verse and unchanged except regression), **modified** (in X-Verse and this feature changes it) or **new** (not in X-Verse yet). Note the evidence in `context.md`.
3. Build the gap checklist below. Mark each topic as answered by the request text, answerable from the KB (state the assumption), or **open**. Ask only the open ones, **except topics 0, 4 and 5: always ask them**.

| # | Topic | Must end with |
|---|---|---|
| 0 | **Factory modes** (always ask, round 1) | **flow:** company (default, fewest tokens) or increments S0/S1/S2 (about 3–5 M tokens more per increment, earlier end-to-end feedback); **autonomy:** human in the loop (default) or fully autonomous |
| 1 | Goal and scope, in / out | one-paragraph purpose, in-scope / out-of-scope lists |
| 2 | Actors and scenarios | main flow, alternative flows, exception flows |
| 3 | Operating conditions | speed range, road, weather, CARLA town / scenario family |
| 4 | **ECUs involved** (always ask, round 1) | per ECU: role and **new / modified / existing**, confirmed by the PO (your KB classification is the recommended answer) |
| 5 | **Stack per ECU** (always ask) | S-CORE · Adaptive AUTOSAR/CAPI · RTOS/MCU · Zenoh-native · QNX / Linux, HW / vECU / VM. S-CORE → use `score-kb` from now on. QNX (QEMU twin, QNX Hypervisor PVM+GVM, Pi) → read `~/xverse-factory/knowledge/guides/08-howto-qnx-qemu-hypervisor-score.md` and offer the existing QNX ECUs (CAPI twin `vecu/adaptive_autosar_ecus/qnx`, S-CORE `…/score`, Pi only so far) as options |
| 6 | Signals | per signal: producer, consumers, meaning, unit, range, cycle or event, timeout and invalid behaviour |
| 7 | Timing | end-to-end budget per function, e.g. obstacle → warning shown |
| 8 | HMI | where the driver sees or hears what |
| 9 | Actuation and arbitration | who may command actuators; priority vs existing features (cruise control, driver) |
| 10 | Diagnostics | faults to detect, DTCs, reactions, fault injection for tests |
| 11 | Modes | when the feature is on / off / degraded |
| 12 | Safety and security attributes | ASIL attribute only (safety engineering is future work); CS-relevant interfaces |
| 13 | Verification | CARLA scenarios and pass criteria; what the PO wants to see in the demo |
| 14 | Sources | OEM documents, regulations (e.g. UN R152 for AEB), release / PI |

## Asking
- **Rounds:** at most 4 questions per AskUserQuestion round.
- **Options:** concrete, grounded in X-Verse (existing ECUs, signals and stacks), with the recommended option first and marked "(Recommended)". Multi-select where several answers fit.
- **Short answers:** if the user answers briefly or says "you decide", take the recommended option and record it as an assumption (it goes to UC §14 for acceptance at H1).
- **Round 1 is fixed** (always, even when the request looks complete, and also in autonomous mode: this is where the PO chooses it). One AskUserQuestion with these four questions:
  1. **Delivery flow:** "Company (Recommended)": spec + contract once, every ECU's teams in parallel, one integration, one H2, fewest tokens · "Increments S0 → S1 → S2": app, then one ECU, then all; about 3–5 M tokens more per increment, earlier end-to-end feedback. **Recommend Increments instead when any ECU is new or uses a stack the factory has never built** (a pilot slice is worth it there), and say why.
  2. **Autonomy:** "Human in the loop (Recommended)": you answer every decision · "Fully autonomous": the agents decide and log it; quota, merge conflicts and the deployed X-Verse still come to you.
  3. **New or existing ECUs:** multi-select "Which of these ECUs are new (not in X-Verse yet)?", listing the ECUs you found, with your KB classification in each description; the unselected ones are existing or modified (ask which, in round 2, only if unclear).
  4. **Stack per ECU** for the new or modified ECUs (topic 5).
  If the request names more ECUs than fit, ask question 3 for the uncertain ones only and state the rest as KB facts.
  Record the answers at once: `~/xverse-factory/scripts/nivi_state.py settings <REQ> --flow <f> --autonomy <a> --ecu <ecu>=new|modified|existing … --by "PO (interview)"`.
  v0.22: also record, when the request text gives them, `--source vnext` (repos from the X-Verse vNext workspace instead of the autoverse checkout), `--budget-m <M tokens>` (Phase B budget) and `--studio-runs ask|auto` (ask the PO before each Studio run, which takes over the desktop). If `settings` already shows values (set in the board's Modes tab), offer them as the recommended options and say so. **From round 2 on, follow the chosen autonomy:** autonomous → no more questions; answer the open topics from the KB as recorded assumptions (see `/nivi` § Modes).
- **Rounds you'll usually need after round 1:**
  - round 2: scope, HMI, signals and timing;
  - round 3: arbitration, feature modes (on / off / degraded), diagnostics;
  - round 4: verification and sources.
  Skip any round that is already answered.
- **Delta mode** (a CHANGE request): ask only what the change touches, plus round 1 questions 2 (autonomy) and 3 (does the change touch a new ECU?). The flow is fixed once the software design has started: show it, do not ask it.

## Record
- `01-stakeholder-needs/interview-log.md`: every round, with the questions, the options offered, the answers verbatim, and the assumptions taken.
- `01-stakeholder-needs/stakeholder-needs.md`: `STK-nn` items, one need per line, with the source (interview round / document).
- The modes and ECU inventory in `requests/<REQ>/settings.yaml` (via `nivi_state.py settings`); the UC writer copies new / modified / existing into UC §3.
- Journal: one `journal.py add ... --role interviewer --task-class interview` line per round, outcome `pass`.
- State: `nivi_state.py set <REQ> --state clarifying --step A2-interview --note "round <n>"`.

Exit when no topic is open. Then list the STK-xx items and the assumptions to the user in short form.
