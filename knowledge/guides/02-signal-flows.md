# X-Verse end-to-end signal flows

> Agent guide (hand-written, 2026-10-28). Source: `ZENOH_SOMEIP_SCORE_MEMORY.md` §3, §7, §8; deck v7 slide 17;
> `external_hackathon_ecus/ThreadX/README.md`; `vecu/vcu_zenoh/README.md`.

## Cruise control loop (CARLA → VCU → S-CORE → VCU → CARLA)

```mermaid
sequenceDiagram
  autonumber
  participant C as CARLA
  participant VV as virtual vehicle
  participant V as VCU (vcu_zenoh)
  participant Z as Zenoh
  participant B as bridge-e2e
  participant S as S-CORE (someipd→gatewayd→LoLa→cruise_control)
  loop every sim tick
    C-->>VV: speed / controls
    VV->>Z: vehicle/status/clock_status, velocity_status ("55.0")
    V->>Z: vcu/control/cc_engage_sts ("true")
    Z->>B: samples
    B->>S: 0x1234 events 0x7724/0x7725/0x7727 (float32/bool)
  end
  S->>B: 0x0BB8 (major 1) events 0x7788 target_speed, 0x7789 throttle_req
  B->>Z: adas/cruise_control/target_speed, adas/cruise_control/thruttle_req (ASCII)
  Z->>V: VCU: throttle_cmd = clamp(adas_throttle, MIN, MAX) while engaged
  V->>Z: vcu/control/throttle_cmd
  Z->>VV: apply throttle to CARLA
```

VCU rules: engage only above `MIN_CC_SPEED` (10 km/h); brake above `BRAKE_THRESHOLD` disengages; reverse only below
`MAX_REVERSE_SPEED` (5 km/h); idle/manual → `throttle_cmd = acc pedal`.

## Radar fusion loop (CARLA radar → Adaptive AUTOSAR → cluster)

```
virtual vehicle --adas/radar_sensor/near_obstacle_distance "12.5" (20 Hz, -1.0 = none)--> Zenoh
  --> bridge-e2e --0x1234 event 0xF728 float32 BE--> fusiond (172.31.42.10 Linux | .11 QNX | .22 RPi4)
      level = 3 if d<5, 2 if d<10, 1 if d<15, else 0
  <-- 0x0BB9 event 0xF78A uint8 -- bridge-e2e --> adas/radar_fusion/near_obstacle_level "2"
  --> virtual vehicle HUD + Android cluster ADAS warning
```

Only **one** radar ECU may offer WarningService 0x0BB9 at a time (the launcher stops the others).

## Lighting loop (VCU → CAN → ThreadX → CARLA)

```
vcu/control/brake_sts, vcu/control/reverse_sts --Zenoh2CAN--> CAN 0x1F1 (bit1 reverse, bit2 brake)
  --> ThreadX zonal lights (AZ3166 via Serial2CAN/SLCAN, or AutoSD twin on its own vcan0)
  <-- CAN 0x1F4 (bit0 reverse lamp, bit1 brake lamp)
  --Zenoh2CAN--> vehicle/lights/reverse_lights_cmd, vehicle/lights/brake_lights_cmd ("true"/"false") --> CARLA lights
```

Direct check: `cansend vcan0 1F1#0600000000000000` → expect `1F4#0300000000000000`.

## Diagnostics and OTA

- OpenSOVD gateway `:7690` (component `cruise`), SOVD Adapter Console `:8080` shows Zenoh vehicle speed next to the gateway;
  fault-sim key `vehicle/control/speed_publish_inhibit` demonstrates a DTC.
- OTA: EOL backend (`https://localhost:9444`) + RTCU deliver the X-Verse APK to the Cuttlefish cluster over adb (mTLS).
