# P-005 — Real-environment knowledge as checks, smoke and scripts (REQ-002 live runs, 2026-11-14)

Status: APPROVED 2026-11-14 (PO: "avança com todos os passos"). Implementation in progress.

## What happened
REQ-002 (QNX 8.0 + S-CORE HPC card in Studio) passed every factory gate (unit, integration B11, bench B13) and then
needed six attended live runs and a direct diagnosis to work end to end. Each live run found one more real-environment
defect, and each code fix went through the full crew loop (hours). The defects of 2026-11-14 alone:

| # | Defect | Found by | Already known? |
|---|---|---|---|
| D1 | Enrolment released only `qnx.ifs`; the runner needs `disk-qemu.vmdk`, `disk-qemu` and `id_ed25519` beside it | runner exit 1, then "no pidin" | L-26 (said "pin a released artefact", not what it contains) |
| D2 | The bridge binary overwrites `VSOMEIP_CONFIGURATION` (`someip_bridge.cpp` init), the card's routing-host config was never read | 600 reconnects to `/tmp/vsomeip-0` | no |
| D3 | Host route for the SD group 224.244.224.245 went via Wi-Fi, so vsomeip SD never started (`netlink mc=0`) | bridge never saw 0x0BB8 | **yes: guide 12 S-1** |
| D4 | QNX offered 0x0BB8 with major 1, the bridge subscribes with major 0; the PVM rejected every subscription | PVM `vsomeip.log` | **yes: guide 12 S-3** (and s-core `93f8ea1` fixed only the input service) |
| D5 | `liverun.py` preflight/health and the auto-driver assume the old stack (`run_autoverse.py`, `bridge-e2e`, router container, Linux `score-adas`, `test/manual_control/input`); under Studio nothing of it applies | `liverun.py drive` refused | no |

Two of the five were written in the factory's own guide. Written knowledge did not prevent them; nothing checked it.

## Principle
Knowledge enters the factory in the strongest form that fits, in this order:
1. **a check in code** that fails before the PO is asked (preflight, start refusal, lint);
2. **a real-environment smoke** that runs the real ECU and bridge without Studio before any live run is offered;
3. **a script** for every operational step (no conductor typing commands);
4. **a recipe + template** for the next ECU of the same kind;
5. **a lesson** only for what none of the above can hold, linked to the check that enforces it.

## Proposal
1. **Card start refusals and preflight (code, XV-STUDIO via CR + factory `studio_preflight.py`):**
   - the SD multicast group routes via the SOME/IP network interface (D3), with the exact fix command;
   - the enrolled image folder holds every file the runner reads (D1): `enrol` refuses an incomplete folder;
   - the bridge is started with its config where the binary reads it (D2) — fixed in `bridge_argv`; the `--live`
     preflight checks the bridge log says `Routing Manager [Host]` and uses the card's config;
   - `--live` reads the ECU's own vsomeip log for `does not match` (D4) and the card's bridge name (not `bridge-e2e`).
2. **Interface lint (factory `someip_lint.py`, B2 and B13):** for every SOME/IP service the bridge maps
   (`mapping.json`), the offering ECU's gateway config states the same major as the bridge subscribes (0), the same
   eventgroups and event IDs (guide 12 §3 contract). D4 becomes a lint error at B2, not a live-run surprise.
3. **Real-environment smoke `hpc_smoke.py` (new B13 step, card-generic):** start the enrolled runner and the card's
   bridge exactly as the card does (no Studio, no run claim), wait for health, SD offer seen, subscription accepted
   (ECU log has no rejection), one Zenoh input reaches the ECU and one ECU event reaches Zenoh; collect all logs;
   remove the containers. PASS is required before B14 asks the PO for a live run.
4. **Operational scripts (factory `hpc_release.py`):** `release` copies the complete image folder from the try-out
   build (with manifest + digests) to `<ws>/private/hpc-release/<sha>/`; `enrol` runs the card's enrol under `env.sh`
   and archives the old record; `retire-all` re-retires every claim under the current binding; each logs to
   `patches/<feature>/APPLIED` and the board.
5. **Live run under Studio (factory `liverun.py`):** the stack and health come from the card (Studio's `zenohd`
   process, the card's containers, the ECU's own health probe), not from the old launcher; the auto-driver drives
   through Studio's driver controls (`controls.py` contract: throttle/brake/steer/cruise frames) instead of the
   pygame test channel, so `liverun.py drive` runs the plan's scenarios with no PO at the wheel; screenshots per
   cuttlefish display (`screencap -d <id>`).
6. **Recipe and template:** guide 12 gets §5 "an ECU behind the bridge on its own routing host" (the 8 integration
   points: routing host, bridge config path, SD route, major, eventgroups, enrolment artefacts, health probe, start
   order) with each point linked to its check; guide 03 links it; the hpc card is named the template for the next
   VM-based ECU. Synced to `~/xverse-kb` so every session and `/xverse-add-ecu` reads it.
7. **Lessons:** L-27 (an ECU behind the bridge is a routing-host + SD-route + major contract, see guide 12 §5), linked
   to the checks above; L-26 amended (the released artefact is the whole folder the runner mounts).

8. **Artefact dependencies between packages:** a package whose harness exports a build artefact (SCORE-COM →
   `.qnx-artifacts/hpc_bundle.tar`, IF-01) marks its consumers (XV-HPC builds the QNX image from it) as stale when the
   artefact digest changes; B11 then rebuilds the consumer instead of reusing an early integration run of the same
   commit. (Found with CR-004: the major fix would otherwise never reach the QNX image.)
9. **The board shows conductor work:** every conductor job (live-run diagnosis, CR preparation, factory work while
   Phase B is paused) writes `.phaseb/conductor.json` with a live keeper process and DONE/NOW/NEXT steps, through one
   helper (`conductor_job.py start|step|done`), so the PO never sees a paused factory with no explanation.

## Code fixes of the defects (fast lane, through Phase B)
- CR-003 `xverse-studio/XV-STUDIO`: D2 config mount, D3 route refusal, D1 enrolment completeness.
- CR-004 `vecu/s-core` package owning `tests/integration/gateway_mw_someip_config.json`: 0x0BB8 major 1 → 0 (D4).
The direct fixes in `/data/xverse-ws` (patch `patches/hpc/direct/01-bridge-config-mount.patch`, release folder
`hpc-release/7dc4afe-mv0`) are replaced by the release candidate of these CRs.

## Cost seen
Six live runs over two days, ~10 h of PO time, and two runs lost to the conductor's own manual steps (D1).
