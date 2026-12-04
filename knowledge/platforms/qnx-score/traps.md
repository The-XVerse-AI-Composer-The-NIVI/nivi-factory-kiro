# qnx-score traps (S-CORE on QNX 8.0 in a QEMU PVM, REQ-002)

One line each: symptom | cause | fix | where.

- Bazel analysis fails `No repository visible as @platforms` | main module has no `platforms` bazel_dep, so `select({"@platforms//os:qnx":..})` fails | add the dep, or select on a main-repo `config_setting` (`//deployment/hpc:qnx`); a `use_repo_rule` repo cannot see `@platforms` at all | deployment/hpc/BUILD.bazel
- QNX platform label | – | `@score_bazel_platforms//:x86_64-qnx-sdp_8.0.0-posix`; config `--config=score-qnx-x86_64` | harness qnx
- vsomeip/boost fail to build for QNX | root `@vsomeip`/`@boost` lack patches | apply `@score_someip_gateway//third_party/{vsomeip-qnx8,boost-asio_qnx}.patch` + `CMAKE_SYSTEM_NAME=QNX` (rules_foreign_cc#869) | third_party/vsomeip.BUILD.bazel (hpc variant)
- Bundle needs single vsomeip libs / gateway serializer plug-in | – | `filegroup(srcs=['@vsomeip'], output_group='libvsomeip3.so.3')`; plug-in `@score_someip_gateway//score/serializer:null_serializer` | deployment/hpc hpc_bundle + stage_libs.sh
- `-Werror` rejects `InitializeRuntime(argc, argv)` (deprecated, score_communication) | COMPILER_WARNING_FEATURES | `InitializeRuntime(RuntimeConfiguration{score::filesystem::Path{manifest}})` | deployment/hpc/bench
- mw::com `SetReceiveHandler` lambda too big | capture limit ~24 B (`move_only_function<void(),32>`) | capture a pointer to a context struct | bench helpers
- `PreSerializedData::data` is `std::byte[]` | – | `memcpy` it, no string cast | bench helpers
- A Starlark transition cannot set `--define` | Bazel limitation | `//command_line_option:copt` (`-DMACRO`) in a transition rule; prove it with a `_validation` output of a `cc_library` that `#error`s without the macro | deployment/hpc/defs.bzl
- Stale `qnx-build.log` | log is appended across runs | read the tail; first bazelisk line has the real start time (mtime does not); an error at `+_repo_rules+vsomeip/BUILD.bazel:41:6` = the old cmake vsomeip file | /tmp/nivi-qnx-*/qnx-build.log
- Licence guard `! git -C /home/source ls-files | grep ..` never checks | try-out clone is a worktree: `.git` points to a host path not mounted in the container; pipeline exits 0 | run the guard on the host clone | SCORE-COM harness.yaml qnx_build
- `mkqnximage` `disk-qemu.vmdk` unusable alone | monolithicFlat descriptor; the extent file `disk-qemu` (~460 MB) must sit next to it, else `qemu-img create -b` fails | copy both; parse the `RW ... FLAT "<file>"` lines | vecu/hpc image/build-image.sh
- Runner container loses default route after bridging eth0 | `ip addr flush dev eth0` | save the gateway, `ip route add default via <gw> dev br0`; join multicast by ifindex (`ip_mreqn`), not INADDR_ANY (ENODEV) | vecu/hpc runner
- vsomeip log `Didn't receive a multicast SD message for 1100ms` every 1.1 s | PVM SD multicast not looped back (no route) | fix the multicast route on the bridge/host (`ip route get 224.244.224.245` must name the someip network) | qnx-boot-collect.log
- Where are boot logs | – | `qnx-boot-console.log` = runner stdout (QEMU + QNX serial); `qnx-boot-collect.log` = PVM `/data/log/*.log` (ecu-start, someipd, gatewayd, vsomeip, apps) | b11 qnx_boot
- `bridge-e2e` image has no routingmanagerd, no config mount | runs `cd build && ./gateway`, host net, `/tmp` bind; uses `VSOMEIP_CONFIGURATION` if set else `../config/vsomeip.gateway.json` | a replacing ECU runs its own bridge container with its own vsomeip json (routing=gateway, unicast .1, SD 224.244.224.245:30490) | vecu/hpc runner/vsomeip.bridge-hpc.json
- Bench tests that depend on a live PVM must FAIL, not skip, without `PVM_SSH`/`BENCH_BIN` | silent skip reported as pass | keep FAIL | SCORE-COM tests/integration/hpc_bench
- A bench probe that owns a skeleton (`cc/output`) while the app runs | two skeletons | `slay -f <app>` first, restart in `finally` | pvm_bench.py itc03
- Host load average ~40 makes XV-STUDIO harness fail a different 10-20 tests per run (`BACKEND_TASK_STILL_ACTIVE`, `cleanup: unknown`) | 10 s `until()` waits | check `uptime` first; rerun on a quiet host; quick run ~7 min, 5 baseline-red | xverse-studio harness
- Test names in `tests.yaml` | testlint looks for the name as written; dotted `Class.test_x` is not found (TL-09) | list the bare function name | SCORE-COM tests.yaml
- Studio tests patch `DockerCli._run` | a callable instance is not bound, so `cli` shifts the args | patch with `lambda cli, *args:` | xverse-studio tests
- Tests build `AutoverseExecution` via `__new__` (no `__init__`) | new instance attributes missing | class-level default | xverse-studio execution.py
- Studio `/projects/imports` rejects `evidence/*` | allow-list in `security/files.py` | wrap `projects.import_archive/create` in `api/exchange.py install_exchange` (route registered earlier; Studio-version specific) | xverse-studio
- Review pattern (14 of 28 majors): changed code with no test (`ParseSd`, `start_bridge`, `inspection_host`, discarded-sample no-notify) | tests written for the SWR, not the changed lines | check coverage of changed lines first; each fix gets its own test | reviewer check 6
- Review pattern: `re.search("apply_delta_once", BUILD)` matches a comment, test is hollow | text grep | assert on the built/analysed artefact (aquery, decoded flatbuffer config) | SCORE-COM tests
- ubuntu:22.04 `mawk` clips `printf %d` | see guide 14 H-17 | – | –
- LoLa latency bench: first Send to a new consumer pid blocks ~50 ms once | `CreateNewClient` kStateRetryDelay 50 ms (message_passing_client_cache.cpp:132-147) | warm up before the measured series | SCORE-COM bench
- SOME/IP over UDP: several messages per datagram (vsomeip packs queued notifications) | receiver reads one per datagram | walk messages by the length field (bytes 4..7 = 8 + payload); `SplitDatagram` in bench/someip_wire.h (suspected cause of COM-ITC-03 "0 received", not proven on the wire) | SCORE-COM bench
- Host `bazel test --build_tests_only //deployment/hpc/...` compiles no bench binaries | genrule `hpc_bundle` pulls cc_output_pub/cc_input_probe only | compile errors in bench/ show only in `harness.py qnx` | deployment/hpc/BUILD.bazel
- gtest file-content tests (cruise_control) | sources not in sandbox | read via runfiles `TEST_SRCDIR/TEST_WORKSPACE/score/cruise_control/`, `cc_test data = glob(["src/**"]) + ["BUILD"]` | sw-app-adas BUILD
- SOME/IP-SD parsing: entries start at offset 24 (flags @16, entries length @20) | header is 16 B + flags/reserved + length | use a golden OfferService byte string in tests | xverse-studio tests/contract/test_hpc_xv_studio.py
