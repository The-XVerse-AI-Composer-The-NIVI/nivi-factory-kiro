# How to add a new ECU (virtual or real) to X-Verse

> Agent playbook (hand-written, 2026-10-28). Derived from how the existing ECUs were integrated
> (S-CORE, Adaptive AUTOSAR radar fusion, ThreadX lights, OpenSOVD, OTA). Before acting, query the KB for the
> sibling ECU closest to yours and copy its pattern: `xverse-kb q "<transport> ECU ctl.sh"`.

## 0. Decide the interface first (write it down)

1. **What does the ECU consume and produce?** List signals with unit, type, rate.
2. **Map each signal to a Zenoh key.** Reuse an existing key when the meaning is the same
   (see `OKF-xverse-catalog--zenoh-topics.md`); otherwise create one following the prefixes
   (`adas/<feature>/…`, `vehicle/status/…`, `vcu/control/…`). Payload on Zenoh is UTF-8 text.
3. **Pick the transport the ECU speaks natively** → this decides the bridge:

| ECU speaks | Bridge to configure | Example to copy |
|---|---|---|
| Zenoh (Python/C/Rust app, Docker) | none — connect to `tcp/127.0.0.1:7447` (or `tcp/172.31.42.1:7447` from a Docker network) | `vecu/vcu_zenoh` |
| SOME/IP (vsomeip, S-CORE, Adaptive AUTOSAR CAPI, QNX) | `bridges/someip/zenoh-someip-bridge/config/mapping.json` (+ `vsomeip.gateway.json` if the bridge offers a new service) | `vecu/adaptive_autosar_ecus/linux`, `vecu/s-core` |
| CAN (SocketCAN, PCAN, virtual) | a Zenoh2CAN profile (`bridges/can/can-zenoh-bridge-python/src/config/*.json`) | `external_hackathon_ecus/ThreadX/scripts/configure_bridge.py` |
| UART / USB serial (SLCAN) | Serial2CAN `serial_ports[]` entry + a Zenoh2CAN profile | `bridges/can/serial2can-bridge/config/multi-ecu-example.json` |
| ROS 2 | `bridges/ros2/ros2-zenoh-bridge-python` | — |
| HTTP/other (diagnostics, OTA) | none; talk to the service directly, read Zenoh if needed | `external_hackathon_ecus/OpenSOVD`, `vecu/ota` |

## 1a. SOME/IP ECU checklist

- **Address:** pick a free IP on `xverse-someip` 172.31.42.0/24 (used: .1 host, .2 bridge, .3 S-CORE, .10 AA Linux,
  .11 QNX, .22 board slot). The ECU's control script must create the network if missing (copy from the bridge's `ctl.sh`).
- **Service IDs:** ECU-offered (S2Z) services must not collide (0x0BB8 = S-CORE, 0x0BB9 = radar fusion). Bridge-offered
  inputs live on 0x1234; add a new event there or a new Z2S service. Z2S and S2Z must use different service/instance.
- **mapping.json route** per signal: `zenoh_key`, `service_id`, `instance_id`, `event_group`, `event_id`, `major`,
  `zenoh_type`, `someip_type`, `byte_order`, optional `scale`. S2Z outputs to Zenoh as `"zenoh_type": "string"`.
- **Match the ECU's wire format exactly:** major version, eventgroup, endianness (CAPI = big-endian), CAPI event ID =
  ARXML EVENT-ID + 0x8000. Mismatches fail **silently** — check SUBSCRIBE/OFFER lines in both logs first.
- **vsomeip ECUs** need the SD multicast route in their namespace: `ip route replace 224.0.0.1/32 dev eth0` (`NET_ADMIN`);
  every offered service needs a port in the ECU's own vsomeip json (plain `"unreliable": "<port>"` form).
- **ECU in a VM on its own routing host** (QNX PVM behind the card's bridge): follow guide 12 §5 (8 integration points, each with its check; template: card `autoverse-hpc`).
- Restart only the bridge after changing `mapping.json` (`bridges/someip/zenoh-someip-bridge/scripts/ctl.sh stop && start`).

## 1b. CAN / serial ECU checklist

- Allocate CAN IDs not used on the bus (see `OKF-xverse-catalog--can-mappings.md`; lights use 0x1F1/0x1F4, the EGO request frame is 0x1F0).
- Write a Zenoh2CAN profile: `can_buses`, `mappings[]` with `direction`, `can_message`, `signals[]` (bit layout, factor,
  offset, min/max). Prefer a dedicated profile per ECU (like ThreadX) over editing the shared `config.json`.
- Serial boards: add a `serial_ports[]` entry (device by-id glob, baudrate, `to_serial`/`from_serial` id+mask filters) and
  run Serial2CAN on the same bus as the Zenoh2CAN profile. Digital twin: run the same firmware/controller in a container
  with its own `vcan0` (pattern: `external_hackathon_ecus/ThreadX_AutoSD_Twin`).

## 1c. Zenoh-native ECU checklist

- Use `zenoh` Python/C/Rust; connect in client mode to `tcp/127.0.0.1:7447` (host) or `tcp/172.31.42.1:7447` (from `xverse-someip`).
- Parse inputs as text, publish outputs as text; publish status on change and/or at a fixed rate (document which).

## 2. Package and control it

- Give the ECU a folder under `vecu/<name>` (virtual) or `external_hackathon_ecus/<name>` (external/board), ideally its own
  repo listed in `autoverse.repos` (`type: git`, `url: git@github.com:The-Xverse/<repo>.git`, `version: <branch|tag>`), then `vcs import . < autoverse.repos`.
- Provide `ctl.sh` with **idempotent** `up|start` / `down|stop` (build image if missing, create networks if missing, wait for
  readiness, exit non-zero on failure). Docker: fixed container name, `restart: no`, explicit network/IP.
- Provide a README (what it consumes/produces, keys, IDs, how to run alone, how to verify).

## 3. Register it in the launcher (`run_autoverse.py`, `build_steps()`)

Append a step dict in the right order (inputs' producers first, the bridge after SOME/IP ECUs is fine — SD re-subscribes):

```python
steps.append({
    "name": "My ECU (what it is)",
    "containers": ["my-ecu"],          # health-checked by the supervisor; omit for host processes
    "cwd": "$AUTOVERSE_ROOT/vecu/my_ecu",
    "cmd": ["./ctl.sh", "up"],
    "stp": ["./ctl.sh", "down"],
    "kill_patterns": [],                 # for host processes: patterns to pkill on stop
    "startup_delay_sec": 1.0,
    # "detached": True,                 # when cmd returns immediately and the ECU runs on its own (boards)
})
```

Guard optional ECUs with an env var / flag (pattern: `AUTOVERSE_ADAPTIVE_AUTOSAR=0`, `--threadx`, `--radar-ecu`) and with a
presence check (image or `ctl.sh` exists). **Gotcha:** `run_autoverse.py` has CRLF line endings — edit in place, don't rewrite it.

## 4. Verify (evidence)

1. Unit/stand-alone: run the ECU alone with a Zenoh probe or `cansend`/`candump` or a SOME/IP test service.
2. Bridge level: logs show OFFER/SUBSCRIBE ACK with the right major/eventgroup; `z_sub` on the output key shows text values.
3. Full stack: `python3 run_autoverse.py --enable-camera-display --vcu-zenoh` and observe the effect in CARLA/cluster.
4. Add/extend integration checks (`aspice/tools/e2e_check.py`, ITC-xx) and record evidence; update docs, then run
   `xverse-kb refresh` so the KB knows the new ECU.

## 5. Definition of done

- [ ] Interface table (keys, IDs, types, rates) in the ECU README
- [ ] Bridge config committed (mapping.json / CAN profile / serial entry)
- [ ] `ctl.sh up|down` idempotent; launcher step added and guarded
- [ ] Manifest entry in `autoverse.repos`
- [ ] Stand-alone + full-stack verification recorded
- [ ] No other ECU modified (X-COM principle); if one had to change, explain why
