# 13 — Eclipse S-CORE on Linux (the ADAS S-CORE ECU in Docker)

**Layer: stack.** The S-CORE ECU as a Linux container: the ECU X-Verse runs today (`docker_setup-adas_score-1`)
and the **fallback when a PC has no QNX SDP/licence** (P-002: same S-CORE sources, `score-linux-x86_64`, QNX-only
requirements recorded as not verifiable on this machine). How it is composed into a system is Studio's job (guide 09);
*legacy* lines describe the old `run_autoverse.py`/`ctl.sh up` wiring.

Sources (read-only, cite): `vecu/s-core/{README.md,make.sh,ctl.sh}`, `vecu/s-core/cc_s-core/README.md`,
`cc_s-core/deployment/xverse/docker_setup/{entrypoint.sh,docker-compose.yaml,vsomeip.json}`,
`cc_s-core/ZENOH_SOMEIP_BRIDGE_FIX.md`, `cc_s-core/SCORE_EVENTGROUP_PATCH_PROPOSAL.md`. QNX variant: guide 11.

## 1. What runs in the ECU
- `someipd` (vsomeip routing manager + SOME/IP side), `gatewayd` (mw::com ⇄ SOME/IP, config
  `cruise_control_someip_config.bin`), the apps (`cruise_control_main`, `aeb_main`), optional SOVD diagnostics
  (`SDV_DIAG_APP`: `eclipse` = `cruise-control-diag`, else `sdv-receiver-diagnostics`).
- mw::com services: S-CORE IDs **8000 (input) / 8001 (output)**, instances `cc/input`, `cc/output`; the gateway maps
  them to SOME/IP **0x1234** (in) and **0x0BB8** (out, major 1). Configs: `gateway_mw_someip_config.json` (→ `.bin`
  by Bazel), `score/cruise_control/config/mw_com_config.json`, `deployment/xverse/docker_setup/vsomeip.json`,
  `logging.json`.
- Cruise control: 50 ms cycle, PID Kp 0.25 / Ki 0.03 / Kd 0.12, acceleration clamped −3…2 m/s², delta commands
  ±20 km/h; inputs `sim_clock_sts`, `ego_velocity_sts`, `ego_delta_speed_sts`, `vcu_cc_engage_sts`; outputs
  `adas_cc_target_speed_sts`, `adas_throttle_req`.

## 2. Build (Bazel in S-CORE's devcontainer)
- `make.sh` (devcontainers CLI): `bazel build //tests/integration:cruise_control_someip_config`,
  `//tests/integration/gatewayd //tests/integration/someipd`, `//score/cruise_control:cruise_control_main`,
  `//score/aeb:aeb_main`; then the runtime image `docker_setup-adas_score`. `SCORE_FOR` = `X-Verse` (default) |
  `Inc-Tests` (S-CORE's own integration images, adds `car_simulation`) | `All`.
- Unit tests: `bazel test //score/cruise_control:cruise_control_unit_tests`.
- **Stale disk cache gotcha:** with `--disk_cache` + GC, Bazel can report a cache hit whose `.so` was evicted
  (notably after `bazel clean`): `gatewayd.exe`/`someipd.exe` link a library that is not on disk. Check
  `ldd <bin> | grep "not found"` after the build; if any, rebuild once with `--disk_cache=` (make.sh does this).
- Versions (one place, `MODULE.bazel`): `score_communication` 0.3.0 @ d609be9, `score_someip_gateway`
  (`eclipse-score/inc_someip_gateway`) @ f8a196c, `score_baselibs` 0.2.13, vsomeip 3.6.1 (COVESA, no-Werror patch),
  Bazel 8.7.0, devcontainer v1.11.0. Patches: `someipd-eventgroup-subscribe.patch` (guide 12 S-6).

## 3. Run (the container is its own SOME/IP ECU)
- Address **172.31.42.3** on `xverse-someip` (`SCORE_SOMEIP_IP`); SD 224.0.0.1:30490.
- `entrypoint.sh` must: clear LoLa (`rm -rf /tmp/mw_com_lola/`), find the interface that holds the vsomeip unicast
  address (fail if none: "is the container on the SOME/IP network?"), add `ip route replace 224.0.0.1/32 dev <if>`
  (guide 12 S-1), check every required binary/config exists, then start gatewayd, someipd, the apps.
- A root-owned `/tmp/mw_com_lola` or `/tmp/score-xverse` on the **host** (from a run with host IPC) blocks a fresh
  enrolment of the Studio component: remove with sudo (REQ-002, 2026-11-13).
- Logs: `docker logs --timestamps --tail N` (`--since` returned nothing here).
- *Legacy:* `cd vecu/s-core && ./ctl.sh up|start|stop` (must run from that folder; compose project path is relative);
  `start` must `docker compose up -d` so a changed compose recreates the container (guide 14 H-6).

## 4. With the Zenoh⇄SOME/IP bridge
The bridge (172.31.42.2) and S-CORE meet only through SOME/IP-SD. The integration needed: the eventgroup patch (or
bridge `event_group` = event id), majors per route, string `unreliable` ports, typed payloads (guide 12). Root cause
history and both-direction proof: `ZENOH_SOMEIP_BRIDGE_FIX.md` (its `/tmp` shared-domain part is *legacy*).
