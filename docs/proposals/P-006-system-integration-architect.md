# P-006 — System Integration Architect: prove the interfaces between ECUs before H1 (REQ-002, 2026-11-14)

Status: **IMPLEMENTED 2026-11-15 (factory v0.29.0)** after REQ-002 H2, at the PO's request ("implement it as best as you
can … the linking part of every team"). Design: `docs/design.md` §22. Proposed 2026-11-14 by the PO.

## Why
Every REQ-002 defect that cost a live run sat on a boundary between ECUs, not inside a team's package:

| Defect | Boundary | Would a spike before H1 have found it? |
|---|---|---|
| PR-005 own bridge refused (host network, no IP) | Studio card ⇄ bridge container | yes (start the bridge as planned) |
| PR-007 no vsomeip routing host for the bridge | bridge ⇄ QNX ECU | yes (stand-in offering 0x0BB8) |
| PR-008 D2 bridge binary overwrites `VSOMEIP_CONFIGURATION` | bridge image ⇄ card config | yes |
| PR-008 D3 SD group routed via Wi-Fi | host network ⇄ vsomeip SD | yes |
| PR-008 D4 0x0BB8 major 1 vs bridge major 0 | S-CORE gateway config ⇄ bridge | yes (subscribe from the bridge) |
| CR-004 artefact chain SCORE-COM → XV-HPC image | package ⇄ package | yes (as a documented dependency) |
| PR-008 D1 enrolment folder incomplete | operations | no (P-005 smoke + `hpc_release.py`) |
| PR-006 Studio owner fence | Studio operations | no (P-005 scripts) |

Each team saw only its side and tested against mocks of the others, so all teams were green and the system was not.
No role had the job or the access to run both sides together. Cross-ECU failures in Phase B went to a team builder
who cannot see the other ECU: it answered "blocked" or guessed, and the conductor diagnosed by hand. SYS.3 (system
architecture) is a document; SYS.4 (system integration) happens only at B11–B14, the most expensive place to find an
interface fault.

## Proposal
A new role **System Integration Architect (SIA)**, owner of SYS.3 evidence and SYS.4 integration, with two entries.

### Entry 1 — integration spike, end of SYS.3 (new step A4i: after A4/A4f, before A5/A7 and H1)
- **Input:** UC §3 (ECUs), §4 (signals), §10 (routes), the interface contract draft, the ECU catalogue
  (`config.yaml liverun.ecu_runtime`), guide 12 §3/§5, the existing images and containers of every involved ECU.
- **Bench:** an isolated bench of its own (`xvt-<feature>-sia` compose project and networks, the existing images
  only; never the PO's deployed X-Verse without the PO's go; everything removed at the end).
- **Stand-ins:** an ECU that does not exist yet is replaced by a stand-in that speaks the planned contract: an existing
  ECU of the same stack (e.g. the Linux S-CORE `score-adas` for the QNX one) or a minimal vsomeip/Zenoh stub generated
  from the contract (offers service X major M, eventgroups G, events E, byte order B). The stub generator is a factory
  script, not an agent.
- **Probes (scripts first):** per hop of every §10 route: SD offer seen, subscription accepted (both sides' logs),
  major/eventgroup/event id/port/byte order as on the wire (sniffer), routing host present, SD route on the right
  interface, Zenoh key reached, value and unit decoded. Tools: `someip_lint.py`, `sd_offer_listener.py`, a decoding
  sniffer, `xcom_sweep.py`, `hpc_smoke.py`-style start/stop.
- **Small agent:** only to plan the probes from the UC and to interpret failures (one session, time-boxed).
- **Output (checks, not prose):**
  1. **verified interface contract**: every guide 12 §3 field marked `measured` (with evidence path) or `assumed`
     (reason); an `assumed` field on a route is a readiness finding at A7;
  2. **connection map** (ECUs, addresses, routing hosts, bridges, keys) → `03-system-architecture/integration-map.md`;
  3. **integration acceptance test** per pair of ECUs (smoke rows + lint config) that the teams' packages must pass in
     B11 and that B14 runs before the live run;
  4. **SYS.3 findings** for the UC writer (a requirement or contract that cannot work as written) — fixed before H1.
- **Gate:** A7 readiness requires the spike report; H1 shows "interfaces proven: n of m hops (k assumed)".

### Entry 2 — owner of cross-ECU failures in Phase B (B11, B13, B14)
- A failure whose evidence involves more than one ECU (or a bridge, network, enrolment) is routed to the SIA, not to
  a team builder. The SIA reruns the integration acceptance test on the bench or (PO go) on the deployed X-Verse,
  finds the cause with access to all sides, and writes the PR/CR for the right team (fast lane when one team), with
  the failing probe as the new test. This is what the conductor did by hand on 2026-11-14.
- The test analyst gains one routing rule: "cross-ECU" → SIA.

### Entry 3 — the boundary desk (PO 2026-11-15: "if teams have doubts outside their own black box, they can ask")
- Every team session gets one more tool: a **boundary question** (`10-teams/<pkg>/boundary-q-<n>.md`: what the team
  needs to know about another ECU, a bridge, the network, a build input of another team). Today such a question is
  answered by guessing, by "blocked", or by a team question to the PO, who is not the right person to know which
  SOME/IP major the bridge subscribes with.
- The SIA answers **by experiment on its bench, not by opinion**: it runs the probe that settles the question
  (subscribe, sniff, build with/without an option, read the other ECU's log) and answers with the evidence path.
- Every answer is a **verified fact**: it goes to the shared facts file at once (the asking team and every later
  session read it) and, when it is generic (a stack, a bridge, a tool), to the harvest as a lesson candidate, which
  becomes a check (P-005 principle: check > smoke > script > recipe > lesson).
- A question whose answer changes a contract (major, option, routing host) becomes a contract change through the SIA
  (fast-lane CR for the owning team), never a private agreement between two teams.

### More REQ-002 evidence (2026-11-15)
| Defect | Boundary | Found by | Spike / desk would have |
|---|---|---|---|
| PR-009 `apply_delta_once` set by sw-app-adas, never in SCORE-COM's bundle build | team ⇄ team build | live run, 2nd night | flagged it: a build option is part of the contract (L-28); the probe "one delta event → one change" fails on the bundle |
| CR-004/CR-005 archives never reached the QNX image | package ⇄ package artefact | conductor by hand | owned the artefact chain (now B11 `b11_qnx_image`) |
| SYS-T-01 ran after the hpc card was stopped | system test ⇄ bench state | B14 system rows FAIL | stated the bench state each system test needs (card, ECU up) |
| SYS-T-03 flags XV-HPC's own guard test as a reference path | system test ⇄ team test | B14 system rows FAIL | reviewed the system test against the packages it inspects |
| SCORE-COM test writer / builder "blocked": QNX run not allowed | team ⇄ factory tooling | 3 team questions to the PO | answered on the bench (it has the QNX run) |

## Limits
- Does not replace the P-005 smoke and the B14 live run: some faults appear only with the final artefacts (D1, image
  build errors).
- An ECU with no stand-in possible (new hardware, unknown stack) gets a weaker spike; the readiness review says so.
- Cost must stay below one live run: scripted probes, one agent session, time-boxed (config `limits.sia_minutes`).

## Implementation outline (after REQ-002 H2)
1. Role brief `roles/system-integration-architect.md`, agent definition, step A4i in `nivi.md` / `nivi-plan.md`.
2. Scripts: `sia_bench.py` (compose bench from the ECU catalogue), `sia_stub.py` (vsomeip/Zenoh stub from the
   contract), `sia_probe.py` (hop probes → verified contract fields), reusing `someip_lint.py`, `hpc_smoke.py`.
3. Contract schema: `measured|assumed` + evidence per field; A7 readiness rule; H1 pack line.
4. Phase B routing: cross-ECU classification in the test analyst and `route_failure`; SIA session with bench access.
5. Tests: replay REQ-002 — the spike on today's images must report D2, D3, D4 and the PR-007 routing host as failed
   hops (acceptance test of the proposal itself).

## Implemented (v0.29.0, 2026-11-15)
| Outline item | Where |
|---|---|
| 1 role brief, agent, step A4i | `roles/system-integration-architect.md`, `claude/agents/nivi-sia.md`, `claude/commands/nivi.md` (A4i, H1 line, autonomous rule), `nivi-analyze.md` + readiness reviewer (gate) |
| 2 scripts | `scripts/sia.py` (one tool, not three: map/bench/stub/probe/exp/accept/desk/check/selftest), `sia_adapters.py`, `sia_stub.py`; reuses `someip_sniff.py`, `xvtwin.py`, `liverun_drive` (Zenoh), `diskguard.remove_image` |
| 3 contract schema | `03-system-architecture/sia/verified-contract.yaml` (measured / contradicted / assumed + evidence per field), an overlay of the interface contract, which stays owned by B2 |
| 4 Phase B routing | blocked reason `boundary` → desk inside every team session (`Run.boundary_desk`); test-analyst cause `integration` → `sia_session diagnose` in `route_failure`; B14 `SIA-ACCEPT` row; `capabilities.py` routes `boundary` / `integration` to the SIA |
| 5 acceptance | `sia.py selftest` (D4 on real sockets, stand-ins); `tests/test_sia.py` (D4 major + NACK, payload size, range, desk, gate, adapters, wiring) |

| 6 bench as a test rig (v0.30.0) | `sia.py bench --release ECU=DIR --image … --router`: boot an ECU from released artefacts (the enrolled image is run, never retagged or removed), the bench's own Zenoh router; catalogue `sia.companions` (an ECU's side containers, e.g. the card's bridge, with a `pre_net` netns holder for addresses the image has no tool for) and `sia.bench_copy` (the installed ECU as-is, read-only mounts: the untouched baseline); `sia.py replay` (open-loop trace replay, §13 criteria, back-to-back, once-per-event) and `sia.py delta` (baseline-delta verdict). First use: REQ-002 SYS-T-02 (`T-13.2.sh`) |

Not built yet (next): B13 / `phaseb.py sysrows` running `bench: sia` system rows by themselves (today they run by
script with the PO's go, e.g. `T-13.2.sh`); a CAN probe adapter; the
board's desk view (desk events are in `events.log` today); REQ-002 replay of D2/D3/PR-007 through `hpc_smoke.py` rows as
SIA probes of the `qnx-runner` adapter.
