---
name: xdl-studio
description: X-Verse vNext rules for NIVI Factory agents. Describe an ECU or feature in XDL (Component, System, Deployment, Scenario), keep the logical contract separate from its realization, check it with the `xdl` tool, and know what X-Verse Studio, Maestro, X-COM and Argus can do today. Loaded for UC writing (§11.7), SYS.3 review, feature interaction, SWE.2 architecture and validation planning.
sources: xverse-kb guide 09, sources studio-xdl / studio-doc / platform-doc / platform-code / xverse-status; xverse-studio c8e05dd, xverse-platform public main 7fab6a2. Checked 2026-11-10.
---

# XDL and X-Verse Studio (NIVI Factory skill, v0.20)

Read the map before you use this skill: `xverse-kb query "<q>" --source xverse-guide -k 3` (guide 09).
Current status, including what is blocked: `xverse-kb query "vnext status" --source xverse-status -k 1`.

## 1. What changed in X-Verse
- The system is described once in **XDL** (`xverse.io/xdl/v1alpha1`). **Studio** runs it through providers,
  **Maestro** orchestrates, **X-COM** carries and observes communication, and **Argus** keeps the evidence.
- The ECU code stays where it is (`vecu/s-core/cc_s-core`, bridges, VCU). XDL describes it. Never move ECU
  code into Studio or into the platform.
- **The logical contract is separate from the realization.** A port (Linux → QNX, QEMU → Pi) keeps the same
  System element and interfaces and changes only the Deployment target and artifacts.

## 2. Contract first (the real Autoverse project)
- Files: `~/xverse-factory/cache/vnext/reference-xdl/*.xdl.yaml` (KB source `studio-xdl`).
- `score` = the S-CORE cruise controller, with 8 interfaces: `cruise-input` (km/h), `cruise-output`,
  `controller-clock-milliseconds` (ms), `controller-cruise-engagement` (bool),
  `controller-speed-increment` (km/h), `controller-target-output` (km/h), `controller-radar-distance` (m) and
  `controller-obstacle-level` (int). All are `compatibility: exact`, with wire payload `urn:xverse:autoverse:wire-utf8-<type>:v1`.
- Other elements: `carla` (Device, simulated), `vcu`, `someip-bridge` (Device, virtual), `android`, `driver` (Component).
- A UC that changes or re-realizes one of these elements maps every UC §4 signal it touches to the XDL
  interface or route ID. A new signal is a new interface plus flow in XDL, and it is marked `new` in §11.7.

## 3. Writing the UC §11.7 table (XDL realization)
One row per ECU or element the UC touches:
`Element | XDL kind | Interfaces (§4 SIG ↔ XDL id) | Target (targetClass) | Realization | Artifact | XDL change`.
- `targetClass`: process, container, virtual-machine (QNX in QEMU/KVM, Hypervisor PVM), physical (Pi), emulator, remote, model-unit.
- `realizationClass`: simulated, virtual, physical, hybrid.
- `XDL change`: `none`, `new deployment <name>` (another realization), `new interface`, or `new component`.
- A requirement that a realization must meet is a SYS of that ECU. The XDL table is the architecture view, not a requirement.

## 4. Checking XDL (when a work package writes or changes XDL)
Use the factory bridge; it finds the workspace (`$XVERSE_WS`, default `~/xverse-ws`) and the profile schemas itself:
```
~/xverse-factory/scripts/xdl_bridge.py doctor            # what works here; mode liverun | studio
~/xverse-factory/scripts/xdl_bridge.py deployment <UC> --name <rc-deployment> --out <dir>   # RC as its own Deployment
~/xverse-factory/scripts/xdl_bridge.py scenario <UC> --out <dir> [--deployment <name>]      # §13 criteria -> Scenario
~/xverse-factory/scripts/xdl_bridge.py validate <dir>    # xdl validate + compile with <dir> in place of the reference
```
- Baseline: the unchanged project compiles to plan `sha256:40f813c0…5fcdcd4` (`doctor` checks it). After a change,
  only the elements the UC names may differ in the plan (`validate` lists the changed plan sections).
- Valid and compiled means statically consistent. It is not runtime verification. A release-candidate artifact needs
  a pinned `sha256:` digest in UC §11.7 (the validator refuses it otherwise). Keep `maturity: prototype` unless
  evidence verifies the claim; `deployment` / `scenario` add the `satisfies` / `verifies` traceability to UC IDs.
- Never write into the workspace (constitution rule 1b; the guard blocks it): write XDL into your own output folder.

## 5. What runs, and how to verify in Studio (v0.21)
Ask `xdl_bridge.py doctor` instead of assuming: it says whether this machine has a working Studio (`studio` mode) or
only the classic X-Verse (`liverun`). The public pins that run the Autoverse demo are `xverse-studio`
`feat/autoverse-reproduction-guide` (`382c157` or later) with platform `12615d4` (branch `studio/autoverse-sdk-12615d4`).

- **Verify in Studio** with `~/xverse-factory/scripts/studio_run.py run` (sign-in, project from a blueprint, validate,
  preflight `autoverse.platform`, start, a scripted drive in the owned manual window, stop, cleanup) and its criteria
  (simulation speed, bridge and VCU latency, VCU stalls, cruise status, cruise tracking, no backpressure).
  `studio_run.py analyze <monitor.jsonl>` judges a run a person drove. A fresh enrollment may need a person to
  `sudo rm -rf /tmp/mw_com_lola /tmp/score-xverse` first (the script stops and says so).
- **Known runtime problems of the Autoverse demo** (reported upstream 2026-11-11; check whether the current pins fixed
  them before working around them):

  | Symptom | Cause | Known working fix |
  |---|---|---|
  | run fails with `NATIVE_INGRESS_BACKPRESSURE` | `native_transport.py` 128-entry ingress overflows after a host stall | keep only the newest sample per route (all routes are states), count replaced ones as coalesced |
  | VCU (or any chatty component) freezes for seconds | 64 KiB stdout pipe, drained only between the provider's periodic checks | larger pipes (`F_SETPIPE_SZ`) or a reader thread in `worker.py` |
  | driving lags, cruise oscillates or stops | synchronous CARLA: simulation speed = render FPS × 0.05, rarely 1.0 | tick at 20 Hz (`virtual_vehicle.py` loop) with a rendering quality the machine reaches |

  Measure with `studio_run.py` before and after a fix; never enlarge a queue or hide a lost observation to pass.
- A new realization of `score` (for example QNX) needs a provider change in `xverse-studio`. The provider starts the
  pinned container `docker_setup-adas_score-1` with `docker start`, pins its artifacts and the installation files at
  enrollment, and re-hashes them every 5 s during a run. The path that fits best is a runner container that boots the
  QNX VM. That is its own work package on a local `nivi/*` branch of `xverse-studio`; nothing is pushed.
- Changing a provider file, or any enrolled file, invalidates the enrollment: stop the launcher, clear the data dir,
  enroll again. Never change them while a run is active (Maestro fails it with `MPX-INSTALLATION-MISMATCH`).

## 6. Rules the platform enforces (apply them)
- Never invent identities, digests or readiness. Existing files, images or processes do not prove admission.
- Never edit lockfiles, installed metadata or another machine's environment to get past a missing dependency: report BLOCKED.
- Providers own processes. Never kill by name or port. Unknown resources are reported, not cleaned.
