---
name: python-zenoh
description: Python + Zenoh (+ CARLA 0.9.15) expert rules for NIVI Factory agents working on X-Verse Python components (vecu/vcu_zenoh, bridges/carla, autoverse-root tools); fake Zenoh/clock tests, payload wire format, CARLA synchronous mode. Loaded into the brief of every package whose repo is Python with zenoh or carla imports.
sources: vcu_zenoh (src/controller.py, tests/conftest.py), bridges/carla (examples/vehicle_manual_control.py, virtual_vehicle.py, tests/fakes.py), REQ-001 team lessons; xverse-kb guides 02, 07, carla-docs 0.9.15. Checked 2026-11-09.
---

# Python + Zenoh / CARLA (NIVI Factory skill, v0.13)

## 1. Follow the component you are in
- **vcu_zenoh:** `src/controller.py` `VCUController(clock=...)` with a `tick()` cycle, `src/config.py` for keys and
  limits, `src/main.py` for startup only. New logic goes in a method of the controller that `tick()` calls. Keep the
  constructor and `tick()` API (the tests drive them).
- **bridges/carla:**
  - `examples/vehicle_manual_control.py`: keyboard and scripted input. Scripted input comes on key `test/manual_control/input`
    (env `MANUAL_CONTROL_TEST_INPUT_KEY`): "tap k" for c q z x i, "down/up k" for w s a d, auto-release after 1.5 s.
  - `examples/virtual_vehicle.py`: owns the CARLA world. Keep the fault-sim copy
    `examples/fault-sim-carla-api-files/virtual_vehicle.py` in sync when the TRS says so.
  - Signal configs: `signals_config*.json`.
- Keys and limits live in config, not as literals in logic. Zenoh keys come from the interface contract (`~/xverse-factory/scripts/signal_catalog.py show`).

## 2. Zenoh wire format
- **Payloads are utf-8 text:** publish `str(value).encode()` (e.g. `"64.8"`, `"True"`/`"False"`), and parse with
  `float(sample.payload.to_bytes().decode())` inside try/except. An invalid value is logged and ignored, never raised in the
  callback. The SOME/IP bridge sends strings to Python consumers.
- Callbacks only store the latest value (with a timestamp from the injected clock). The logic runs in `tick()`.
- Staleness and timeouts use the injected clock, never `time.time()` directly in logic.

## 3. CARLA 0.9.15
- `virtual_vehicle.py` owns **synchronous mode** (`FIXED_DELTA_SECONDS = 0.05`). Any other client only calls
  `world.wait_for_tick()`: never `world.tick()` or settings changes.
- The ego actor's `role_name` is `ego_vehicle`. The fault-sim `RadarSensor` is radar-only (FOV 10°, 1500 pts/s, no obstacle
  filter). The order of `on_tick` and sensor callbacks within one frame is not specified (OP-27): don't rely on it.
- `run_autoverse.py` flags: `--carla-mock`, `--vcu-zenoh`, `--only-zenoh-modules`, `--external-carla-server`. There is no map flag.

## 4. Tests (pytest, run only through the harness, `--network none`)
- `tests/conftest.py` provides a **fake Zenoh session** (put/declare_subscriber, `emit()` to inject a sample) and a
  **FakeClock** (`advance(ms)`). It prints `<name>: PASS|FAIL` per test. Reuse it; don't import the real `zenoh` in unit tests.
- CARLA: `tests/fakes.py` (`fakes.module('manual'|'main'|'fault')`, `fakes.Scene`, `FAKE_CARLA`). Modules are loaded
  from file with fake `carla`, `zenoh` and pygame. The examples raise on import without pygame, so the image includes pygame.
- A repo with no tests yet: the harness creates `tests/` and maps pytest exit 5 (nothing collected) to pass.
- Name tests `test_UT_<n>_SWR_<m>_<behaviour>`, with no `parametrize` for SWR tests: junit names must match `tests.yaml`.
- `summary.json` may show `tests=null` for pytest; the junit `<testsuite tests=N>` is the truth.

## 5. Never
- Add a dependency that is not already in `requirements.txt` or the harness image (offline run).
- Sleep in tests, or open real sockets or CARLA connections in unit tests.
