# REQ-002 / UC-002 HPC: grounding facts (A2, 2026-11-11)

## vNext base (source: vnext, Studio-pinned)
- Workspace `~/xverse-ws` (config `vnext.workspace`): xverse-studio `382c157a` (branch feat/autoverse-reproduction-guide), xverse-platform `12615d402`, autoverse `6000fa7`. `xdl_bridge.py doctor`: mode studio, reference plan matches baseline, pinned platform published, Studio installed.
- The user's xverse-studio working tree has local, uncommitted edits (`providers/autoverse/native_transport.py`, `worker.py`) and the patches `~/xverse-ws/{native-transport-latest-value,local-carla-quality-low,local-vehicle-20-ticks,local-studio-changes}.patch`: these are the four runtime fixes the PO wants as their own work package on the factory's xverse-studio branch (never applied to the user's checkout).
- Studio example cards are defined in `services/studio-api/src/xverse_studio/blueprints/autoverse.py` (`example()`, `platform_example()` id `autoverse-platform`, provider `autoverse.platform`, contract `autoverse-platform-contract.json`). The new card is a separate entry; `autoverse-platform` stays byte-identical.
- XDL rules and the `score` element's 8 interfaces: `~/xverse-factory/knowledge/guides/09-xverse-studio-and-xdl.md` §4 (cruise-input, cruise-output, controller-clock-milliseconds, controller-cruise-engagement, controller-speed-increment, controller-target-output, controller-radar-distance, controller-obstacle-level). "1:1 port" = these 8 interfaces with units and wire types unchanged. A second realization = new Deployment target (`targetClass: virtual-machine`), not a new System element (guide 09 §5).
- Provider today pins container `docker_setup-adas_score-1` for `score` (`providers/autoverse/installation.py`); a QNX realization needs provider enrolment of a QNX runner container (guide 09 §5 step 4).

## S-CORE cruise control (the app to port)
- Pinned sources `~/xverse-ws/autoverse/vecu/s-core` (adas_s-core, `320508a`), `cc_s-core/score/cruise_control`, integration `cc_s-core/tests/integration/{gatewayd,someipd,gateway_mw_someip_config.json,vsomeip.json}`.
- `cc_s-core/score.bazelrc/score_toolchain.bazelrc:19-28` already defines `--config=score-qnx-x86_64` (QCC + IFS toolchains, `x86_64-qnx-sdp_8.0.0`).

## QNX (machine only, educational licence)
- `machine.qnx_sdp` = `~/qnx800` (present, Hypervisor `target/qnx/x86_64/sbin/qvm` present), `machine.qnx_license` = `~/.qnx` (present). `/dev/kvm` present, `kvm_intel nested = Y`. Disk: 261 GB free.
- Guide `~/xverse-factory/knowledge/guides/08-howto-qnx-qemu-hypervisor-score.md` §2 layers, §5 plan for the S-CORE QNX twin (runner container + QEMU/KVM, PVM via `--hyp`).
- The pinned autoverse `6000fa7` has no `vecu/adaptive_autosar_ecus`: the factory brings the QNX parts (PO decision).

## References (read-only, distil-only; never referenced by factory output)
- `~/autoverse/vecu/adaptive_autosar_ecus/qnx` (CAPI QNX twin: ctl.sh, image/, gvm/, qemu_digital_twin/, docs/QNX_KNOWLEDGE_TRANSFER.md, GVM_ARCHITECTURE.md)
- `~/autoverse/vecu/adaptive_autosar_ecus/score` (S-CORE on QNX, Pi aarch64 + Linux x86_64; README status "Twin (QEMU): next"; docs/KNOWLEDGE_TRANSFER.md)

## ECU inventory (evidence: config.yaml liverun.ecu_runtime, vnext.elements)
| ECU | Class | Evidence |
|---|---|---|
| hpc | new | not in ecu_runtime / signal catalog; realizes XDL element `score` on QNX 8.0 Hypervisor PVM + S-CORE |
| xverse-studio | modified | new card, provider/blueprint for the QNX realization, 4 runtime fixes |
| vcu, xcom-gateway (bridge-e2e), carla-sim | existing | unchanged; regression only |
| aaos-cluster | existing | in the System (consumer of cruise-target / obstacle-level), unchanged |
| score-adas | existing in X-Verse, **obsolete in the factory catalogue only** (replaced_by hpc); its container stays in the user's stack |
