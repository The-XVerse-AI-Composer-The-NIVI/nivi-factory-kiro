---
okf: '1.0'
id: xverse-catalog/signal-catalog-table
title: X-Verse signal catalog (table)
source: xverse-catalog
source_type: generated
url: cache/catalog/signal-catalog.json
path: cache/catalog/signal-catalog.json
retrieved: '2026-11-10'
tags: [signals, zenoh, someip, can, catalog]
sha256: f1a06e8fdafadce917806611896307f7c1fc01a4e6a7f37466d5b6c9be9f17eb
---
# X-Verse signal catalog

GENERATED from the baseline branch by `signal_catalog.py build`; full detail (bridge routes, types, byte order, sources) in `signal-catalog.json`.

| Signal | Provider | Consumers | Zenoh key | SOME/IP svc/inst/eg/ev | CAN | Type | Range | Unit |
|---|---|---|---|---|---|---|---|---|
| cancel_req |  |  | `adas/cruise_control/cancel_req` | 3000/1/eg1/ev30603 |  |  | .. |  |
| adas_cc_target_speed_sts | ADAS S-CORE | AAOS, Virtual Vehicle | `adas/cruise_control/target_speed` | 3000/1/eg1/ev30600 |  | float32 | 0..1000 | km/h |
| adas_throttle_req | ADAS S-CORE | VCU | `adas/cruise_control/throttle_req` | 3000/1/eg1/ev30601 | 0x1F1 | float32 | -3..2 | m/s2 |
| thruttle_req |  |  | `adas/cruise_control/thruttle_req` | 3000/1/eg1/ev30601 |  |  | .. |  |
| adas_near_obstacle_level | ADAS Radar Fusion | AAOS | `adas/radar_fusion/near_obstacle_level` | 3001/1/eg1/ev63370 |  | float32 | 0..3 | scalar |
| adas_near_obstacle_distance | Virtual Vehicle | ADAS Radar Fusion | `adas/radar_sensor/near_obstacle_distance` | 4660/1/eg30504/ev63272 |  | float32 | 0..50 | m |
| vcu_autopilot_engage_sts | VCU | ADAS S-CORE, AAOS, Virtual Vehicle, Vehicle Manual Control | `vcu/control/autopilot_engage_sts` | 4660/1/eg1/ev30505 | 0x1F1 | boolean | 0..1 | N/A |
| vcu_brake_cmd | VCU | AAOS, Virtual Vehicle | `vcu/control/brake_cmd` |  | 0x1F2 | float32 | 0..1 | scalar |
| vcu_brake_sts | VCU | BCM | `vcu/control/brake_sts` |  | 0x1F1 | boolean | 0..1 | N/A |
| vcu_cc_engage_sts | VCU | ADAS S-CORE, AAOS, Virtual Vehicle, Vehicle Manual Control | `vcu/control/cc_engage_sts` | 4660/1/eg30503/ev30503 | 0x1F1 | boolean | 0..1 | N/A |
| vcu_reverse_sts | VCU | BCM, AAOS, Virtual Vehicle, Vehicle Manual Control | `vcu/control/reverse_sts` |  | 0x1F1 | boolean | 0..1 | N/A |
| vcu_throttle_cmd | VCU | AAOS, Virtual Vehicle | `vcu/control/throttle_cmd` |  | 0x1F2 | float32 | 0..1 | scalar |
| ego_acc_pedal_sts | Vehicle Manual Control | VCU | `vehicle/command/acc_pedal_sts` |  | 0x1F3 | float32 | 0..1 | scalar |
| ego_brake_pedal_sts | Vehicle Manual Control | VCU | `vehicle/command/brake_pedal_sts` |  | 0x1F3 | float32 | 0..1 | scalar |
| ego_steer_sts | Vehicle Manual Control | Virtual Vehicle | `vehicle/command/steer_sts` |  |  | float32 | -1..1 | scalar |
| ego_autopilot_engage_req | Vehicle Manual Control | VCU | `vehicle/control/autopilot_engage_req` |  | 0x1F0 | boolean (string) | 0..1 | N/A |
| ego_cc_engage_req | Vehicle Manual Control | VCU | `vehicle/control/cc_engage_req` |  | 0x1F0 | boolean (string) | 0..1 | N/A |
| ego_delta_speed_sts | Vehicle Manual Control | ADAS S-CORE | `vehicle/control/delta_speed` | 4660/1/eg30502/ev30502 |  | float32 | 0..20 | km/h |
| ego_reverse_req | Vehicle Manual Control | VCU | `vehicle/control/reverse_req` |  | 0x1F0 | boolean (string) | 0..1 | N/A |
| fault_speed_publish_inhibit |  |  | `vehicle/control/speed_publish_inhibit` |  |  | boolean | 0..1 | N/A |
| bcm_brake_lights_cmd | BCM | Virtual Vehicle | `vehicle/lights/brake_lights_cmd` |  | 0x1F4 | boolean | 0..1 | N/A |
| bcm_reverse_lights_cmd | BCM | Virtual Vehicle | `vehicle/lights/reverse_lights_cmd` |  | 0x1F4 | boolean | 0..1 | N/A |
| sim_clock_sts | Virtual Vehicle | ADAS S-CORE | `vehicle/status/clock_status` | 4660/1/eg30500/ev30500 |  | float32 | 0..10000 | ms |
| ego_velocity_sts | Virtual Vehicle | ADAS S-CORE, VCU, AAOS | `vehicle/status/velocity_status` | 4660/1/eg30501/ev30501 | 0x1F3 | float32 | 0..260 | km/h |

## Used and next free IDs

- SOME/IP service 3000: events [30600, 30601, 30602, 30603], eventgroups [1]; next free event 30604
- SOME/IP service 3001: events [63370], eventgroups [1]; next free event 63371
- SOME/IP service 4660: events [30500, 30501, 30502, 30503, 30504, 30505, 63272], eventgroups [1, 30500, 30501, 30502, 30503, 30504]; next free event 63273
- CAN ids: 0x1f0, 0x1f1, 0x1f2, 0x1f3, 0x1f4; next free 0x1f5

## Issues (sources disagree)

- vehicle/status/clock_status: eventgroup 1 in message_map vs 30500 in mapping.json
- vehicle/status/velocity_status: eventgroup 1 in message_map vs 30501 in mapping.json
- vehicle/control/delta_speed: eventgroup 1 in message_map vs 30502 in mapping.json
- vcu/control/cc_engage_sts: eventgroup 1 in message_map vs 30503 in mapping.json
- adas/radar_sensor/near_obstacle_distance: message_map says service 4660 event 30504, the bridge routes service 4660 event 63272 (the bridge is what runs)
- adas/radar_sensor/near_obstacle_distance: eventgroup 1 in message_map vs 30504 in mapping.json
- adas/cruise_control/thruttle_req: routed by the SOME/IP bridge but not in message_map.xlsx
- adas/cruise_control/cancel_req: routed by the SOME/IP bridge but not in message_map.xlsx
- adas/radar_fusion/near_obstacle_level: message_map says service 3000 event 30602, the bridge routes service 3001 event 63370 (the bridge is what runs)
- fault_speed_publish_inhibit: in the CARLA bridge signals_config.json but not in message_map.xlsx
