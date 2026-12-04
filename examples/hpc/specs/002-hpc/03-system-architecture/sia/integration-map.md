# Integration map REQ-002 (hpc) — generated 2026-11-15T03:25:35+00:00 by sia.py (no LLM)

## ECUs

| ECU | UC status | stack | adapter | bench copy | transports | live now |
|---|---|---|---|---|---|---|
| aaos-cluster | existing | Android AAOS | android | stand-in | zenoh | error: device 'localhost:6520' |
| carla-sim | existing | CARLA 0.9.15 | host-process | stand-in | zenoh | not running |
| hpc | new | S-CORE (someipd, gatewayd, cruise_contro | qnx-runner | yes | someip | not running |
| vcu | existing | Zenoh-native Python (host) | host-process | stand-in | zenoh | not running |
| xcom-gateway | existing | X-COM | container | yes | someip, zenoh | not running |
| xverse-studio | modified | X-Verse vNext | studio | stand-in | zenoh | API up |

## Hops (what the SIA proves)

| Hop | Signal | transport | from → to | fields |
|---|---|---|---|---|
| H-SIG-01-hpc-1 | SIG-01 sim_clock_sts | zenoh | carla-sim → xcom-gateway | key=vehicle/status/clock_status, type=float32, cycle=every simulation tick, 50 ms (SYS-16) |
| H-SIG-01-hpc-2 | SIG-01 sim_clock_sts | someip | xcom-gateway → hpc | service=0x1234, instance=1, major=0, eventgroup=30500, event=30500, type=float32, offerer=xcom-gateway, subscr |
| H-SIG-02-hpc-1 | SIG-02 ego_velocity_sts | zenoh | carla-sim → xcom-gateway | key=vehicle/status/velocity_status, type=float32, range=[0.0, 260.0], cycle=every simulation tick, 50 ms |
| H-SIG-02-hpc-2 | SIG-02 ego_velocity_sts | someip | xcom-gateway → hpc | service=0x1234, instance=1, major=0, eventgroup=30501, event=30501, type=float32, offerer=xcom-gateway, subscr |
| H-SIG-02-vcu-1 | SIG-02 ego_velocity_sts | zenoh | carla-sim → vcu | key=vehicle/status/velocity_status, type=float32, range=[0.0, 260.0], cycle=every simulation tick, 50 ms |
| H-SIG-02-aaos-cluster-1 | SIG-02 ego_velocity_sts | zenoh | carla-sim → aaos-cluster | key=vehicle/status/velocity_status, type=float32, range=[0.0, 260.0], cycle=every simulation tick, 50 ms |
| H-SIG-03-hpc-1 | SIG-03 ego_delta_speed_sts | zenoh | carla-sim → xcom-gateway | key=vehicle/control/delta_speed, type=float32, range=[-20.0, 20.0], cycle=event per Z/X press (never 0); bridg |
| H-SIG-03-hpc-2 | SIG-03 ego_delta_speed_sts | someip | xcom-gateway → hpc | service=0x1234, instance=1, major=0, eventgroup=30502, event=30502, type=float32, offerer=xcom-gateway, subscr |
| H-SIG-04-hpc-1 | SIG-04 vcu_cc_engage_sts | zenoh | vcu → xcom-gateway | key=vcu/control/cc_engage_sts, type=bool, range=[0.0, 1.0], cycle=on change and cyclic as today |
| H-SIG-04-hpc-2 | SIG-04 vcu_cc_engage_sts | someip | xcom-gateway → hpc | service=0x1234, instance=1, major=0, eventgroup=30503, event=30503, type=bool, offerer=xcom-gateway, subscribe |
| H-SIG-04-aaos-cluster-1 | SIG-04 vcu_cc_engage_sts | zenoh | vcu → aaos-cluster | key=vcu/control/cc_engage_sts, type=bool, range=[0.0, 1.0], cycle=on change and cyclic as today |
| H-SIG-04-carla-sim-1 | SIG-04 vcu_cc_engage_sts | zenoh | vcu → carla-sim | key=vcu/control/cc_engage_sts, type=bool, range=[0.0, 1.0], cycle=on change and cyclic as today |
| H-SIG-05-hpc-1 | SIG-05 adas_near_obstacle_distance | zenoh | carla-sim → xcom-gateway | key=adas/radar_sensor/near_obstacle_distance, type=float32, range=[0.0, 50.0], cycle=every simulation tick, 50 |
| H-SIG-05-hpc-2 | SIG-05 adas_near_obstacle_distance | someip | xcom-gateway → hpc | service=0x1234, instance=1, major=0, eventgroup=30504, event=30504, type=float32, offerer=xcom-gateway, subscr |
| H-SIG-06-vcu-1 | SIG-06 thruttle_req | someip | hpc → xcom-gateway | service=0x0BB8, instance=1, major=0, eventgroup=1, event=30601, type=float32, offerer=hpc, subscriber=xcom-gat |
| H-SIG-06-vcu-2 | SIG-06 thruttle_req | zenoh | xcom-gateway → vcu | key=adas/cruise_control/thruttle_req, type=float32, range=[-3.0, 2.0], cycle=every 50 ms CC cycle while engage |
| H-SIG-07-aaos-cluster-1 | SIG-07 adas_cc_target_speed_sts | someip | hpc → xcom-gateway | service=0x0BB8, instance=1, major=0, eventgroup=1, event=30600, type=float32, offerer=hpc, subscriber=xcom-gat |
| H-SIG-07-aaos-cluster-2 | SIG-07 adas_cc_target_speed_sts | zenoh | xcom-gateway → aaos-cluster | key=adas/cruise_control/target_speed, type=float32, range=[0.0, 1000.0], cycle=every 50 ms CC cycle while enga |
| H-SIG-07-carla-sim-1 | SIG-07 adas_cc_target_speed_sts | someip | hpc → xcom-gateway | service=0x0BB8, instance=1, major=0, eventgroup=1, event=30600, type=float32, offerer=hpc, subscriber=xcom-gat |
| H-SIG-07-carla-sim-2 | SIG-07 adas_cc_target_speed_sts | zenoh | xcom-gateway → carla-sim | key=adas/cruise_control/target_speed, type=float32, range=[0.0, 1000.0], cycle=every 50 ms CC cycle while enga |
| H-SIG-08-aaos-cluster-1 | SIG-08 adas_near_obstacle_level | zenoh | carla-sim → aaos-cluster | key=adas/radar_fusion/near_obstacle_level, type=uint8, range=[0.0, 3.0], cycle=every simulation tick by carla- |
| H-SIG-09-carla-sim-1 | SIG-09 vcu_throttle_cmd | zenoh | vcu → carla-sim | key=vcu/control/throttle_cmd, type=float32, range=[0.0, 1.0], cycle=cyclic with the VCU loop (>= 5 Hz, SYS-19) |
