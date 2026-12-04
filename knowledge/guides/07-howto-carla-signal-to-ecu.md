# How to take a signal from CARLA, give it to an ECU and forward the result to the network

> Agent playbook (hand-written, 2026-10-28). Built from `bridges/carla/examples/virtual_vehicle.py`,
> `signals_config.json`, `bridges/someip/zenoh-someip-bridge/config/mapping.json`, guide 03/04 and the CARLA docs in
> this KB (`--source carla-docs|carla-repo`). The **radar → Adaptive AUTOSAR fusion → cluster** chain is the working
> reference: copy it.

**Versions:** X-Verse runs **CARLA 0.9.15** (server `CARLA_0.9.15.tar.gz`, client `pip install carla==0.9.15`, pinned by
`carla_release` in `bridges/carla/just/carla-common.just`; RPC port 2000, 2100 for the physical campaign). The docs
"latest" are 0.9.16; carla.org also announces 0.10.x (UE5) — neither is what X-Verse runs.

## 1. The chain you are building

```
CARLA server (UE4, RPC :2000)
  └─ CARLA client = virtual vehicle  bridges/carla/examples/virtual_vehicle.py  (python carla==0.9.15)
       sensor.listen() / actor.get_*()  ──►  Zenoh put(str(value))  on key from signals_config.json
            └─ X-COM bridge  (bridge-e2e: mapping.json zenoh_to_someip  |  CAN profile  |  serial2can)
                 └─ ECU with its stack  (S-CORE vECU · CAPI/Adaptive AUTOSAR · CAN/serial board)
                      computes, then OFFERS/sends its output
                 ┌─ X-COM bridge  (mapping.json someip_to_zenoh  |  CAN→Zenoh)
            Zenoh key  ──►  any consumer: other ECU (via its bridge), AAOS cluster, CARLA itself (subscriber)
```

Reference instance:

| Step | Radar example |
|---|---|
| CARLA data | `sensor.other.radar` attached at `x=2.2, z=1.0`; `RadarDetection.depth/azimuth/altitude` filtered to ±6°/±4° → nearest depth |
| Producer | `RadarSensor` + `StatusPublisher.update()` in `virtual_vehicle.py` |
| Contract | `adas_near_obstacle_distance` → `adas/radar_sensor/near_obstacle_distance`, float32 m, `-1.0` = no detection |
| Bridge in | Z2S service `0x1234`/1, eventgroup 30504, event `0xF728` (63272), `string→float32`, `byte_order: big` |
| ECU | Adaptive AUTOSAR radar fusion (CAPI) RadarService; computes level 0..3 |
| Bridge out | S2Z WarningService `0x0BB9` (3001)/1, eventgroup 1, event `0xF78A`, `uint8→string` |
| Consumers | `adas/radar_fusion/near_obstacle_level`: AAOS cluster, CARLA HUD (`adas_near_obstacle_level_callback`) |

## 2. Choose the CARLA data source

Query the API for the version X-Verse runs: `xverse-kb q "<thing> attributes" --source carla-docs` and prefer hits whose
title starts `CARLA 0.9.15:` (latest docs are 0.9.16; mostly identical, but check before using a new attribute).

| Signal kind | CARLA API (0.9.15) | Output data |
|---|---|---|
| Ego speed, acceleration, yaw rate | `vehicle.get_velocity()`, `get_acceleration()`, `get_angular_velocity()` (carla.Actor) | `carla.Vector3D` m/s, m/s², deg/s |
| Pose / heading | `get_transform()` → `location`, `rotation.yaw` | m, deg |
| Driver/actuator state | `get_control()` → throttle, steer, brake, hand_brake, reverse, gear | 0..1 / -1..1 |
| Lights | `get_light_state()` / `set_light_state(carla.VehicleLightState)` | bit flags |
| Traffic context | `get_speed_limit()`, `get_traffic_light_state()`, `is_at_traffic_light()` | km/h, enum |
| Range to obstacle | `sensor.other.radar` → `carla.RadarMeasurement` of `RadarDetection` (depth, azimuth, altitude, velocity); or `sensor.other.obstacle` → `ObstacleDetectionEvent.distance` | m, rad, m/s |
| Position | `sensor.other.gnss` → `GnssMeasurement.latitude/longitude/altitude` | deg, m |
| Inertial | `sensor.other.imu` → `IMUMeasurement.accelerometer`, `gyroscope`, `compass` | m/s², rad/s, rad |
| Events | `sensor.other.collision` (`CollisionEvent`), `sensor.other.lane_invasion` (`LaneInvasionEvent`) | per event |
| Images / point clouds | `sensor.camera.*`, `sensor.lidar.ray_cast` | raw buffers — **do not** push raw frames through SOME/IP events; see §6 |
| Sim time | `world.on_tick` / `WorldSnapshot.timestamp.elapsed_seconds` (already `vehicle/status/clock_status`) | s |

Sensor attributes (range, fov, `sensor_tick`, noise) are in `ref_sensors`; the `PythonAPI/examples` files
(`--source carla-repo`, e.g. `manual_control.py`, `sensor_synchronization.py`) show working spawn/listen code.

## 3. Producer: add the signal to the virtual vehicle

1. **Contract first** in `bridges/carla/examples/signals_config.json`: add the name to `provided_signals` and an entry
   under `signals` (`topic`, `description`, `data_type`, `min`, `max`, `unit`). Key naming: `<domain>/<function>/<signal>`
   (e.g. `adas/imu_sensor/long_accel`). Also update `signals_config_manual_control.json` if manual mode should send it.
   Publishers are created automatically for every `provided_signals` entry (`ZenohCommunicator._setup_publishers`).
2. **Get the value:**
   - actor getter → compute it inside `StatusPublisher.update(timestamp)` (runs every world tick);
   - sensor → add a class like `RadarSensor`/`GnssSensor`: `bp = world.get_blueprint_library().find('sensor.other.imu')`,
     `bp.set_attribute(...)`, `world.spawn_actor(bp, transform, attach_to=self._parent)`,
     `sensor.listen(lambda d: Cls._on_event(weakref.ref(self), d))`. Keep the callback tiny (store `last_value`):
     it runs on the CARLA client thread. Create it in `World.restart()` and stop/destroy it in `World.destroy()`.
3. **Publish** in `StatusPublisher.update()`: `self._zenoh.publish('<signal>', value)` → payload is `str(value)`
   (X-COM convention: UTF-8 text, the bridge converts types). Define the invalid value (`-1.0` style) explicitly.
4. **Mock mode** (`--carla-mock`): if you added a sensor/getter, make the `Mock*` classes return a sane value so
   `python3 run_autoverse.py --carla-mock` and the tests still run without a GPU.
5. Rate: the radar uses `sensor_tick 0.05` (20 Hz); publishing happens per world tick. As launched by `automate.py` the
   client runs **asynchronous** (`wait_for_tick()`); `virtual_vehicle.py --sync` switches world + Traffic Manager to
   synchronous mode with `FIXED_DELTA_SECONDS = 0.05`. Read `adv_synchrony_timestep` before relying on either — the
   choice affects every module that uses the sim clock.
6. Alternative producer: `core/zenoh/vehicle` (Rust, carla-rust crate) publishes clock/velocity only; extend it only
   if the launcher step you use runs that binary.

## 4. Into the ECU: pick the bridge by the ECU's stack

| ECU stack | Bridge route | Must match |
|---|---|---|
| **S-CORE vECU** (`vecu/s-core`, mw::com over SOME/IP gateway) | `mapping.json` `zenoh_to_someip` on service `0x1234`/1, new event ID next to 30500–30503 | event ID **and** eventgroup as the score-gateway config's `eventgroup_ids` (see `cc_s-core/SCORE_EVENTGROUP_PATCH_PROPOSAL.md`); variant used today: `event_group == event_id`; major 0 |
| **Adaptive AUTOSAR / CAPI** (`vecu/adaptive_autosar_ecus`, QNX, RPi) | `zenoh_to_someip`, service from the ARXML | wire event = ARXML EVENT-ID + `0x8000`; `byte_order: "big"` for floats; eventgroup from ARXML; major from ARXML |
| **Plain vsomeip / Linux app** | `zenoh_to_someip` | service/instance/major/eventgroup of its `vsomeip.json` |
| **CAN ECU / board** (FreeRTOS, Zephyr, ThreadX) | `bridges/can/can-zenoh-bridge-python` profile, or `serial2can-bridge` for UART/SLCAN boards | CAN ID, DLC, signal scaling/endianness in the profile |
| **Zenoh-native** (Python/Rust vECU) | none: subscribe the key directly | text payload parsing |

Entry template (copy the radar one; keep a `_note` with producer, consumer and units):

```json
{ "zenoh_key": "adas/imu_sensor/long_accel", "service_id": 4660, "instance_id": 1,
  "event_group": 30505, "event_id": 30505, "zenoh_type": "string", "someip_type": "float32",
  "byte_order": "native", "_note": "CARLA IMU accelerometer.x m/s². Consumer: <ECU>." }
```

In the ECU: declare the event in its service model (S-CORE: mw::com config / FlatBuffer config with the eventgroup;
CAPI: ARXML + generated proxy), subscribe, implement the logic. Thresholds and decisions belong in the ECU, never in
the bridge (the bridge only converts types).

## 5. Forward the ECU's output to the network

1. ECU **offers** an output service/event (S-CORE: `0x0BB8`/major 1, events 30600+; CAPI: own service like `0x0BB9`).
2. Add a `someip_to_zenoh` entry (service, instance, eventgroup, event, `someip_type → string`, key). For a new
   offered service the bridge may need it in `vsomeip.gateway.json` (guide 01 §SOME/IP).
3. Consumers subscribe the Zenoh key: other Zenoh ECUs directly; SOME/IP/CAN ECUs via their own Z2S/CAN route (the
   bridge is symmetric: any ECU's output is any other ECU's input); CARLA itself via a new entry in `consumed_signals`
   and a subscriber callback in `ZenohCommunicator._setup_subscribers` (see `adas_near_obstacle_level_callback`).
4. Cluster display: AAOS app parses the text payload (`toIntOrNull()` etc.).

## 6. Rules and gotchas specific to CARLA

- **Client/server versions must match** (0.9.15 ↔ 0.9.15; `bridges/carla/just/carla-common.just` `carla_release`).
  The latest docs describe 0.9.16 / UE4 and also mention 0.10.x (UE5) features that do not exist in X-Verse.
- CARLA units: velocities in m/s (virtual vehicle converts to km/h ×3.6), angles in degrees for `Rotation` but
  **radians** for radar azimuth/altitude and IMU gyroscope; left-handed coordinate system (x forward, y right, z up).
- Sensors are actors: spawn them attached to the ego vehicle and destroy them on restart, or they leak on the server.
- Big data (camera/lidar) does not go on SOME/IP events: X-Verse streams video separately (`carla_webstream.py`,
  `livekit-stack/publisher/carla_camera.py`). Send derived values (distance, class, flag) to ECUs.
- Level thresholds differ between sources: `virtual_vehicle._distance_to_level` uses 15/10/5 m, the `mapping.json` note
  says 30/15/5 m. The ECU is the source of truth: read its code before relying on either.
- SOME/IP mistakes are silent (guide 05): check OFFER/SUBSCRIBE ACK in the bridge log before debugging the ECU.

## 7. Verify, bottom up

1. CARLA → Zenoh: run the vehicle (`--carla-mock` first, then real), `just run-subscriber <key>` (bridges/carla) or
   `z_sub -k <key>`: text values at the expected rate.
2. Zenoh → ECU: bridge log shows the subscription ACK; ECU log prints the received value (`tcpdump -i <bridge if> udp`
   on the `xverse-someip` network if not).
3. ECU → Zenoh: subscriber on the output key shows the ECU's values.
4. Full loop: `python3 run_autoverse.py <your flags>`; add the signal to `aspice/tools/e2e_check.py`.
5. Done = contract in `signals_config.json` + `mapping.json`/CAN profile with `_note` + ECU code + READMEs updated +
   `xverse-kb refresh`.

## 8. KB queries that help

- `xverse-kb q "IMU sensor attributes noise" --source carla-docs` · `xverse-kb q "carla.Vehicle get_control" --source carla-docs`
- `xverse-kb q "spawn sensor attach listen example" --source carla-repo`
- `xverse-kb grep 'adas/radar_sensor'` · `xverse-kb q "radar fusion SOME/IP event" --source autoverse-doc`
