# qnx-score: S-CORE (someipd, gatewayd, apps) on QNX 8.0 in a QEMU PVM (REQ-002 `hpc`)

Recipe (proved by REQ-002 harness `qnx_build`, `qnx_boot`, 29 vecu/hpc shell tests):
1. Build: `bazel build --config=score-qnx-x86_64 //deployment/hpc:hpc_bundle` (SDP mounted at `/opt/qnx800`; target libs `/opt/qnx800/target/qnx/x86_64/{lib,usr/lib}`); warm ~45 s, cold harness check ~4 min.
2. Image: `mkqnximage` output + bundle staged to the PVM `/data` (`image/stage-data.sh`); copy the vmdk extent too (traps.md).
3. Run: runner container (`/dev/kvm`, `/dev/net/tun`, NET_ADMIN, network `xverse-someip`, image folder mounted `:ro`), `ctl.sh up|down|logs|deps|bridge-config`; PVM access via `/runner/pvm-exec`.
3b. Unit tests (no QNX/KVM): `bash tests/run_tests.sh --junit /out/junit.xml`; live scripts need SDP + KVM.
4. Health: `runner/healthcheck.sh` (SD offer age ≤ 2500 ms, awk doubles).
5. Bridge: own `hpc-someip-bridge` container with `ctl.sh bridge-config` (see traps.md).

Machine keys: `config.yaml machine:` QNX SDP root and a released image folder (never a path in a try-out build dir, guide 10 L-26).
Cross-team build option (`apply_delta_once`): guide 10 L-28. Templates: none kept here (working files live in the released `vecu/hpc` package).
Traps: `traps.md`. Sources: `SOURCES.md`.
