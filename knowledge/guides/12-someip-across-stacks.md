# 12 — SOME/IP and vsomeip across stacks (S-CORE, CAPI, the Zenoh⇄SOME/IP bridge, QNX)

**Layer: stack.** How SOME/IP behaves inside and between ECUs. *Which* ECUs are connected, and how, is the
connection layer: in X-Verse vNext Studio composes it (XDL blueprints, cards, providers, contracts; guide 09). Lines
marked *legacy* describe the old `run_autoverse.py` wiring; do not use them to connect anything.

Sources (PO's proven references, read-only, cite them): `vecu/adaptive_autosar_ecus/capi/linux/KNOWLEDGE_TRANSFER.md`
§12–13, `vecu/s-core/cc_s-core/ZENOH_SOMEIP_BRIDGE_FIX.md`, `.../SCORE_EVENTGROUP_PATCH_PROPOSAL.md`,
`bridges/someip/zenoh-someip-bridge/docs/{payload-typing-design,operations-guide,interface-specification}.md`,
`vecu/adaptive_autosar_ecus/score/docs/KNOWLEDGE_TRANSFER.md` §6, §10, §16.13; `interface/CONTRACT.md`.

## 1. The network model
- Every SOME/IP ECU is **its own SOME/IP node** with its own address on 172.31.42.0/24 (Docker network
  `xverse-someip`, gateway .1) and finds the others with **SOME/IP-SD on 224.0.0.1:30490**. No shared vsomeip domain
  (*legacy*: until 2026-10-14 the bridge and S-CORE shared the host `/tmp` as one vsomeip domain; old docs and old
  `/tmp/vsomeip*` files describe that).
- Each vsomeip ECU runs **its own routing manager** (S-CORE: `someipd`).
- **One offer per service instance** on the network. Two ECUs offering the same service/instance (CAPI and S-CORE
  radar, twin and Pi, two S-CORE stacks) break each other silently; every start must refuse while another offers it.

## 2. Silent failures and their fixes (symptom → cause → fix)
| # | Symptom | Cause | Fix |
|---|---|---|---|
| S-1 | Peer offers/searches on the wire, vsomeip never answers; log `netlink: ... mc=0`, offers stay in `pending_sd_offers_` | vsomeip 3.6.1 starts SD only with a route **with an explicit destination** covering the SD group on the unicast interface; the default route does not match | each vsomeip ECU adds `ip route replace 224.0.0.1/32 dev eth0` in its own namespace at start (S-CORE `deployment/xverse/docker_setup/entrypoint.sh`); CAPI's nsomeip does not need it |
| S-2 | `rmi::init_service_info: Port configuration missing for [1234.1]. Service is internal.`; events silently fall back to TCP | vsomeip reads `"reliable"` as value or `{port: N}`, but `"unreliable"` only as a **plain value** | `"unreliable": "30511"` (string), and `is_reliable: false` for UDP events |
| S-3 | Remote subscription rejected | vsomeip rejects another **major version** (`_major != _info->get_major()`) | every route/config states the service's major (S-CORE offers 0x0BB8 with major 1) |
| S-4 | Values arrive but are wrong (e.g. huge or tiny floats) | byte order: CAPI serializes float32 **big-endian** | the contract states the byte order; the bridge route types the payload (payload-typing design) |
| S-5 | Event never matches | ara::gen adds **0x8000** to the ARXML `EVENT-ID` on the wire; vsomeip does not | use the on-wire ID (e.g. 63272 / 63370) in every non-CAPI config |
| S-6 | The bridge rejects S-CORE's subscription / S-CORE never receives bridge events | S-CORE `someipd` subscribes with **eventgroup = event id** (upstream TODO in `inc_someip_gateway` `remote_network_service.cpp`) | the X-Verse S-CORE team's patch `third_party/someipd-eventgroup-subscribe.patch` (uses `eventgroup_ids`); check it still applies after a version bump |
| S-7 | After switching ECUs, values from the new ECU never reach Zenoh | the bridge's UDP socket stays connected to the previous ECU's address | restart the bridge container (test setup only) |
| S-8 | A guest VM (hypervisor) gets nothing | the service allows one subscriber | `maxSubscribers: 2` in `mw_com_config.json` when the guest consumes it too |
| S-9 | No SOME/IP seen in a capture of the QNX twin | the bridge floods multicast only to `br0` itself | capture on `tap0` |
| S-10 | Stale subscription after a hard kill | no StopOffer was sent | stop the middleware cleanly first (runner does it); clean stale `vsomeip*` sockets at start |
| S-11 | `Avoid trigger SD find-service … local service 1234`, no samples | the consumed service is listed in the ECU's own `vsomeip.json` (stale staged copy) | a consumed service is never in the ECU's own service list; redeploy refreshes configs |

## 3. Service / event facts that must be in the interface contract
Service ID, instance, **major**, event IDs **as on the wire**, eventgroup IDs, reliable/unreliable + port, payload
type and **byte order**, the offering ECU (exactly one), subscribers count. A contract item missing any of these is a
defect at B2, not at B13 (REQ-002 F-Q1 was the same class of gap for a file format).

## 4. Proving it (tests, no guesswork)
- Who is on the network: `docker network inspect xverse-someip -f '{{range .Containers}}{{.Name}} {{.IPv4Address}} {{end}}'`.
- Decoded wire capture of one ECU (reference `capi/linux/tests/someip_sniff.py`); SD offers per ECU (HPC runner
  `sd_offer_listener.py`).
- End to end against the contract vectors: `test-harness/run_standalone.sh`, `xcom_sweep.py` (through the bridge and
  Zenoh).

## 5. An ECU behind the bridge on its own routing host (REQ-002)
The `autoverse-hpc` card is the template for the next VM-based ECU (QNX PVM in QEMU/KVM behind `hpc-someip-bridge`).
REQ-002 passed every gate and still needed six live runs; each point below broke once. Each has a check: run it
(P-005).

| # | Integration point | Rule | Checked by |
|---|---|---|---|
| 1 | Routing host | the card's bridge is the vsomeip routing host on the host side (`Routing Manager [Host]` in its log); the ECU runs its own routing manager (§1) | `scripts/studio_preflight.py --live` |
| 2 | Bridge config path | the bridge binary overwrites `VSOMEIP_CONFIGURATION` at init: mount the card's routing-host config **over** `/opt/bridge/config/vsomeip.gateway.json`, never pass it by env | `scripts/studio_preflight.py --live`, `scripts/hpc_smoke.py` |
| 3 | SD route (S-1) | the SD multicast group (hpc: 224.244.224.245) routes via the SOME/IP interface, not the default route (Wi-Fi) | `scripts/studio_preflight.py` (prints the fix command) |
| 4 | Major (S-3) | every bridged service is offered with **major 0** (the bridge subscribes with 0; S-CORE's gateway config said 1 for 0x0BB8) | `scripts/someip_lint.py` (B2, B13) |
| 5 | Eventgroups / event IDs | the offering ECU's gateway config states the eventgroups and on-wire event IDs of `mapping.json` (§3, S-5, S-6) | `scripts/someip_lint.py` |
| 6 | Enrolment | enrol the **whole release folder** the runner mounts (`qnx.ifs`, `disk-qemu.vmdk`, `disk-qemu`, `id_ed25519`), copied with manifest + digests, never a try-out build path | `scripts/hpc_release.py release` / `enrol` |
| 7 | Health probe | the runner's docker healthcheck (PVM `pidin`: someipd, gatewayd, cruise_control + a fresh SD offer) is the ECU's health | `scripts/hpc_smoke.py`, `liverun.py health` |
| 8 | Start order | bridge → runner → vehicle; the ECU's offer reaches the bridge only when both run (S-7 after an ECU switch) | `scripts/hpc_smoke.py` (no Studio) |

Before a live run: `scripts/hpc_smoke.py` PASS (offer seen, subscription accepted, one Zenoh input reaches the ECU,
one ECU event reaches Zenoh), then `liverun.py preflight` in Studio mode (the card's stack and health).
