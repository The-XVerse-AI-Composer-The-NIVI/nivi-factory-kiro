---
name: score-cpp
description: "Eclipse S-CORE C++17 / Bazel expert rules for NIVI Factory agents working on the S-CORE vECU (vecu/s-core, cc_s-core: score/<app>, mw::com, someipd gateway config, deployment/xverse). Loaded into the brief of every package whose repo has a MODULE.bazel and a score/ tree."
sources: "cc_s-core (score/cruise_control, score/aeb), ZENOH_SOMEIP_BRIDGE_FIX.md, ZENOH_SOMEIP_SCORE_MEMORY.md, REQ-001 team lessons; score-kb (eclipse-score repos, process). Checked 2026-11-09."
---

# S-CORE C++ / Bazel (NIVI Factory skill, v0.13)

Open references only when the task needs them: `references/someip-pitfalls.md` (silent SOME/IP drops, fingerprints),
under `~/xverse-factory/skills/score-cpp/`. For S-CORE APIs or process: `score-kb query "<q>" -k 3`.

## 1. Follow the app you are in
- **Mirror the existing app:** `score/cruise_control/` (BUILD, `src/cruise_control.h`, `tests/cruise_control_test.cpp`) is
  the reference, and `score/aeb/` is the factory-built example. Keep the same layout: `score/<app>/{BUILD,src/,config/,tests/}`.
- **Layering (keeps the logic testable offline):**
  - `<app>_core`: pure C++ logic, **no mw::com dependency**; the SWR logic lives here.
  - `<app>_app`: scheduling and port wiring over abstract ports.
  - `<app>_types`: the mw::com service interfaces (`@score_communication//score/mw/com`, `@score_someip_gateway//score/serializer:pre_serialized_data`).
  - `<app>_mw_ports`: the mw::com adapters.
  - `cc_binary` `<app>_main`.
  Unit tests depend only on `_core` / `_app`.
- C++17, Eclipse license header (copy the existing one), `namespace score::<app>`, no exceptions in the cyclic path, no
  heap allocation in the cyclic path, fixed-width types with units in names (`distance_m`, `ttc_s`).
- Calibration values are `constexpr` in `src/<app>_calibration.h`, each with its SWR ID in a comment.

## 2. Bazel
- Load rules explicitly: `load("@rules_cc//cc:cc_library.bzl", "cc_library")` (and cc_binary / cc_test). Bazel 8.x.
- Tests: `cc_test` with `deps = [":test_support"]`. `test_support` is a `cc_library` with `alwayslink = True` holding
  `verdict_main.cpp` (prints `<name>: PASS|FAIL`), the helpers and gtest. Long real-time tests: `size = "large"`,
  `timeout = "long"`, `tags = ["exclusive"]`.
- A test that needs files from another package uses a `filegroup` or `exports_files` there. Folders without `BUILD` are not
  packages (`deployment/xverse/docker_setup/` needed its own `BUILD.bazel`).
- `sh_test` is native in Bazel 8.7, but the sandbox denies `chmod`. Wrap the script in a `genrule` (`cp` + `chmod +x`,
  `executable = True`). Runfiles: `$TEST_SRCDIR/$TEST_WORKSPACE/<path>`. `py_test` works offline (rules_python is cached).
- The harness image is ~24 GB and the test run is **offline**: never add a new external dependency. It needs the
  pre-seeded repo cache.
- The harness runs `bazel test -- //score/... -//score/tests/...`. Warm `harness.py check` takes about 10 s to build and
  10–140 s to test.

## 3. Communication config (SCORE-COM files)
- **Four files must agree for a new service or event:**
  - `score/<app>/config/mw_com_config.json` (or `cruise_control/config/`);
  - `tests/integration/gateway_mw_someip_config.json`;
  - `deployment/xverse/docker_setup/vsomeip.json`;
  - the bridge's `mapping.json` (other repo: XV-XCOM).
  The service, instance, event and eventgroup IDs come from the **interface contract**; never invent one.
- `service_version_major` in the gateway json must equal the **peer's offer major**. A mismatch is dropped with no log.
- someipd subscribes with **eventgroup = event id**. The peer (bridge) must offer each event in an eventgroup equal to its id.
- vsomeip.json: numbers are read as **hex** unless they are strings with `0x`. `"unreliable": 30500` must be the plain
  form; the object form silently gives ILLEGAL_PORT.
- Zenoh payloads crossing to Python consumers (vcu_zenoh, CARLA) are **utf-8 strings** (`"64.8"`), not binary float32.

## 4. Lifecycle (SCORE-LCM files)
- New binaries start in `deployment/xverse/docker_setup/entrypoint.sh` and are built by `make.sh` (`source prepare.sh && ./make.sh`).
- Static tests grep `entrypoint.sh`: keep the provider start token (`"$SOVD_BIN"`) only on the line that really starts it.
- The runtime image COPYs `docker_setup/vsomeip.json` to `/etc`; its build context is `cc_s-core`.

## 5. Never
- Change `MODULE.bazel` / toolchains, the `score_*` dependency versions, or other apps' code outside your owned paths.
- Patch the someipd middleware to fix a mismatch: align the config (§3) instead.
