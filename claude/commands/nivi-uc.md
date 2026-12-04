---
description: NIVI steps A3/A4 (SYS.2 + SYS.3) — write the UC document (requirements per ECU, signals, gateway, architecture) in the fixed block format
argument-hint: "REQ-nnn [sys2|sys3]"
allowed-tools: Bash, Read, Write, Edit, Glob, Grep
model: opus
---
Steps **A3 (SYS.2)** and **A4 (SYS.3)** of The NIVI Factory, for **$ARGUMENTS**.

**Inputs:**
- the request state;
- `01-stakeholder-needs/*`;
- the UC file `UC-NNN-<feature>.md` in the spec folder (created from the template);
- the rules: `~/xverse-factory/skills/spec-writing/SKILL.md` (classification, allocation, block format, wording, thin level, signals). Not the constitution, not the design doc.

**Budget (the UC is read by every later agent: each KB costs tokens on every turn of every reader):**
- Target ≤ 70 KB (`uc_tools.py stats`), usually 25–40 KB with the thin system level below.

**Thin system level (v0.7, `SYS profile | thin`):** rules and caps in the skill §3 (CHK-22..26 check them).
- **Never drop a need to meet a cap:** every STK must still trace to a SYS. If a cap cannot be met without losing a need, say so in your answer; the conductor asks the PO.
- `**Rationale:**` one sentence. No context paragraphs inside blocks; §1 holds the context once.
- §5 / §11 diagrams: one block diagram, at most one sequence diagram per main scenario, no duplicated views. §11 sub-sections in tables, not prose.
- Appendices C / D: tables only.

**Signals (§4, §10), classification, block format and wording:** the skill §1, §4, §5. Template: keep its headings and numbering, replace every `<placeholder>`, delete comments that no longer apply.
- **Verification:** every requirement has `<criterion> · T|A|I|D · SYS.4|SYS.5` and is covered by at least one §13 row.
- **§13 executable criteria (v0.19):** below the §13 table, one fenced block ```` ```yaml ```` whose first line is `# nivi-criteria`: per covered SYS of every `T` row at least one criterion `{id, req, scenario, key, check, value|values, op, tol, within_s}` over a §4 signal (Zenoh key / SIG-ID / name from §4 only; enum values by their §4 names). It is the one judge of the trace replays, the team bench tests and the B14 live run, so write what the prose pass criterion means as a signal fact (e.g. "WARNING at TTC ≤ 2.6 s" → `sequence [STANDBY, WARNING]` on the status key plus a `max` on the TTC key). `criteria.py lint <UC>` (also inside `uc_tools.py check`) must report 0 errors; `traces.py replay <REQ>` (golden traces of earlier runs, if any) must PASS — a criterion that fails on known-good behaviour is wrong.
- **§13 = scenarios:** at most 15 rows `SYS-T-nn`, each a scenario (stimulus and parameters) with the list of SYS it covers and one pass criterion per covered SYS. Prefer SYS.4 (isolated bench, replay) wherever a replay can drive the inputs; use SYS.5 (CARLA runtime) only where the real vehicle dynamics matter (e.g. stopping before the obstacle).

## Part SYS.2 (A3)
Write §1 (from the interview), §2 (v0.1 draft), §3 (provisional ECUs, stacks, teams; the *New / modified / existing* column comes from the PO's answer in `nivi_state.py settings <REQ>`, never from your own guess), §6 (one subsection per ECU, named `### 6.n \`<ecu>\``), §7 (§7.1 timing table with per-hop budgets that add up), §8, §12, §13, and §14 (assumptions from the interview, status `open` until H1 accepts them).

## Part SYS.3 (A4), the system architect
1. **§3:** finalise the ECUs; `xcom-gateway` (XV-XCOM) is an ECU whenever a signal crosses ECUs.
2. **§4 (one `SIG-nn` block per signal):**
   - choose transport IDs that **do not collide**: from the signal catalog (`~/xverse-factory/scripts/signal_catalog.py free`); the scripted check CHK-20 verifies it;
   - reuse existing keys when the signal already exists;
   - cite each source file.
3. **§5:** a Mermaid block diagram (ECUs as blocks, signals as arrows, X-COM in the middle) and one sequence diagram per main scenario.
4. **§10:**
   - §10.1: a routing row for every cross-ECU signal (protocol conversion, type and endianness, bridge instance, e.g. `bridge-e2e`);
   - §10.2: one gateway requirement per route (ECU `xcom-gateway`).
5. **§11:** 11.1 deployment; 11.2 topology (Mermaid); 11.3 stack per ECU with an owning team per layer; 11.4 components with the §6 IDs each realises; 11.5 dynamic view; 11.6 ADRs.
6. **Diagrams:** keep the diagram sources in `03-system-architecture/diagrams/` as `.mmd` files, embedded in the UC as Mermaid blocks.

After each part:
1. Run `~/xverse-factory/scripts/uc_tools.py lint <UC> --report 02-subsystem-requirements/lint-report.md`.
2. Fix the errors (max 3 rounds), and log each round with `journal.py add --role sys-requirements|sys-architect --task-class uc-section ...`. A failed lint is `--outcome fail --failure lint`.
