---
description: NIVI step "live run" — attended end-to-end verification of a feature on the local X-Verse (stack + CARLA): the PO drives, the factory deploys, records, screenshots the cluster and reports (no factory sessions)
argument-hint: <REQ> [prepare|arm <name>|stop|report|undo]
allowed-tools: Bash, Read, Write, Edit, AskUserQuestion
---
Live run for **$ARGUMENTS**. Tool: `F=~/xverse-factory/scripts`, `$F/liverun.py` (no LLM). The config is `<ws>/30-system-verification/live-run.yaml`. Runs go to `<ws>/30-system-verification/live/<ts>-<name>/`:
- `zenoh.jsonl`;
- `snaps/`;
- `cluster-logcat.txt`;
- `report.md`.

**When:** at `B14-runtime` → "Plan the live run (sim agent…)" (Phase B then waits at `B14-live` until the PO's run has a report), or before H2 when the PO wants to see it running. It costs no factory sessions. Results go into the H2 evidence.

**Rules:**
- Constitution v1.3: only while the Pi (172.31.42.22) is unreachable. The deploy goes into the new X-Verse workspace's working tree only (constitution v1.12; never `~/autoverse`), through `rcdeploy.py` / `deploy.sh`, with undo.
- Constitution v1.4: Android only on the X-Verse cuttlefish (`adb -s localhost:6520`), never a phone emulator, and never overwrite the user's `apk/*.apk`.
- **The PO starts and stops the stack and CARLA.** Ask before anything that touches the running stack.
- Never rebuild or retag deployed images yourself (rule 4). Tell the PO which of their own builds are needed.

## 1. prepare
1. **Plan (any feature, once per UC version):** `/nivi-live-run-plan REQ`. That runs `liverun.py init` (scripts: UC §3 → containers / processes / adb via `config.yaml liverun.ecu_runtime`, §4 → keys and the status enum). The `nivi-sim-agent` (Sonnet, ~50 k tokens) is used only when the plan is missing or older than the UC. It writes the scenarios with their stimulus (`po` | `zenoh` | `carla` template) and the PASS/FAIL checks. `liverun.py validate REQ` must PASS. Don't hand-write scenarios unless you are fixing a validate finding.
2. **Deploy**, if not already applied:
   - `<ws>/50-delivery/deploy.sh check`;
   - Repos that aren't in the X-Verse workspace (e.g. the imported Android app): make a durable copy under `~/xverse-factory/patches/<feature>/delivery-<name>/` and drop those repos from both `manifest.yaml` and `.deploy/deploy.list`.
   - Look at `git status` of the touched repos. The PO's own edits must not be in touched files; `check` verifies this.
   - `deploy.sh apply`, then log the durable undo in `patches/<feature>/APPLIED`.
3. **Work out what needs a rebuild:**
   - mounted sources and configs, e.g. `docker inspect bridge-e2e` mounts;
   - host Python run by `run_autoverse.py`;
   - images built from the patched tree: compare the combined patch with the one in the image already running.

   Tell the PO the exact commands for their own build steps.
4. **Android:** if the feature changes an app, back up the installed APK (`adb shell pm path` + `adb pull`), then `adb -s localhost:6520 install -r <apk>`. Log it in `APPLIED` with its undo.
5. Ask the PO to start the stack and CARLA. Then run `liverun.py preflight REQ`, which must PASS.

**Studio cards (2026-11-14, L-23/L-25/PR-006):** before asking the PO for an attended Studio run, with Studio stopped,
run `scripts/studio_preflight.py` and ask only when it says PASS (its FAIL lines name the retire/re-enrol step, which
needs the PO's go). During the run, `scripts/studio_preflight.py --live` checks the bridge both ways.

## 2a. auto-drive (v0.16, default): the factory runs the whole S2 run and its evidence
- `liverun.py drive REQ [--only IDs] [--name N]` (no LLM): preflight → arm → per scenario: cruise off, ego placed stopped on the lane centre of the longest straight, AEB switch ON (E), target spawned on the lane before the run-up (scenario distance + run-up, straightest junction branch), W to `speed_kmh`, C (cruise), set speed aligned with X/Z, **scenario window opens at cruise engaged**, optional `brake_at` rule (S held, e.g. legacy distance <= 3 m), end when stopped `settle_s` or `max_s` → stop → report. Under X-Verse Studio its preflight (`--auto-drive`) FAILs on a card with the native pygame driver (`autoverse-hpc`, `autoverse-platform`: Studio offers no driver API for it), so Phase B goes straight to the attended B14-live node.
- Keys go through Manual Control's scripted channel (`test/manual_control/input`, same path as the keyboard). It has **no steering** (A/D are ignored), so the ego cannot keep a lane: placement on the lane centre/heading and the pre-placed target keep it on path. Never teleport the ego while it moves (it slides a lane).
- **Under X-Verse Studio (P-005)** the stack/health are the card's and the driver publishes Studio's driver contract (`controls.py`: pedals 20 Hz, `cc_engage_req`, `delta_speed`) on Zenoh; Studio's pygame window ignores the scripted channel and publishes the pedals itself, so `drive` refuses with "manual driver active" while it is open (the platform cards have no browser/API driver path; closing the window ends the Studio run). Screenshots are per cuttlefish display (`-<display>.png`: hwc0 main, Cluster-App-VD).
- Drive params: plan `drive:` block (`speed_kmh`, `brake_at {key, op, value, ignore}`, `aeb`, `max_s`, `settle_s`), else derived from `stimulus.say` ("cruise N km/h", "brakes at legacy distance N m").
- Evidence: `drive.log` (keys, target geometry every 0.5 s), `drive.json` (speed and target ahead/lateral at start, end reason, `bench_note` when the target left the +-1.2 m path corridor = bench, not a feature verdict), plus `report.md` / `report.json`.
- Use §2 (attended) only when the PO wants to drive, or for `po` / `zenoh` stimuli (not auto-driven yet).

## 2. arm and drive (attended)
- `liverun.py arm REQ --name <drive>`. This starts the recorder, the keep-alive publishers, cluster screenshots while the status is active, and logcat. It prints the scenarios.
- For each scenario, in the PO's order: the PO drives to a straight section, then you run `liverun.py stim REQ <ID>`.
  - The command marks the scenario start, so the checks are evaluated from that moment.
  - For `carla`, it spawns the target ahead of the ego, removing the previous one first.
  - It prints the line to tell the PO (`say`) and the expectations.
  - Mention known gotchas, e.g. in AEB the W key means full throttle, which counts as driver override, so coast or use cruise.
- After the last scenario: `liverun.py stim REQ --end`. When the PO says done: `liverun.py stop REQ` (this also removes the spawned actors), then `liverun.py report REQ`.

## 3. judge and report
- Read `report.md`. The **scenario verdicts are automatic** (PASS / FAIL / NO DATA / NOT RUN per check, with evidence) and are also in `report.json`. Phase B's B14 reads that file ("Live run done"). For a FAIL or NO DATA: `/nivi-live-run-plan REQ explain <run>` (the sim agent: feature defect vs bench issue).
- Also in the report: per-key rates, min and max; the status episodes (states, durations, how each one ended, context); what the app received.
- **Look at 2–3 screenshots from active states.** The file name is the state when the capture started. A screenshot can lag, so compare it with the timeline before calling it an HMI defect.
- For each scenario: PASS, FAIL or NOT SEEN, with the evidence (episode numbers, values) and the PO's observation.
- Separate factory defects from bench or setup issues (driver override, deferred packages, stack not rebuilt) and say which is which. Don't present a guess as a cause.
- Append the verdict table to `report.md`, add a link line to `30-system-verification/evidence-summary.md`, and add a `CONDUCTOR` line to `.phaseb/events.log`.
- A failure goes to `problems/PR-nnn.md` (implementation) or `changes/CR-nnn.md` (requirement), and from there into the §5 flow.

## 4. undo (when the PO decides)
- Ask first. Then:
  - `deploy.sh undo` with the durable copy;
  - reinstall the backed-up APK;
  - tell the PO which images to rebuild from the clean tree.
- Run `golden-guard.sh check`.
