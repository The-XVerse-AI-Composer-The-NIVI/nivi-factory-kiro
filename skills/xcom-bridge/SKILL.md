---
name: xcom-bridge
description: X-COM Zenoh⇄SOME/IP bridge expert rules (bridges/someip, zenoh-someip-bridge, C++17 CMake + vsomeip 3.6 + zenoh-c) for NIVI Factory agents; mapping.json routes, payload typing, ctest unit tests, ITC bench scripts. Loaded into the brief of every package whose repo has config/mapping.json.
sources: zenoh-someip-bridge (README, config/mapping.json, docs/payload-typing-design.md, tests/), ZENOH_SOMEIP_SCORE_MEMORY.md, REQ-001 XV-XCOM lessons; xverse-kb guides 01, 02, 07. Checked 2026-11-09.
---

# X-COM Zenoh⇄SOME/IP bridge (NIVI Factory skill, v0.13)

The silent-drop table is in `~/xverse-factory/skills/score-cpp/references/someip-pitfalls.md`. Read it before you add a
route to or from S-CORE. Existing keys and IDs: `~/xverse-factory/scripts/signal_catalog.py show <key|id>`, and `~/xverse-factory/scripts/signal_catalog.py free` for unused IDs.

## 1. A new signal is a route in `config/mapping.json`, not code
- **`zenoh_to_someip`:** `{zenoh_key, service_id, instance_id, event_group, event_id, zenoh_type, someip_type, scale,
  byte_order, _note}`. Set **`event_group = event_id`** (S-CORE someipd subscribes per event id).
- **`someip_to_zenoh`:** `{service_id, instance_id, major, event_group, event_id, zenoh_key, someip_type, zenoh_type,
  byte_order, _note}`. Set **`major`** to the provider's offer major (S-CORE 0x0BB8 / 3000 and 0x0BBB / 3003 offer 1).
- **`zenoh_type: "string"`** whenever the consumer is Python (vcu_zenoh, CARLA, Android binder): they parse the payload
  as utf-8 text. `someip_type` follows the contract (`float32`, `uint8`, …); `scale` converts units (s→ms ×1000).
- `byte_order: "native"` matches the existing routes (x86_64 LE). Use `"big"` only if the contract says so.
- Every route gets a `_note` with the contract signal ID (`SIG-nn`) and the conversion. All values come from the
  **interface contract**; a key or ID that is not in it is an open point, not a guess.
- Zenoh keys: `<domain>/<component>/<signal>`, lowercase with underscores (e.g. `adas/radar_sensor/near_vehicle_distance`).
  Renaming a key means updating every consumer, the mapping digest test and the ITC scripts.

## 2. Code (only when the mapping cannot express it)
- C++17, sources in `src/`, headers in `include/`, built with CMake (`CMakeLists.txt`). Add sources there and register new
  tests with `add_test`.
- New conversion types go in the payload converter (see `docs/payload-typing-design.md`), never as one-off code per route.
- Rate limiting and digest behaviour have their own unit tests (ut214, ut215); keep their contracts.
- Static analysis (cppcheck + clang-tidy) runs on changed files: `strtol` over `atoi`, no unchecked `popen`/`getenv`
  without `NOLINT(cert-env33-c)` and a reason, `.hpp` for C++ headers.

## 3. Tests
- Unit tests run with **ctest** in the harness image (`--network none`): `payload_convert`, `mapping_flow` (reads
  `../config/mapping.json`), `ut214_rate_limit`, `ut215_mapping_digest`. A new test is a target plus `add_test` in
  `CMakeLists.txt`.
- Mapping tests must check routes **against the contract**, not today's mapping. Example: the allowed `major` per
  service comes from the contract (3000 and 3003 → 1, others 0).
- `tests/itc/ITC-*.sh` (with `lib.sh`) are bench scripts, run only on the B13 system bench and never by ctest. They stamp
  lines with `$EPOCHREALTIME` (bash ≥ 5) and need `tcpdump` in the bench image; emit uses a generated vsomeip config (app
  `svcemit`, port 30520).
- `tests/run_integration.sh` / `run_e2e_android.sh` are manual end-to-end runners: read them for wiring, don't call them.

## 4. Runtime facts
- The container is `bridge-e2e` (image `zenoh-someip-bridge`), on the docker bridge `xverse-someip` (172.31.42.0/24).
  The Zenoh router is `autoverse-zenoh-router`; the Cuttlefish guest reaches it at 192.168.97.1.
- Never rebuild or retag the deployed `zenoh-someip-bridge:latest` image. The factory builds only `xverse-tryout/…` tags.
