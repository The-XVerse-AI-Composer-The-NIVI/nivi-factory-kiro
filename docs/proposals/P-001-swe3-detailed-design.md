# P-001 — SWE.3 detailed design per team package

| | |
|---|---|
| Status | **proposed, not implemented** (PO, 2026-11-10: "faz isso, mas não implementes"; to be done after the PO's other work) |
| Target | factory v0.20 (crew step change; constitution unchanged) |
| Why | ASPICE SWE.3 has two parts. NIVI does *unit construction* (code, tests green, static analysis, review) but not *detailed design*: no unit list, no unit interfaces, no dynamic behaviour, no SWR ↔ unit trace. The ASPICE V on the org page marks SWE.3 **partial** for this reason. |
| Done when | a real feature runs with it, every package has a design that passes the checks below, and the diagram's SWE.3 changes from PARTIAL to covered |

## 1. What is missing today

| ASPICE SWE.3 asks for | NIVI today |
|---|---|
| Software units and their responsibilities | none; `design.md` is a decision log ("what changed, which SWR it serves") |
| Interfaces of each unit | only in the code |
| Dynamic behaviour (states, sequences, timing) | only in the UC (system level) and in the code |
| Bidirectional trace SWR ↔ unit | SWR ↔ test ↔ result exists; SWR ↔ unit does not |
| Evaluation of the design, consistency with the code | the code reviewer checks the code against the SWRs, not a design |

## 2. Proposal

**Design first, in the builder's session (no extra agent session).** After the red check, the builder's first output is
the package's detailed design; then it writes the code against it. Cheaper than a separate "unit designer" agent and
still design-before-code. The builder may update the design while coding; the final design must match the code.

### 2.1 Work product: `10-teams/<ecu>/<team>/swe3-design.md`

Fixed format (template `templates/spec/SWE3-DESIGN-TEMPLATE.md`, new):

1. **Units**: one row per unit (file, class or module): `U-<team>-nn`, path, responsibility (one line), SWRs it serves.
2. **Interfaces per unit**: public functions / methods / messages with types and units; contract IDs where the unit
   touches a signal, SOME/IP service or Zenoh key.
3. **Dynamic behaviour**: one Mermaid `stateDiagram-v2` or `sequenceDiagram` per unit that has states, timing or
   ordering (e.g. the AEB state machine in `sw-app-adas`; start-up order in `SCORE-LCM`). Pure data/config units say
   "no dynamic behaviour".
4. **SWR → unit table**: every SWR of the package → at least one unit. A unit with no SWR is a finding (unrequested code).
5. **Design decisions**: what today's `design.md` holds (kept, moved into this file).

### 2.2 Checks (script, no LLM) — `design_gate` in `phaseb.py`, after the build is green

- every SWR of the package's TRS appears in the SWR → unit table;
- every unit path exists in the clone and is inside the package's owned paths;
- every changed source file of the package belongs to a declared unit;
- every Mermaid block parses (fenced, known diagram type);
- contract IDs named in the design exist in `interface-contract.yaml`.
A FAIL goes back to the builder like a red test (same tier / attempt rules).

### 2.3 Review

`code-reviewer.md` gains check 0: **design vs code** — the units, interfaces and behaviour in `swe3-design.md` match
the diff; a mismatch is a major finding. Config-crew packages get a short design (units = config files) and the same check.

### 2.4 Trace and evidence

- `trace-v2.md` gets a column *Unit* (SWR → unit → test → result), from the SWR → unit table.
- The delivery copies `swe3-design.md` to `50-delivery/teams/<ecu>/<team>/SWE.3-design/`.
- The evidence summary lists per package: units, diagrams, design gate PASS/FAIL.

## 3. Changes (when implemented)

| File | Change |
|---|---|
| `templates/spec/SWE3-DESIGN-TEMPLATE.md` | new: the format above with one worked example |
| `roles/builder.md` | design first (2.1), keep it in sync with the code; replaces the `design.md` bullet |
| `roles/config-crew.md` | short design: config files as units |
| `roles/code-reviewer.md` | check 0 design vs code |
| `scripts/phaseb.py` | builder prompt names `swe3-design.md`; `design_gate` after green; trace column; delivery copy |
| `scripts/uc_tools.py` or new `scripts/design_tools.py` | parse the design file (units, SWR table, Mermaid blocks) |
| `tests/test_factory.py` | design gate: missing SWR, unit outside owned paths, unparsable Mermaid, file without unit |
| org page `diagrams/generate.py` | SWE.3 from PARTIAL to covered **only after** a real feature ran with it |

## 4. Cost and risk

- Tokens: a design section per package in the builder's session (estimate +10–20 % builder output, a little more
  reviewer input). Measure on the first feature with `stepcost.py`.
- Risk: designs that only restate the code. Mitigation: the template asks for responsibilities, interfaces and
  behaviour, not code; the reviewer checks design vs code.
- Existing features (AEB) are not redone; their packages get a design only when a CR reopens them.

## 5. Related backlog (not started)

- **Lessons harvest after H2**: team lessons → proposals for skills/roles, approved by the PO.
- **SWE.2 dynamic view**: sequence and state diagrams per component from the SW architect; rendered SVGs in the delivery.
- **Verification strategy documents** for SWE.4 / SWE.5 / SYS.4–5.
- **H2 banner false alarm**: "older release candidate" when only the merge commit changed (same tree).
