# A6 plan: REQ-002 / UC-002 HPC (UC v0.10, 21 SYS, 9 SIG)

Source: **vnext** (request setting). Repos are worktrees of the X-Verse vNext workspace (`config.yaml vnext.workspace`)
at the exact commit each checkout is on, on local `nivi/hpc` branches, push blocked. The user's checkouts (including the
uncommitted Studio and `bridges/carla` edits) are never changed. Flow **company** (settings). Platform knowledge:
`~/xverse-factory/knowledge/guides/08-howto-qnx-qemu-hypervisor-score.md` §5, `09-xverse-studio-and-xdl.md` §4–§5.

## 1. Work packages (ECU × team)

Key: `<ecu>/<team>` (v0.19.23). The SYS carry only their ECU; the SW architect allocates them in B2 (the column below is
the planner's indication).

| WP | Key | SYS received (indicative) | Size | Repo |
|---|---|---|---|---|
| WP-01 | `hpc/sw-app-adas` | SYS-02, 03, 04 (CC app port, 1:1 **except SYS-03 / OP-31 (PO decision): each SIG-03 speed-change event is applied exactly once**; built with `--config=score-qnx-x86_64`) | M | `vecu/s-core` |
| WP-02 | `hpc/SCORE-COM` | SYS-02, 05 (mw::com / LoLa config, gatewayd + someipd on QNX, SD offer for readiness) | M | `vecu/s-core` |
| WP-03 | `hpc/XV-HPC` | SYS-01, 05, 06, 07, 08 (QNX 8.0 image, Hypervisor PVM, `/data/ecu-start.sh`, `/data/apps` extension point, runner container + QEMU/KVM, HEALTHCHECK, setup guide, no QNX in git) | L | **new repo** `vecu/hpc`, created locally under `~/xverse-tryout/hpc/vecu/hpc` and scaffolded in Phase B (no origin; `/nivi promote` asks the PO to create it) |
| WP-04 | `xverse-studio/XV-STUDIO` | SYS-09, 10, 11, 12, 13, 14, 21, 22 (card `autoverse-hpc`, Deployment `local-autoverse-hpc`, provider enrolment / start / readiness / refusal / run end, export, runtime fixes 1–3) | L | `xverse-studio` |
| WP-05 | `carla-sim/sw-app-vehicle-motion` | SYS-16 (runtime fix 4: vehicle loop at 20 ticks) | S | `bridges/carla` |

No package (verification only, UC §11.3, OP-23/24; B3 accepts SYS-17, 18, 19, 20 as verification-only, A7 r1 m-3): `vcu` (SYS-19), `aaos-cluster` (SYS-20), `xcom-gateway` (SYS-17, SYS-18: the
pinned `bridge-e2e` image and the router are used unchanged; the image pin lives in WP-04's Deployment).
Runtime fixes 1–4 are one logical work package (PO decision) split over WP-04 (fixes 1–3, SYS-14) and WP-05 (fix 4,
SYS-16) because they live in two repos (OP-22, conductor A4 decision 2).

## 2. Repos

| Repo | Origin | Base (vNext pin) | Packages |
|---|---|---|---|
| `vecu/s-core` | The-Xverse/adas_s-core | `320508a` (Studio-pinned autoverse `6000fa7`) | WP-01, WP-02 |
| `vecu/hpc` | none yet (**new repo**) | scaffold | WP-03 |
| `xverse-studio` | The-Xverse/xverse-studio | `382c157a` (feat/autoverse-reproduction-guide) | WP-04 |
| `bridges/carla` | The-Xverse/carla-simulator-bridge | `b10e6d8` | WP-05 |

Not cloned: `xverse-platform` (pinned `12615d4`, used read-only through `xdl_bridge.py` / `uv run --frozen`),
`bridges/someip` (image used unchanged), `vecu/vcu_zenoh`, `vecu/aaos_cuttlefish`.
References `~/autoverse/vecu/adaptive_autosar_ecus/{qnx,score}` are **distil-only**: crews may read them for know-how,
nothing in the delivery may reference or copy-link them (STK-08, OP settings `references`); WP-03 rebuilds the QNX runner,
image and hypervisor pieces in `vecu/hpc` from guide 08 and S-CORE upstream (`reference_integration` images/qnx_x86_64).

## 3. Environments

- **Machine prerequisites (checked 2026-11-11):** QNX SDP 8.0 at `machine.qnx_sdp` (present, Hypervisor `qvm` x86_64
  present), licence at `machine.qnx_license` (present, educational: learning use, no QNX binaries/images/licence in git;
  mounted read-only into builds via harness `run.mounts` `${qnx_sdp}` / `${qnx_license}`), `/dev/kvm` + `kvm_intel nested=Y`,
  disk 261 GB free (need 20–30 GB for the S-CORE Bazel cache and QNX images).
- **Build and unit:**
  - WP-01/02 `vecu/s-core`: factory harness `harness/vecu-s-core.yaml` (Linux unit tests, `--network none`), plus a QNX
    cross-build step `bazel build --config=score-qnx-x86_64` (QCC from the mounted SDP; no download from qnx.com).
    Re-seed `cc_s-core/.nivi-repo-cache/` as in REQ-001 (A7 r3 m-24) if the harness needs it.
  - WP-03 `vecu/hpc`: **new harness** `harness/vecu-hpc.yaml` (B0: shellcheck + image-build dry run without the SDP;
    with the SDP mounted: `mkqnximage`/`mkifs` image build + boot smoke test in QEMU/KVM in the runner container).
  - WP-04 `xverse-studio`: factory harness `harness/xverse-studio.yaml` (pytest of studio-api, `xdl_bridge.py validate`
    of the new project XDL; `autoverse-platform` byte-identical check).
  - WP-05 `bridges/carla`: **new harness** `harness/bridges-carla.yaml` (pytest in a venv, no CARLA server).
- **Integration (B11):** the factory twin (`config.yaml twin`, own Docker network 172.31.142.0/24, own Zenoh router) with
  `bridge-e2e` from the pinned image and the hpc runner container; never `xverse-someip` or `:7447`.
- **System (B13/B14):** Studio run of the new card through `studio_run.py` on the factory's Studio worktree. **studio
  runs: ask** (request setting) — the PO is asked before each run (desktop takeover). Only while no external device
  (Pi 172.31.42.22) answers and no other 0x0BB8 offer runs (SYS-21). The deployed stack and its images are untouched;
  `golden-guard.sh` before and after.

## 4. Stage (§18.2)

Flow **company** (settings): contract at H1, all five packages in parallel, one integration, one H2. HPC is one new ECU
plus Studio changes, so the company flow already is the one-ECU pilot the factory recommends for a new stack.
The critical path is WP-03 (QNX image + hypervisor) → WP-02 (middleware on QNX) → WP-01 (app on QNX); WP-04 can build
and unit-test its provider against a stub readiness signal in parallel.
**Quota impact:** 5 packages vs 7 in REQ-001 (89.7 M Phase B context) → forecast ≈ 64 M, inside the 120 M budget; the
QNX image work (WP-03, never built by the factory) is the main risk to that estimate.

## 5. Risks and dependencies

| ID | Risk / dependency | Shared contract | Mitigation |
|---|---|---|---|
| R-01 | WP-01/02/03 meet on the PVM: boot entry, `/data/score` layout, `/data/apps` extension point | UC §11.4–§11.5, SYS-01, SYS-06 | B2 architect fixes the PVM file layout in the SWE.2 architecture before crews start |
| R-02 | 0x0BB8 / 0x1234 IDs of the Studio `bridge-e2e` image differ from the catalog | §4 SIG-05, SIG-08 (OP-20), SYS-17 | the pinned image digest (ADR-06) is the contract; no change to the bridge |
| R-03 | WP-02 SD offer period drives WP-03 HEALTHCHECK and WP-04 run end | SYS-05, SYS-22, §7.5 (OP-30) | WP-02 publishes the configured `cyclic_offer_delay`; WP-03 probe uses it |
| R-04 | QNX build needs the machine SDP and licence; CI elsewhere has none | STK-08, STK-09, SYS-07, SYS-12 | build steps skip with a clear message without the SDP; Studio refuses the card (SYS-12) |
| R-05 | QNX Hypervisor inside QEMU needs nested KVM; boot time near the 120 s readiness bound | SYS-05 (120 s start period) | measure on the first bench (OP-26); report, do not silently raise the bound |
| R-06 | Fix 4 (20 ticks) changes REQ-001 AEB timing | A4f #7 | applies only to runs from the `nivi/hpc` branch; REQ-001 retest before adoption |
| R-07 | `plan_repo` (phaseb.py) does not recognise `xverse-studio` as a repo path in this table | — | B2 architect names `repo: xverse-studio` for WP-04 (factory backlog item, not changed during this run) |
| R-08 | Disk: S-CORE QNX Bazel cache + QNX images + Studio | — | diskguard (`config.yaml disk`), prune superseded harness images |

## 6. Certified platform

Platform `score-qnx-x86_64-qemu` v0.1 is a recipe only (status `defined`, never built) and its refs point at the
distil-only reference repo `vecu/adaptive_autosar_ecus`. **PO decision (request text, recorded 2026-11-11): rework the
platform for the vNext base** = "Change the platform (new candidate version)". Candidate: components on `vecu/hpc`
(runner, image, hypervisor: XV-HPC) and `vecu/s-core` (mw::com config, gatewayd/someipd, toolchain config: SCORE-COM),
refs = the vNext pins above, ecus `[hpc]`, consumer features: `hpc` (REQ-002). See the `nivi_platform.py` output below.

`nivi_platform.py pin REQ-002`: nothing pinned; `impact REQ-002`: "none of the feature's ECUs runs on a registered
platform" (v0.1 names ECU `radar-fusion-score-qnx` and the reference repo). Consequence (conductor, autonomous policy,
consistent with the PO's harvest decision): REQ-002 pins **no** platform and no candidate is proposed now; the platform
definition is reworked for the vNext base (ecus `[hpc]`, components on `vecu/hpc` + `vecu/s-core`, refs = the vNext
pins, v0.1's reference-repo refs dropped) by the **harvest** (B16) from what Phase B proved, and certified/released by
the PO after H2. B2's platform check therefore does not block WP-02/WP-03.
