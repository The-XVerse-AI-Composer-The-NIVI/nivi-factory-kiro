---
description: NIVI step B14 plan — the simulation agent turns a UC's §13 live scenarios into a checkable live-run plan (stimuli + PASS/FAIL) for liverun.py; once per UC version, any feature
argument-hint: <REQ> [explain <run dir>]
allowed-tools: Bash, Read, Agent
---
Live-run plan for **$ARGUMENTS**. `F=~/xverse-factory/scripts`.

1. If `<ws>/30-system-verification/live-run.yaml` is missing: `$F/liverun.py init REQ` (scripts only; it prints the
   ECUs, keys and any ECU missing from `config.yaml liverun.ecu_runtime` — add that entry, never guess containers).
2. `$F/liverun.py validate REQ`. If it PASSes and `planned_for` = the UC version: done (no agent, no tokens).
3. Otherwise launch Agent `nivi-sim-agent` with only: `plan REQ`, the workspace path and the UC file name. Do not paste
   UC text into the prompt.
4. Run `$F/liverun.py validate REQ` yourself. Show the scenario IDs, `not_live` and `needs_template` items.
   `needs_template` → tell the PO which CARLA template is missing (a one-time addition to `$F/carla_stim.py`).
5. With `explain <run dir>` (after a run whose report has FAIL / NO DATA): launch `nivi-sim-agent` with
   `explain REQ <run dir>` and show its lines.

Next: `/nivi-live-run REQ` (prepare → arm → `liverun.py stim` per scenario → report).
