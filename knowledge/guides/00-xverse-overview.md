# X-Verse overview — what it is and how the pieces fit

> Agent guide (hand-written, 2026-10-28). Sources: SDx Hub kickoff deck v7 (slides 15–21),
> `autoverse/README.md`, `autoverse/ZENOH_SOMEIP_SCORE_MEMORY.md`, `autoverse/run_autoverse.py`.
> When a detail here and the code disagree, the code wins; query the KB (`xverse-kb q …`) for the source file.

## Names

| Name | Meaning |
|---|---|
| **X-Verse** | The project: a cyber-physical simulation environment where **any ECU or vECU** (real board or virtual) joins one virtual vehicle network, closed-loop with CARLA. |
| **Autoverse** | The workspace/repo (`~/autoverse`, GitHub `The-Xverse/autoverse`, branch `dev/sdv-hackathon-2026`) that runs X-Verse: launcher `run_autoverse.py`, `justfile`, component manifest `autoverse.repos`. |
| **X-COM** | The communication/bridge layer: Zenoh is the backbone; bridges translate Zenoh ⇄ SOME/IP, CAN, Serial (SLCAN), ROS 2. "Plug the right channel and any ECU talks to the vehicle." |
| **bridge-e2e** | The Docker **container name** of the Zenoh⇄SOME/IP bridge (`bridges/someip/zenoh-someip-bridge`, image `zenoh-someip-bridge`, IP `172.31.42.2`). Often used as shorthand for the X-COM bridge. |
| `Thinking_CAPs/demo/X-Verse` | A synced *copy* of autoverse inside the hackathon repo (refreshed by `scripts/sync-xverse.sh`); change autoverse, never the copy. |

## Layers

```mermaid
flowchart TB
  subgraph SIM["Simulation"]
    CARLA["CARLA 0.9.15 server"] <--> VV["virtual vehicle / automate.py\n(bridges/carla/examples)"]
    VMC["Vehicle Manual Control\n(keyboard / G920 wheel)"]
  end
  subgraph XCOM["X-COM backbone"]
    Z(("Zenoh router\ntcp/127.0.0.1:7447\n(eclipse/zenoh:1.3.4)"))
    SB["Zenoh⇄SOME/IP bridge\nbridge-e2e 172.31.42.2"]
    CB["Zenoh⇄CAN bridge\n(python-can, vcan0/can0/udp_multicast)"]
    S2C["Serial2CAN bridge\n(SLCAN over USB UART)"]
    RB["Zenoh⇄ROS 2 bridge"]
  end
  subgraph ECUS["ECUs / vECUs"]
    VCU["VCU (Python, Zenoh-native)\nvecu/vcu_zenoh"]
    SC["S-CORE ADAS cruise control\nSOME/IP 172.31.42.3"]
    AA["Adaptive AUTOSAR radar fusion\nfusiond: Linux .10 / QNX .11 / RPi4 .22"]
    TX["ThreadX zonal lights\nAZ3166 board or AutoSD twin (CAN)"]
    AAOS["Android Automotive cluster\nCuttlefish"]
    OTA["OTA: EOL backend + RTCU"]
    SOVD["OpenSOVD gateway + consoles"]
  end
  VV <--> Z
  VMC --> Z
  VCU <--> Z
  AAOS <--> Z
  SOVD <--> Z
  Z <--> SB <-->|"SOME/IP-SD on docker net xverse-someip 172.31.42.0/24"| SC
  SB <--> AA
  Z <--> CB <-->|"CAN 0x1F1 / 0x1F4"| TX
  CB <--> S2C <-->|"SLCAN serial"| TX
  Z <--> RB
  OTA -->|"adb install APK"| AAOS
```

## The ECUs running today (deck slide 16 + launcher)

| ECU / function | Implementation | Transport into X-COM | Location |
|---|---|---|---|
| CARLA vehicle | CARLA client, sensors, applies throttle/brake/lights | Zenoh (native) | `bridges/carla` (CARLA **0.9.15** server + `carla==0.9.15` client; guide 07) |
| VCU | Python; cruise engagement rules, throttle arbitration | Zenoh (native) | `vecu/vcu_zenoh` |
| Cruise control (ADAS) | Eclipse S-CORE app (someipd → gatewayd → LoLa → cruise_control) | SOME/IP via bridge-e2e | `vecu/s-core` |
| Radar fusion | Adaptive AUTOSAR CAPI `fusiond` (Linux Docker, QNX in QEMU, QNX hypervisor, Raspberry Pi 4, Qualcomm SA8755P next) | SOME/IP via bridge-e2e | `vecu/adaptive_autosar_ecus` |
| Zonal lights | ThreadX on MXChip AZ3166 or AutoSD twin container | CAN via Zenoh2CAN (+ Serial2CAN for the board) | `external_hackathon_ecus/ThreadX*` |
| Digital cluster | Android Automotive in Cuttlefish | Zenoh (app) + adb | `vecu/aaos_cuttlefish` |
| OTA | EOL backend (Java 21/Spring Boot) + RTCU, mTLS | HTTPS/adb | `vecu/ota` |
| Diagnostics | OpenSOVD gateway (:7690), SOVD Adapter Console (:8080), CDA + ECU sim | HTTP SOVD, reads Zenoh | `external_hackathon_ecus/OpenSOVD`, `SOVD_Adapter_Console` |
| Alternatives (manifest, not started by default) | FreeRTOS VCU over CAN, Zephyr BCM over CAN, Simulink/Python PID | CAN / Zenoh | `vecu/vcu_can`, `vecu/bcm_can`, `vecu/simulink` |

## Run it

```bash
cd ~/autoverse
python3 run_autoverse.py --enable-camera-display --vcu-zenoh            # full stack
python3 run_autoverse.py --enable-camera-display --vcu-zenoh --threadx true   # + lighting ECU
AUTOVERSE_RADAR_ECU=qnx python3 run_autoverse.py ...                     # radar ECU on QNX (or --radar-ecu)
```

Ctrl+C stops everything the supervisor started. Step-by-step bring-up, reboot recovery and Pi
handling: `SIMULATION_PLAYBOOK.md`; end-to-end checks: `HOW_TO_RUN_E2E.md`; the full SOME/IP story:
`ZENOH_SOMEIP_SCORE_MEMORY.md`. The generated catalog `OKF-xverse-catalog--launcher-steps.md` lists every
launcher step, flag and environment variable.

## Networks and addresses

| Network | Use |
|---|---|
| host `tcp/127.0.0.1:7447` | Zenoh router (all Zenoh-native components connect here) |
| Docker `xverse-someip` 172.31.42.0/24, host end `.1` | SOME/IP ECUs: `.2` bridge, `.3` S-CORE, `.10` Adaptive AUTOSAR Linux, `.11` QNX QEMU, `.22` board slot (RPi4 / Qualcomm). SD multicast `224.0.0.1:30490`. The bridge reaches Zenoh at `tcp/172.31.42.1:7447`. |
| `vcan0` / `can0` / `udp_multicast 239.74.163.2` | CAN buses for Zenoh2CAN and Serial2CAN |
| 172.30.77.0/24 + 192.168.123.0/24 | openDuT campaign profile (management / DUT), hackathon integration only |
