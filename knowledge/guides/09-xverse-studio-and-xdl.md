---
id: xverse-guide-09-xverse-studio-and-xdl
title: "X-Verse vNext: Studio, XDL, Maestro, X-COM, Argus, and how an ECU becomes an XDL realization"
source: xverse-guide
path: knowledge/guides/09-xverse-studio-and-xdl.md
written: 2026-11-10 (facts checked on this PC the same day)
---

# X-Verse vNext: Studio and XDL for factory agents

> **Limits of the pinned Studio (382c157, checked 2026-11-13): a plan with a new ECU must include a Studio package.**
> - Studio can *design* any project (XDL, validate, compile, up to 200 elements), but the Autoverse provider *starts*
>   only the canonical demo: `providers/autoverse/adapter.py` `configuration_for()` compares every project document by
>   digest with the 6-role blueprint (`carla`, `vcu`, `someip-bridge`, `score`, `android`, `driver`; only duration,
>   faults and assessments may differ), else `AUTOVERSE_SOURCE_UNSUPPORTED`.
> - Containers are fixed in `installation.py` `CONTAINERS` (`score` = `docker_setup-adas_score-1`, …); target classes
>   are `process` / `container` only (descriptor); `limits.maxElements: 6`. A QNX VM twin needs `virtual-machine`
>   declared in the provider capability records (REQ-002 PR-003 `CAPABILITY_UNSUPPORTED`) and a real runner start
>   (PR-002: network, `/dev/kvm`, tun, image mount).
> - So a new ECU = vehicle code in `autoverse/` **plus** an `xverse-studio` package (platform team, PO 2026-11-13:
>   "platform team can make changes"). Test it with the real provider descriptors, not fakes.
> - Studio pins ~94 installed `autoverse` files (`autoverse-installation.private.json`); a deploy that touches one blocks
>   Start with `AUTOVERSE_INSTALLATION_CHANGED` until re-enrolled (record moved aside, Studio restarted).

X-Verse is moving from "run `~/autoverse` with `run_autoverse.py`" to a **platform**. A system is described
once in **XDL**. **Studio** edits it, preflights it and runs it through **providers**. **Maestro**
orchestrates. **X-COM** carries and observes communication. **Argus** stores evidence. The ECU code does not
move: S-CORE, CAPI, VCU and bridges stay in the autoverse repos. XDL describes them and how each one is
realized. Read the current state first: `xverse-kb query "vnext status" --source xverse-status`.

## 1. Repositories and where they are on this PC

| Repo | Role | Here |
|---|---|---|
| `The-Xverse/xverse-platform` | Domain-neutral core: XDL language and the `xdl` tool (`xverse_xdl`), Maestro, X-COM (C++20), Argus, flows, faults | `~/xverse-ws/xverse-platform` (public `main`) |
| `The-Xverse/xverse-studio` | Browser workbench and native backend: projects, graph, preflight, runs, results, providers (`autoverse`, `autoverse.platform`) | `~/xverse-ws/xverse-studio` (handoff `c8e05dd`) |
| `The-Xverse/xverse-compat` | Adapters and descriptors for unchanged legacy assets (CARLA 0.9.15 client, bridge routes) | GitHub only |
| `The-Xverse/xverse-blueprints` | Composed domain experiments (`automotive/thesis-lite-carla-closed-loop` on the candidate branch) | GitHub only |
| `~/autoverse` (+ `vcs` repos) | The real ECUs and the stack. Unchanged by vNext. | as before |

KB sources: `studio-doc`, `studio-code`, `studio-xdl` (the real Autoverse project XDL), `platform-doc`,
`platform-code`, `xverse-status`.

## 2. XDL in one page (`xverse.io/xdl/v1alpha1`)

There are five resource kinds. Every resource has `metadata` (namespace, name, SemVer version, description,
provenance{source, revision, maturity, limitations, evidenceRefs}) and a `spec`.

| Kind | Answers | Key collections |
|---|---|---|
| `Component` | What a reusable part provides and requires | `capabilities`, `interfaces`, `endpoints`, `parameters`, `models`, `artifactRequirements`, `resourceRequirements` |
| `System` | How instances, devices, endpoints and flows are composed | `nodes`, `componentInstances`, `devices`, `sensors`, `actuators`, `interfaces`, `endpoints`, `flows`, `networks`, `links`, `protocols`, `parameters`, `timeDomains` |
| `Deployment` | Where and how each logical element is realized | `targets`, `artifacts`, `resources`, `bindings`, `networkBindings`, `timeMappings`, `simulators`, `readiness` |
| `Scenario` | What happens during the experiment | `initialConditions`, ordered `steps`, faults, observers, metrics |
| `Profile` | Which extension vocabulary applies | `extensionNamespace`, `schemaRef` (owns one key in a resource's `extensions`) |

Closed vocabularies (from `xdl/schemas/v1alpha1`):
- interface `direction`: input, output, bidirectional. `compatibility`: exact, backward, explicit-converter.
- target `targetClass`: process, container, **virtual-machine**, emulator, model-unit, remote, **physical**.
- binding `realizationClass`: simulated, virtual, physical, hybrid.
- flow `deliveryIntent`: best-effort, reliable, latest-value, ordered. `clockClass`: wall, monotonic, simulation, logical, external.
- `maturity`: observed, inferred, architectural-target, prototype, verified. Use `verified` only with evidence that verifies the claim.
- `traceability.relation`: derived-from, satisfies, **verifies**, evidenced-by, supersedes. Use this to link
  XDL elements to UC requirement IDs (it is evidence metadata, not proof).

The key rule: **logical identity is separate from realization.** One System element (for example `score`)
keeps its interfaces. A Deployment binding chooses the target and the realization class. Another
realization means another target and binding (usually another Deployment), not another System.
Spec: `platform-doc` → `xdl/specification/RESOURCE_MODEL.md`, `VALIDATION.md`, `VERSIONING.md`; ADR-0006, ADR-0009.

## 3. The `xdl` tool works today (public platform)

```bash
~/xverse-factory/scripts/xdl_bridge.py doctor           # finds the workspace ($XVERSE_WS, default ~/xverse-ws)
~/xverse-factory/scripts/xdl_bridge.py validate <dir>   # xdl validate + compile, <dir> in place of the reference
# by hand: uv run --frozen --project ~/xverse-ws/xverse-platform xdl validate|normalize|experiment compile ...
```

Exit codes: 0 means ok, 1 means the description was rejected (diagnostics carry code, location and fix),
2 means usage or I/O error. Every referenced resource and profile schema must be passed explicitly.
Nothing is downloaded.

**Check the real Autoverse project with this.** Its 8 files are in
`~/xverse-factory/cache/vnext/reference-xdl/`. The Studio profile schema is
`~/xverse-ws/xverse-studio/services/studio-api/src/xverse_studio/profiles/native-runtime-v1.schema.json`, and the
experiment profile is `xdl/profiles/experiment-lite-v0.1.schema.json`. With both, it gives `valid: 8 resource(s)`
and plan digest `sha256:40f813c0…5fcdcd4`, identical to the maintainer's evidence. A changed XDL that
still validates and compiles is statically consistent. It is NOT runtime-verified.

## 4. The Autoverse System as XDL (source `studio-xdl`, blueprint `blueprints/autoverse.py`)

Six bindings:

| Element | Kind | Realization | Target (class) | Provider starts it with |
|---|---|---|---|---|
| `carla` | Device | simulated | carla-target (process) | CARLA server + vehicle client |
| `vcu` | Device | virtual | vcu-target (process) | `vecu/vcu_zenoh/src/main.py` |
| `someip-bridge` | Device | virtual | someip-bridge-target (container) | `docker start` of the pinned `bridge-e2e` |
| `score` | Component | virtual | score-target (container) | `docker start` of the pinned `docker_setup-adas_score-1`, then a 12 s wait |
| `android` | Component | virtual | android-target (container) | `cuttlefish-orchestration-cont` + launch_cvd, adb `localhost:6520` |
| `driver` | Component | virtual | driver-target (process) | native Pygame "Vehicle Manual Control" |

Start order (`providers/autoverse/worker.py: run`): router → simulator → VCU → someip-bridge → score →
vehicle → driver observer → Android container/VM/boot/APK → Pygame.

**`score` = the S-CORE cruise controller.** Component `org.xverse.studio.autoverse/score` v1.1.0 has these
interfaces (all `bidirectional`, `compatibility: exact`, payload `urn:xverse:autoverse:wire-utf8-<type>:v1`):

| Interface | Type | Unit | Route (System flow) |
|---|---|---|---|
| `cruise-input` | number | km/h | someip-bridge → score |
| `cruise-output` | number | scalar | score → someip-bridge (then `cruise-throttle` → vcu) |
| `controller-clock-milliseconds` | number | ms | someip-bridge → score |
| `controller-cruise-engagement` | boolean | N/A | someip-bridge → score |
| `controller-speed-increment` | number | km/h | someip-bridge → score |
| `controller-target-output` | number | km/h | score → someip-bridge (then `cruise-target` → carla, android, driver) |
| `controller-radar-distance` | number | m | someip-bridge → score |
| `controller-obstacle-level` | integer | scalar | score → someip-bridge (then `obstacle-level` → carla, android) |

**A port of the cruise controller (for example S-CORE on QNX) must keep exactly these 8 interfaces,
including their units and wire types.** That is what "1:1" means in XDL terms.

The provider's enrollment (`providers/autoverse/installation.py`) pins three containers by exact name
(`bridge-e2e`, `docker_setup-adas_score-1`, `cuttlefish-orchestration-cont`), required files (including
`vecu/s-core/cc_s-core/bazel-bin/.../cruise_control_main`, `gatewayd.exe`, `someipd.exe` and
`cruise_control_someip_config.bin`), ports 2000-2002, 7447, 6520, 8443 and 8000, and refuses foreign
`/tmp/mw_com_lola` or `/tmp/score-xverse`.

## 5. Adding a second realization of an element (for example `score` on QNX Hypervisor)

1. **Component and System unchanged.** The same `score` element and the same 8 interfaces.
2. **New Deployment** (copy `deployment.xdl.yaml` to a new name, for example `local-autoverse-score-qnx`):
   - add a target `score-qnx-target` with `targetClass: virtual-machine` (QNX in QEMU/KVM; the Pi would be
     `physical`), `capabilities: [autoverse-score]` and the same lifecycle hooks;
   - add an artifact for the QNX image/build with its immutable revision and `maturity: prototype`;
   - point `score-binding.targetId` at it and keep `realizationClass: virtual`;
   - add `traceability` entries (`satisfies` the UC requirement IDs, `evidenced-by` the test records).
3. **Validate and compile** with `xdl` (section 3). Compare the plan with the Linux one. Only the `score`
   target and artifact may differ.
4. **Provider support (Studio code, later).** Today the provider maps the `score` role to one pinned
   container. A QNX realization needs a provider change in `xverse-studio` to enroll and start it. The
   simplest path matches the existing QNX twin: a Docker **runner container** that boots the QNX VM in
   QEMU, so `docker start` + readiness still apply. This needs the unpublished platform commit to test, so
   keep it as a separate, later work package.

## 6. Maestro, X-COM, Argus, flows, faults (what exists)

| Subsystem | Public `main` today | Used by the Autoverse platform run |
|---|---|---|
| `xverse_xdl` | validate, normalize, experiment and X-COM plans, catalog, lifecycle | yes |
| Maestro (`src/xverse/maestro`) | preparation, dispatcher, evidence, recovery modules | needs `xverse.maestro.execution` (only in the unpublished commit) |
| X-COM (C++20) | communication, observation, stimulation, local IPC/gRPC gateway; offline dependency bundle required | native bridge on 11 VCU routes (3 sampled) |
| Argus | `EvidenceStore` open_run/read_run, integrity, causal links | evidence views (verdict can be "incomplete") |
| flows / faults | `FlowRunHarness`, `FaultScheduler` (Thesis Lite) | not connected to the Autoverse provider |

## 7. Rules the new X-Verse enforces (apply them in factory work)

- No invented identities: a valid XDL, an image that exists or a running process is not runtime readiness.
  Readiness, admission and evidence are separate facts.
- Use `maturity` honestly. Use `verified` only with evidence that verifies the claim.
- Do not edit the Studio lockfile, installed metadata or another machine's `.venv` to get past a missing
  dependency. Record BLOCKED.
- Providers own processes. Studio never kills by pattern or port and never adopts unknown resources.
- Run modes: "Autoverse complete demo" (classic provider, `--autoverse-root` only) and "Autoverse with
  X-Verse platform" (`--autoverse-native-bridge`, Maestro, X-COM, Argus).

## 7a. Operating Studio during live runs
Conductor-only: `knowledge/operator/studio-operations.md` and `scripts/studio_preflight.py`. Teams: build so that a
Studio restart, a redeploy and a refused start leave nothing a later run must clean by hand (PR-006).

## 8. Where to read next

- Status: `--source xverse-status`. Studio guides: `studio-doc` `docs/user/autoverse-from-scratch.md`, `autoverse-demo.md`.
- Studio ADRs: 0033 (native Autoverse integration), 0041 (provider descriptors), 0048 (lifecycle conformance), 0051 (composition provider context).
- Platform: `platform-doc` `README.md`, `docs/architecture/PLATFORM_SUBSYSTEMS.md`, ADR-0006/0009/0016/0019.
- QNX realization of an ECU: guide 08.
