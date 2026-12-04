---
name: live-run-plan
description: "How the NIVI simulation agent turns one use case's §13 live scenarios into a machine-checkable live-run plan (live-run.yaml) for liverun.py (B14, X-Verse + CARLA only)."
---
# Skill: live-run plan (B14 "S2 simulation", factory v0.15)

Turn one UC's §13 live scenarios into a **machine-checkable live-run plan** in
`<ws>/30-system-verification/live-run.yaml`. The engine (`liverun.py`) and the CARLA templates (`carla_stim.py`) do
everything else without an LLM: arm, record, stimulus, PASS/FAIL, report. You write **only** the per-UC part.

## 0. Before you start
- `F=~/xverse-factory/scripts`. If `live-run.yaml` is missing: `$F/liverun.py init REQ` (deterministic: §3 ECUs →
  containers / processes / adb, §4 keys, the enum status signal). Never edit `record` entries that came from §4.
- If `planned_for` equals the UC version and `$F/liverun.py validate REQ` passes: **stop, nothing to do** (0 tokens
  well spent).

## 1. Read (small context: never read the UC whole)
1. `$F/uc_tools.py index <UC>` → the line of §13, then Read §13 with offset/limit (scenario list + the table).
2. `$F/uc_tools.py blocks <UC> SYS-nn …` only for the SYS IDs in the rows you plan (pass criteria, values).
3. `live-run.yaml` (what init derived) and, for enum values, `status.names`.

## 2. Pick the scenarios
- Only rows a **live X-Verse run can show**: CARLA approach / driving scenarios, HMI (D) rows, toggles the PO can do.
- **Not here:** replay-bench (S7-type injections), security (ST-*), timing percentiles, container restarts: B13 covers
  them. List them under `not_live:` with one-word reasons (`bench`, `security`, `timing`, `restart`).
- IDs: the §13 scenario ID, with a suffix per variant (`S8a`, `S8c`, `S1-30`, `S1-50`). `refs`: the SYS IDs it checks.

## 3. Write each scenario (fixed vocabulary; `validate` rejects anything else)
```yaml
- id: S8c
  refs: [SYS-100, SYS-06, SYS-07, SYS-08]
  stimulus:
    type: carla            # po | zenoh | carla
    template: spawn_ahead  # carla templates: spawn_ahead (target: vehicle | two_wheeler | static | walker)
    target: vehicle
    distance_m: 60         # from the ego along its lane
    say: "AEB ON (E), cruise 30 km/h, no pedals; drive at the parked car"   # one line, what the PO does
  expect:
    - {key: adas/aeb/status, check: sequence, values: [WARNING, BRAKE_FULL]}
    - {key: vcu/control/brake_cmd, check: max, op: ">", value: 0.5, ref: SYS-10}
    - {key: adas/radar_sensor/near_vehicle_distance, check: min, op: "<", value: 30}
```
- **v0.19: the UC's `# nivi-criteria` block (§13) is judged automatically** for every scenario of the run
  (`liverun.py report` adds them, source "UC §13 C-…"). Do not copy them into `expect:`; use `expect:` only for extra
  run-specific checks (bench health, preconditions). `criteria.py expects <UC> <scenario>` shows what is already judged.
- `po`: the PO does it (`say` only). `zenoh`: `puts: [{key, value, after_s}]` — only UC §4 keys.
- Checks, evaluated from the scenario start (`liverun.py stim`) to the next one:
  - `reaches` {value or list, within_s?}: some sample matches;
  - `never` {value or list}: no sample matches;
  - `sequence` {values}: the values occur in this order (others may sit between);
  - `max` / `min` {op, value, tol?}: the extreme of the window;
  - `all` {op, value, tol?}: every sample;
  - `rate` {value}: samples/s ≥ value.
- **Sentinels:** if the signal's §4 range has a "no target / invalid" value (e.g. `-1.0 = no vehicle`), every
  `min` / `max` / `all` check meant for real values needs `ignore: [-1.0]`, otherwise `min < 30` passes on -1.
- Enum values: use the names from `status.names` (or the numbers). Numbers need a `tol` when exactness is not meant.
- Take thresholds **from the pass criterion**, not from the code. A criterion a live run cannot measure (e.g. ±0.5 m of
  ground truth, "within 30 ms") → check the observable part and note the rest in `note:`.
- Negative scenarios (must NOT trigger) use `never`. Keep 2–4 checks per scenario.
- `status.active`: the enum values worth a cluster screenshot (the "something is shown" states).
- `keepalive`: requests the stimulus needs held (e.g. an enable request every 1 s) — UC §4 keys only.
- `logcat.filter`: the cluster app's log tag (`Tag:D`) if an Android ECU is in §3; find it in the app clone
  (`grep -rn "Log\.[dwi](\"" <clone>` or `TAG =`), else leave empty.
- `extra_keys`: keys outside §4 the scenario must watch (e.g. a legacy key that must stay unchanged), each with
  `why: <SYS ID / CR>`; add them to `record` too.

## 4. Missing capability = say so, never improvise
If a scenario needs a stimulus no template covers (cut-in, crossing walker, lead vehicle that moves, weather), put it
under `needs_template:` with one line on what it must do. A developer adds it to `carla_stim.py` once; every later
feature reuses it.

## 5. Finish
- Set `planned_for: <UC version>`.
- `$F/liverun.py validate REQ` must PASS (fix and re-run; max 3 tries).
- Return ≤ 8 lines: scenarios planned (IDs), not_live count, needs_template items, VALIDATE result.
