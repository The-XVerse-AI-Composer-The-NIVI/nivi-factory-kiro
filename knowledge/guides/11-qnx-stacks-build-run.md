# 11 — QNX stacks: build, package and run (S-CORE or CAPI on QNX; twin, hypervisor, Raspberry Pi)

Distilled from the PO's own proven projects (read-only references, never copied blindly; cite them):
`~/autoverse/vecu/adaptive_autosar_ecus/` = `qnx/` (the QNX base: image, QEMU twin, hypervisor, Pi 4, Qualcomm),
`score/` (Eclipse S-CORE on QNX, on the Pi since 2026-10-29), `capi/` (AUTOSAR CAPI on QNX), `interface/CONTRACT.md`,
`test-harness/`. Long form: `qnx/docs/QNX_KNOWLEDGE_TRANSFER.md` (§14 gotchas, §21 hypervisor runbook, §31 new PC,
§32 Pi) and `score/docs/KNOWLEDGE_TRANSFER.md` (§7 build, §8 deploy, §10 gotchas, §11.2 QNX app rules, §16 recipe).
REQ-002 (HPC twin, 2026-11-13) re-learnt most of this the hard way: findings F-Q1…F-Q5 at the end.

**QNX = educational licence, learning use.** SDP and licence come only from the machine (`config.machine.qnx_sdp`,
`qnx_license`), mounted read-only (except the licence lock, see C-2); no QNX binary, image or licence file in git.

## A. The stack map
- **Base: QNX Neutrino 8.0** on one of: the **QEMU/KVM twin** (x86_64, runner container on `xverse-someip`),
  the **QNX Hypervisor** variant (the QNX ECU is the host = PVM, a Linux guest = GVM), a **Raspberry Pi 4** (aarch64),
  a Qualcomm SA8755P board.
- **Middleware: one at a time** on an ECU: AUTOSAR **CAPI** (`capi/`) **or** Eclipse **S-CORE** (`score/`). Both offer
  the same SOME/IP services (contract `interface/CONTRACT.md`); two running offers of one service = conflict.
- **Address plan 172.31.42.0/24** (bridge-e2e .2, Linux ECU .10, twin .11/.12, Pi .22, HPC PVM .20). The twin network
  (`xverse-someip`, Docker bridge) and the Pi network (`opendut-tester`, macvlan on the Pi link) use the same subnet,
  so **only one exists at a time**: `~/xverse-tryout/hpc/diag/net-switch.sh pi|twin` (REQ-002). Constitution v1.3:
  the twin runs only while no external device (Pi) is reachable.
- **Everything the ECU writes is on `/data`** (qnx6). `/` is the read-only IFS, `/system` the QNX base. The boot hook
  runs `/data/ecu-start.sh`; `/data/ecu-stack` names the middleware (`capi` | `score`).

## B. Machine prerequisites (check before planning; P-002)
| Need | Why | Automatic? |
|---|---|---|
| Docker for the user | every build runs in a container; the twin runs in a runner container | yes |
| `/dev/kvm` (+ `nested=1` for the hypervisor) | QEMU with KVM; GVM = VM inside the PVM | BIOS by hand |
| **QNX SDP 8.0** (`~/qnx800`) | `qcc`/`q++`, target libraries, `mkqnximage`, `mkifs` | **no**: myQNX Software Center |
| **QNX licence** (`~/.qnx/license`) | the SDP tools refuse without it | **no**: activate the key |
| QNX Hypervisor group (`com.qnx.qnx800.target.hypervisor.group`) | `qvm`, vdevs, `vpctl`, `mods-vdevpeer-net.so` | **no**, hypervisor only |
| Internet on the first build | devcontainer, Bazel modules, vsomeip/Boost sources | – |
Scripts only **check** these and print how to get them (reference: `qnx/ctl.sh deps`); they never download QNX,
copy an SDP from another PC or store credentials. **No SDP/licence → ask the PO** (install, or the same ECU as
S-CORE + app in a Linux container `score-linux-x86_64`, QNX-only requirements "not verifiable on this machine").

## C. Building S-CORE for QNX with Bazel (reference `score/tools/bazel.sh`, KT §7)
1. **Image:** S-CORE's own `ghcr.io/eclipse-score/devcontainer:v1.11.0` (Bazel 8.7.0); repo mounted at `/work`.
2. **Local SDP instead of the qnx.com download:** `score_bazel_cpp_toolchains` would fetch the SDP with a myQNX login.
   Override the package with a folder of **links** to the mounted SDP + S-CORE's package BUILD:
   `--override_repository=score_bazel_cpp_toolchains++gcc+score_qcc_<arch>_toolchain_pkg=<pkg dir>`,
   SDP mounted at `/opt/qnx800:ro`, licence at `/opt/score_qnx/license` (C-2: the licence wants a lock file; the
   CAPI build mounts `~/.qnx` read-write, the S-CORE build worked read-only). Tool names: aarch64
   `aarch64-unknown-nto-qnx8.0.0-*`, x86_64 `x86_64-pc-nto-qnx8.0.0-*` (`ntox86_64-*`).
3. **`qcc`/`q++` wrappers** in the package `bin/`: S-CORE sets `QNX_HOST`/`QNX_TARGET` relative to Bazel's cwd; inside
   CMake/configure builds (Boost, vsomeip via rules_foreign_cc) that fails with "Failed to open licensing library";
   the wrappers switch to the absolute `/opt/qnx800/...` paths only then.
4. **Known breakages and fixes:**
   - `score_devcontainer@1.11.1` yanked / checksum changed → `single_version_override(... "1.11.3")` in MODULE.bazel
     (reference fix), or a repository cache holding the verified archive (factory harness `.nivi-repo-cache`;
     the cache must be **writable**).
   - rules_foreign_cc builds GLib/pkg-config and fails (`'asm' undeclared`) → register the preinstalled toolchains
     (`register_toolchains(...preinstalled_pkgconfig..., ...preinstalled_make...)` or
     `--extra_toolchains=@rules_foreign_cc//toolchains:preinstalled_pkgconfig_toolchain`).
   - **vsomeip 3.6.1 / Boost 1.87 do not compile for QNX 8.0 unpatched** (`SO_BINDTODEVICE` not declared; `SA_RESTART`
     is commented out in QNX's `signal.h`, so `_QNX_SOURCE` does not help). Upstream `inc_someip_gateway` patches both:
     a root module that declares its own `@vsomeip`/`@boost` must apply the same patches
     (`patch_strip = 1`, `@score_someip_gateway//:third_party/vsomeip-qnx8.patch` before `vsomeip-no-werror.patch`;
     `@score_someip_gateway//:third_party/boost-asio_qnx.patch`). The Pi build worked because it built the gateway's
     patched copy (REQ-002 F-Q6).
   - x86_64: `score.bazelrc` registers `ifs-x86_64-qnx-sdp_8.0.0` while MODULE.bazel declares the IFS toolchain with
     `sdp_version = "8.0.4"` (target `ifs-...-8.0.4`) → align the version (the SDP here is 8.0.0).
5. Versions in one place: `MODULE.bazel` (`score_communication` 0.3.0, `score_someip_gateway` =
   `eclipse-score/inc_someip_gateway`, vsomeip 3.6.1 from COVESA with `third_party/vsomeip-no-werror.patch`,
   `someipd-eventgroup-subscribe.patch`). A version mismatch shows at build time, not run time.

## D. Packaging for the ECU (reference `score/tools/stage.sh`)
- `score/{bin,etc,lib}`: `someipd`, `gatewayd` (two: `gatewayd_in`/`_out` when the app sends from a handler, E-1),
  the app; configs (`*.bin` from the gateway config generator, `mw_com_config.json`, `vsomeip.json`, `logging.json`).
- **Libraries: follow `NEEDED` recursively** (`readelf -d`) from every binary and the serializer plug-in; take each
  from the Bazel output first (`libvsomeip3.so.3`, `-cfg`, `-sd`, `-e2e`, `score_com_serializer.so`), then from the
  SDP target libs (`target/qnx/<aarch64le|x86_64>/{lib,usr/lib}`: `libc++.so.2`, `libfsnotify.so.1`); skip what the
  QNX base image has (`libc.so.6 libm.so.3 libgcc_s.so.1 libsocket.so.4 libregex.so.1 libslog2.so.1`); **fail with
  `MISSING library: <lib>`** when one is found nowhere. S-CORE's QNX toolchain uses **libc++**, not libstdc++.
- The serializer plug-in `score_com_serializer.so` is the platform's own (typed SOME/IP scalars), not the stock one.
- Image binaries need `perms=755` (`mkqnx6fsimg` drops host permissions). A flat VMDK (`disk-qemu.vmdk`) is only a
  descriptor: ship its extent file (`disk-qemu`) with it.

## E. Running on QNX (reference `score/qnx/start-score.sh`, `qnx/ecu-start.sh`; KT §10, §11.2; QNX KT §14)
1. **No `Send()` (or other blocking mw::com call) inside a receive handler**: LoLa notifications are QNX message
   passing; it deadlocks with gatewayd (first sample, then nothing; `pidin` REPLY↔REPLY + MUTEX). Queue and send from
   another thread, or run one gatewayd per direction. Works on Linux, fails on QNX: test on QNX.
2. `LD_LIBRARY_PATH=$D/lib:/proc/boot:/system/lib:/lib:/usr/lib` before starting anything.
3. **LoLa's `/tmp_discovery`**: `/` is read-only, so `mkdir -p /data/var/tmp_discovery && rm -rf /data/var/tmp_discovery/*;
   [ -e /tmp_discovery ] || ln -sP /data/var/tmp_discovery /tmp_discovery` (else `mkdir … Function not implemented`,
   "Could not create partial restart directory"). Clean `/dev/shmem/lola-*` and stale `vsomeip*` sockets at start.
   The same pattern for other writers (`ln -sP /data/var/run /run` for CAPI's emd; `/tmp` → `/data`).
4. Flags: `--service_instance_manifest <file>` (app, gatewayd), `--configuration` (gatewayd, someipd); handler captures
   small (one pointer).
5. Stop with `slay -f -s KILL` + a wait loop (`slay -Q` leaves daemons); processes are not restarted.
6. Shell is **ksh** (no bash); process check `pidin -F "%N" | grep -x name` (`pidin -p` exits 0 without a match);
   `tail -n 1 -f`. Priority 0 = idle on QNX.
7. SOME/IP capture on the twin: on `tap0`, not `br0`. someipd subscribes with the configured eventgroups (patch).
8. Hypervisor: GVM needs nested KVM; a service the guest also consumes needs `maxSubscribers: 2`.

## F. Raspberry Pi 4 (reference `qnx/boards/rpi4`, score KT §8)
One middleware on the card, changed like a full flash: `score/ctl.sh image|install|flash|deploy|up|down|capi`
(OTA full flash = `mkqnximage --update=all`). The Pi is 172.31.42.22 on the Pi link; its Ethernet degrades after big
transfers (soft reboot, power supply). Switch the host network to the Pi plan first (`net-switch.sh pi`), and back
(`net-switch.sh twin`) for the twin. Same tests as the twin (G).

## G. Tests that prove a QNX ECU (reference `test-harness/`)
`run_standalone.sh --ecu <variant>` (end to end against the contract vectors `interface/vectors.csv`), `xcom_sweep.py`
(through bridge-e2e and Zenoh), `board_check.sh` (board facts). A QNX package is proven only when its **QNX build ran**
and its **image booted and offered** (health within budget, processes present, SD offer seen) — a declared harness
step that never ran is not proof (lesson L-19).

## H. REQ-002 findings this guide would have prevented
| # | Finding | Section |
|---|---|---|
| F-Q1 | IF-01 archive `.tar` but the image team extracts `.tar.gz` | contract must name the format (D) |
| F-Q2 | QNX build needed the local-SDP recipe + 4 fixes | C |
| F-Q3 | `disk-qemu.vmdk` shipped without its extent | D |
| F-Q4 | `someipd`: `Could not load library libvsomeip3.so.3`; serializer missing too | D, E-2 |
| F-Q5 | LoLa `mkdir … Function not implemented` | E-3 |
| F-Q6 | root `@vsomeip`/`@boost` without upstream's QNX patches: `SO_BINDTODEVICE`/`SA_RESTART` undeclared | C-4 |
| net | twin network unusable: the Pi macvlan held the same subnet | A |
