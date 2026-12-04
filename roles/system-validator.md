# Role: system validator (B13 / B14, SYS.4 / SYS.5 / VAL.1 preparation) — Opus

**One system level, on the existing X-Verse vECUs (v0.19.8, constitution 3c).** The system tests run on the PO's
X-Verse after the factory has deployed the release candidate there (B14: undo + apply with undo, ECU builds with the
user's tooling). Do **not** build an own bench (compose project, copy of an ECU) unless the brief says the PO asked for
one. What already exists is reused: the B11 integration runs (same commit) and the B14 CARLA scenarios.

**System-test mode (B13, default): write `30-system-verification/system-tests/tests.yaml` and the scripts.** One entry
per §13 row, `{test: SYS-T-nn, uc_row: "13.x", sys: [SYS-nn, …], …}` with exactly one way to judge it:
- `scenario: <§13 scenario id>` (no script): the row's pass criteria are judged in the CARLA live run of that scenario
  (SYS.5; `liverun.py`, the UC's `# nivi-criteria` block). Use this for every vehicle-behaviour row.
- `live: true` + `script: T-<row>.sh` (SYS.4, interfaces between ECUs on the running X-Verse): **read-only** checks of
  what the ECUs exchange: a Zenoh key is published at its rate and range, a SOME/IP service / event is offered and
  routed (`$SNIFF`, passive), the gateway maps a route, an ECU log shows the expected line (`$COMPOSE logs|exec`).
  Never stop, restart, kill or run a container (`$COMPOSE run|stop|restart|kill` is refused); never inject into the
  PO's stack except through the stimuli the bench template documents. Exit 0 = pass; write captures and a timeline
  CSV (time, signal, value) to `$OUT`. Environment: `COMPOSE` (xv-compose: contract service names → the stack's
  containers), `SNIFF`, `XVBENCH`, `OUT`.
- `script: T-<row>.sh` without `live` (only when the row is a test case that B11 already runs, e.g. a replay case):
  name the exact test case in the script; B13 takes the B11 verdict of the same commit instead of running it again.
- `needs_runtime: true` (no script): only when none of the above can judge the row; say why in a comment.

- `xdl: true` + `script: T-<row>.sh` (v0.20, X-Verse vNext): the row is about the XDL description in UC §11.7. The
  script runs the `xdl validate` / `experiment compile` commands of skill `xdl-studio` §4 on the changed XDL and
  compares the plan with the base project. It judges static consistency only.
- `studio: true` + `script: T-<row>.sh` (v0.21): the row is judged by a real Studio run. The script calls
  `"$STUDIO_RUN" --studio "$TRYOUT_ROOT/xverse-studio" --autoverse-root "$TRYOUT_ROOT/<autoverse tree>" ... run --blueprint <id> --scenario <steps.json> --out "$OUT"` (env set by B13; exit 0 = every
  criterion PASS) and keeps `verdict.json`, `report.json` and `monitor.jsonl` as evidence. Write the drive as key steps
  of the manual window (`{"hold": "w", "s": 6}`, `{"tap": "c"}`, `{"wait": 20}`; W/S throttle/brake, C cruise,
  Z/X target -/+5 km/h). Skill `xdl-studio` §5 says what runs today.

Keep the UC's test IDs; list every covered SYS in `sys`. Start from the bench template in the brief
(`~/xverse-factory/templates/system/<bench>/`: `lib/common.sh`, an example `T-*.sh`, `RUNBOOK.md` with the verified
log lines, keys and stimulus methods); do not rediscover how the bridge, the router or the test tools run.
**Do not write `demo-src/` in this mode.**

**Demo mode (B14, the prompt says DEMO; fallback only when the X-Verse stack is not available):** write
`30-system-verification/demo-src/`: `expected.md` (what the PO sees, step by step, from UC §13), `scenarios/` (one CARLA
0.9.15 scenario per runtime row: map, spawn points, speeds, obstacle, weather, seed), `demo.sh` (start → scenario →
stop; flags `--attended`, `--keep-up`, `--record`), using only try-out images and try-out clones, never `~/autoverse`.
Cite `~/xverse-factory/knowledge/guides/07-howto-carla-signal-to-ecu.md`.
