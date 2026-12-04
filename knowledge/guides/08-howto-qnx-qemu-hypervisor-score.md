---
id: xverse-guide-08-qnx-qemu-hypervisor-score
title: "How to: QNX in QEMU/KVM, the QNX Hypervisor, and Eclipse S-CORE as the middleware on QNX"
source: xverse-guide
path: knowledge/guides/08-howto-qnx-qemu-hypervisor-score.md
written: 2026-11-09 (facts checked on one developer machine the same day; v0.22: machine paths made generic)
---

# How to: QNX in QEMU/KVM, the QNX Hypervisor, and S-CORE on QNX

This guide is a map. The details are in the X-Verse sources and their knowledge-transfer (KT) documents, which
this guide names. Read the named file before you change anything.

> **Portability (v0.22).** `$QNX_SDP` and `$QNX_LICENSE` are the machine paths in `config.yaml machine:` (each
> computer sets its own in `config.local.yaml`). `<autoverse>/vecu/adaptive_autosar_ecus/...` is the X-Verse
> hackathon branch (`dev/sdv-hackathon-2026`), which is **not** part of the Studio handoff: a machine without it uses
> the factory's distilled version in `knowledge/platforms/qnx-score/` (written by the harvest step) and the public
> S-CORE `reference_integration` QNX images. Sections 1 and 3 describe that branch as it was on 2026-11-09.

## 1. What existed on the reference developer machine (2026-11-09)

| Piece | Where | State |
|---|---|---|
| QNX SDP 8.0 (QCC, `mkqnximage`, `mkifs`) | `$QNX_SDP` (config `machine.qnx_sdp`) (`source $QNX_SDP/qnxsdp-env.sh`) | installed, **educational licence** (`$QNX_LICENSE/license (config `machine.qnx_license`)`). Learning use only: QNX binaries and images never go into git. |
| QNX Hypervisor 8.0 group | `$QNX_SDP/target/qnx/x86_64/sbin/qvm`, `…/aarch64le/sbin/qvm`, `libhyp*.a`, vdevs in `…/x86_64/lib/dll/` | installed |
| KVM + nested KVM | `/dev/kvm` (group `kvm`), `kvm_intel nested = Y` | ready. Nested KVM is needed because the QNX hypervisor runs inside the QEMU guest. |
| QEMU | inside the runner container (not on the host) | `ctl.sh image` builds the runner image |
| **CAPI radar-fusion ECU on QNX, QEMU twin** | `<autoverse>/vecu/adaptive_autosar_ecus/qnx` (`ctl.sh`), container `xverse-adaptive-autosar-qnx`, runner `172.31.42.12` on `xverse-someip` | built and tested. Plain and `--hyp` variants (QNX PVM + Linux GVM). |
| **S-CORE radar-fusion ECU on QNX** | `<autoverse>/vecu/adaptive_autosar_ecus/score` (`ctl.sh`) | **Raspberry Pi 4 only** (aarch64, `--config=qnx-aarch64`, `172.31.42.22`), plain and `--hyp`. Linux x86_64 Docker variant for comparison. **The QEMU twin is the open item** ("Twin (QEMU): next", `score/README.md` status table, `score/docs/KNOWLEDGE_TRANSFER.md` §14 item 3). |
| S-CORE middleware sources (Linux ADAS vECU) | `<autoverse>/vecu/s-core/cc_s-core` | has `--config=score-qnx-x86_64` (`score.bazelrc/score_toolchain.bazelrc`: QCC + IFS toolchains, SDP 8.0.4) |
| Upstream references | S-CORE `reference_integration` (`images/qnx_x86_64`, `images/qnx_aarch64`, `bazel run --config=qnx-… //images/…:run`, ssh `-p 2222`), `toolchains_qnx`, `qnx_unit_tests` (QNX microVM test runner) | in `score-kb` (`score-kb query "…" --source github`) |

## 2. Layers: who runs on what

```text
 Ubuntu host (KVM, nested)                                   X-Verse network xverse-someip 172.31.42.0/24
 └─ Docker runner container (QEMU, /dev/kvm, tap)  ─────────  bridge-e2e .2 · S-CORE ADAS .3 · Zenoh router
    └─ QEMU/KVM x86_64 VM: QNX Neutrino 8.0  (the twin, plain variant)
       ├─ middleware: CAPI (ara::com, emd, smd, nsomeipd)            ← ../qnx today
       │          or  S-CORE (mw::com/LoLa, gatewayd, someipd/vsomeip) ← ../score on the Pi; twin = TO DO
       └─ --hyp: the same QNX as hypervisor host (PVM)
          └─ qvm process → Linux guest VM (GVM, Ubuntu user space, vsomeip), private VM link vp0
```

The SOME/IP contract is the same for every variant: RadarService 0x1234 in, WarningService 0x0BB9 out
(`score/platform/gateway_mw_someip_config.json`). Only one radar ECU may offer 0x0BB9 at a time, so stop the
others first (`score/ctl.sh` line ~35).

## 3. Run the existing QNX twin (CAPI) in QEMU

```bash
cd <autoverse>/vecu/adaptive_autosar_ecus/qnx
./ctl.sh deps                 # Docker/KVM, CAPI, SDP + licence, Hypervisor group
./ctl.sh build                # platform, fusiond, mkqnximage image + QEMU runner image, unit tests
./ctl.sh up && ./ctl.sh status
./ctl.sh shell | sh <cmd> | console | logs | applog -f
./ctl.sh test                 # stand-alone e2e + QNX qualification suite
./ctl.sh down
```

Hypervisor variant: prefix every command with `--hyp` (`./ctl.sh --hyp build|up|test`), then
`--hyp gvm-status | gvm-console | gvm-log -f | gw-log -f | gvm-shell`. The runbook and debug commands are in
`qnx/docs/QNX_KNOWLEDGE_TRANSFER.md` ch. 12 and 20–23, and the design is in `qnx/docs/GVM_ARCHITECTURE.md`.

## 4. S-CORE as the middleware on QNX

How the build works: Bazel 8 runs in the S-CORE devcontainer (`score/tools/bazel.sh`).
- Pi build: `./ctl.sh build` = `bazel build --config=qnx-aarch64 <app> //platform:all //platform/serializer:someip_scalar_serializer`.
- Unit tests: `./ctl.sh test`.
- Middleware processes on QNX: `someipd` (vsomeip 3.6.1) ⇄ (socom, QNX message passing) ⇄ `gatewayd` ⇄
  (`mw::com` / LoLa shared memory) ⇄ the app.
- `mw_com_config.json` sets the subscribers. Use `maxSubscribers: 2` when the guest VM also needs the data (§16.13).

Read first: `score/README.md`, then `score/docs/KNOWLEDGE_TRANSFER.md`:
- §2–§7: S-CORE in one page; CAPI ⇄ S-CORE concept by concept; processes and IPC; the build;
- §9: debugging layer by layer;
- §10: gotchas, such as the QNX send-in-handler deadlock and the gateway split;
- §11: dropping in a ported app;
- §16: the ported app, zero to hero;
- §17: the command reference.

## 5. Plan: the S-CORE QNX twin in QEMU (the vECU to build)

Goal: the same S-CORE ECU as `score/`, on QNX x86_64 in the QEMU twin, with the plain and `--hyp` variants, so it
runs in the full simulation without the Pi.

Template: take the runner, image and network parts from `qnx/`, and the middleware, app and config from `score/`.

Steps (to run as a NIVI factory request, golden rule: worktree, local `nivi/*` branch):
1. **Toolchain:** add an x86_64 QNX config in `score/.bazelrc`, modelled on S-CORE's `score-qnx-x86_64` (`cc_s-core/score.bazelrc/score_toolchain.bazelrc`) and the existing `qnx-aarch64` twin config. Use the local SDP, with no download from qnx.com.
2. **Build:** `ctl.sh build --twin`: app + `//platform:all` + serializer for x86_64-qnx.
3. **Image:** stage `/data/score` (start/stop scripts, configs, binaries) into the twin image built by `qnx/image/build-image.sh`. Use the same `/data/ecu-start.sh` boot entry as the Pi, so that the image differs only in `/data`.
4. **Run:** reuse the runner container and IP of `qnx/` (`172.31.42.12`). Twin and CAPI twin are mutually exclusive: one 0x0BB9 offer at a time.
5. **Hypervisor:** `--hyp`. Reuse the `qnx/` PVM/GVM pieces, plus the S-CORE VM-link gatewayd/someipd pair (as on the Pi).
6. **Launcher:** `run_autoverse.py --radar-ecu score-twin[-hyp]` (CRLF file: edit in place).
7. **Tests:**
   - unit tests on target (`qnx_unit_tests` pattern or `qnx/tests/run_qnx_tests.sh`);
   - `../test-harness/run_standalone.sh --ecu score-twin`;
   - X-COM check;
   - full simulation.
8. Update `score/README.md` status table and the KT, then run `xverse-kb refresh`.

Constraints:
- Educational QNX licence: learning use, no QNX binaries in git.
- Disk: the S-CORE Bazel cache and the QNX images need about 20–30 GB free.
- The Pi (`172.31.42.22`) and the twin must not both offer 0x0BB9.

## 6. Skills

- `/xverse-qnx <question or task>`: run, inspect and debug QNX vECUs (twin, `--hyp`, Pi) with the right `ctl.sh` command and KT chapter.
- `/xverse-qnx-score <question or task>`: S-CORE as middleware on QNX: build, config, porting from CAPI, debugging.
- `/xverse-qnx-vecu <description>`: plan, and on approval implement through `/nivi`, a QNX vECU in QEMU with S-CORE (plain or `--hyp`).
