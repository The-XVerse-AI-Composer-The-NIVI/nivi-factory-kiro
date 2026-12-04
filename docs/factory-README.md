# The NIVI Factory

You type one command; the factory does the rest (design: `~/XVERSE-FACTORY-AGENTS-AND-STEPS.md`, §19).

**Focus: Eclipse S-CORE use cases for ADAS and automated driving (AD)** (PO, 2026-11-10). The ADAS / AD functions run on
S-CORE ECUs (today `score-adas`); their app team is `sw-app-adas` for both (no separate AD team). The other X-Verse ECUs (`radar-fusion-capi`, `vcu`, `aaos-cluster`, `opensovd-gateway`,
`xcom-gateway`, `carla-sim`) are the peers these functions talk to. They carry only the minimum to be classified: stack,
platform teams and app team, written once in the **ECU catalogue** (`config.yaml liverun.ecu_runtime.<ecu>.teams`).
`uc_tools.py check` rejects a UC §11.3 team outside that catalogue (CHK-27) and warns about a UC ECU missing from it
(CHK-28). BCM, ThreadX lights, `vcu_can`, OTA/RTCU and Simulink stay out of the catalogue until a UC needs them.

```
cd ~/xverse-tryout && claude
/nivi "AEB: when an obstacle ahead gets too close for the current speed, warn the driver on the cluster and brake automatically"
```

## How it works (read this first)

### The flow, from one sentence to a published feature

```
 PO: /nivi "<what you want>"
  │
  ├─ Phase A: the contract (agents + scripts, the PO answers questions)
  │    A2 interview (SYS.1) → A3/A4 use case (SYS.2/SYS.3: requirements per ECU, signals, gateway, XDL)
  │    → A4f feature interaction → A4i integration spike (System Integration Architect: the interfaces
  │      between ECUs measured on the X-Verse that exists) → A5 independent review → A6 plan + try-out worktrees
  │    → spec simulation → A7 readiness review
  ├─ H1   the PO approves the use case: it is frozen (local tag BL-REQ-<UC>-v<x.y>)
  │
  ├─ Phase B: the build, unattended (phaseb.py decides the order; one fresh agent session per role)
  │    B2 SW architecture: one package per ECU × team, frozen interfaces, harness per repo
  │    B1 baseline build + tests in the harness (must be green before anyone changes code)
  │    B5 per package, in parallel: test writer → red check → builder → static analysis → quality evidence
  │       → independent code reviewer   (a question outside the team's box → the SIA's boundary desk)
  │    B11 ECU integration (SWE.5/6) · B13 system tests (SYS.4/5) on an isolated bench or in X-Verse Studio
  │       (a failure across ECUs → the SIA reproduces it with access to every side)
  │    B14 drive in CARLA (you decide) · B15 evidence · B16 harvest · B17 trace audit · B18 golden guard
  ├─ H2   the PO accepts the release candidate and the harvest (local tags BL-RC-<UC>-v<x.y>)
  │
  ├─ harvest.py apply   what the request proved becomes factory knowledge (next factory release)
  └─ /nivi promote      after your explicit yes: pin by commit, push feat/<feature> of every changed repo
```

You type `/nivi` only. A script decides the order, loops and gates; a language model never decides the flow. The PO
decides at H1 and H2, at every scope change and at every action on the running X-Verse. With
`--autonomy autonomous` the factory answers its own routine questions (logged) and stops only at the gates.

### Where the code lives: the X-Verse repositories

X-Verse (vNext) has three layers, each in its own git repository, all checked out in the X-Verse workspace
(`~/xverse-ws` by default):

| Layer | Repository | Role |
|---|---|---|
| Control plane | `xverse-studio` | Studio: UI and API, blueprints, example cards, enrollment, runs (Maestro) |
| Middleware | `xverse-platform` | X-COM native: SDK, bridge, Zenoh routers |
| Simulation and ECUs | `autoverse` | Meta-repository pinned by Studio; its `autoverse.repos` names one git repository per ECU, bridge and simulator (`vecu/s-core`, `bridges/someip`, ...) |

The factory **edits inside these repositories**, but never in your checkout folders:

- For a request it creates a **git worktree** of every repository it needs (`scripts/tryout-create.sh --source vnext`),
  on a local branch `nivi/<feature>` that lives **in the X-Verse repository itself** (same `.git`, no clone, no copy).
  The branch starts at the exact commit your workspace is on.
- The worktree folders are under `~/xverse-tryout/<feature>/`, one per repository (`xverse-studio/`,
  `vecu/s-core/`, a new ECU repository, ...). Crews commit there, locally, one commit per change.
- Your checkouts are never switched, committed to, stashed or reset (constitution rule 1b). That keeps three things
  safe: Studio's **enrollment** (it pins the digests of the installation files; a changed file stops your runs with
  `MPX-INSTALLATION-MISMATCH`), **your own uncommitted edits**, and **parallel work** (you can run your demo while the
  factory builds the next feature, and two requests never share a folder).
- Every `nivi/*` branch is **push-blocked** (a `pre-push` guard and a non-existent `pushRemote`), and factory agents
  cannot run `git push`, `promote.py` or `gh`.
- **Publishing is the last step, and it is yours:** `/nivi promote REQ` shows the plan (`promote.py plan`), and after
  your explicit yes it pins `autoverse.repos` by commit (every changed repo to its new commit, every other one to the
  commit your workspace runs, so the example reproduces anywhere), then pushes a copy `feat/<feature>` of each changed
  repository: ECU repos first, the Autoverse root last. A new ECU needs its GitHub repository first; promote tells you.

Studio runs of the factory (`scripts/studio_run.py`) use the Studio of the try-out worktree, so the version under test
is the factory's, not yours. They take over the desktop, so by default the factory asks before each one.

### The harnesses the factory creates

A **harness** is how the factory builds and tests one repository without touching the machine: a container image
plus the commands that run in it, defined in `harness/<repo>.yaml` (the factory's own) or written by the SW architect
for a repository that has none (`10-teams/<ecu>/<team>/harness.yaml`).

```yaml
repo: xverse-studio            # which repository
team: XV-STUDIO                # which team owns it
image: xverse-studio-harness   # tagged xverse-tryout/<feature>/<image>, never a deployed image
build: {context: ., dockerfile: ${NIVI_HOME}/harness/docker/xverse-studio.Dockerfile}
test:  {cmd: "... pytest ... --junitxml=/out/junit.xml ..."}   # runs with --network none; exit code = verdict
test_paths: [tests/]           # frozen for the builder once the test writer committed them
source_paths: [services/studio-api/src/]   # the package's owned paths
static: {kind: none}           # or clang-tidy / cppcheck / ruff ...
# optional: container_tests (a live bench at B13), check (fast incremental build),
#           run.mounts / run.devices (machine toolchains such as ${QNX_SDP}, devices such as /dev/kvm)
```

| Level | What runs | Where |
|---|---|---|
| **Baseline** (B1) | the repository's own build and tests, before any change | harness image, offline |
| **Crew check** (B5) | build + the team's frozen tests, after every builder attempt | warm build container (incremental) |
| **Quality** (B5) | static analysis on changed lines; for Bazel C++: changed-line coverage, mutation testing, MISRA C++:2023 | same container |
| **ECU integration** (B11) | every package of an ECU merged, all tests again; a replay bundle (`20-ecu-integration/runs/<id>`) | harness images |
| **System bench** (B13) | the ECUs together on an internal Docker network (`templates/system/<bench>/`), scripted stimuli and verdicts | Docker, isolated |
| **Studio** (B13, `studio: true`) | the real example in X-Verse Studio: project from the blueprint, validate, preflight, start, scripted drive, criteria | your desktop, after asking |
| **CARLA** (B14) | the scenarios driven on the local X-Verse, judged by scripts | your X-Verse, after you stopped it |

Toolchains you must license yourself (for example the QNX SDP) are never copied into an image or into git: a
harness mounts them from the machine paths in `config.local.yaml` (`machine: {qnx_sdp, qnx_license}`).

### The System Integration Architect: the link between the teams (v0.29, P-006)

Every team builds one black box against the interface contract and tests it against mocks of the others; in REQ-002
every defect that cost a live run sat **between** boxes (routing host, bridge config, SD route, SOME/IP major, a build
option one team set and another never built, an artefact chain). The **System Integration Architect (SIA)** is the one
role that reaches every ECU of X-Verse and settles those facts **by experiment, not by opinion**:

- **A4i integration spike (before H1):** `sia.py map` derives every hop of every route from UC §3/§4/§10 and the ECU
  catalogue; `sia.py probe` measures each hop on the X-Verse that runs (read-only: Zenoh key + rate + range; SOME/IP
  offer, major, instance, subscriber major, subscription ACK/NACK, event id + payload size), plus experiments inside any
  ECU (`sia.py exp`). The result is a **verified contract** (every field `measured`, `contradicted` or `assumed`, with
  its evidence), an **integration map**, and an **integration acceptance test** per pair of ECUs. A contradicted field
  is a SYS.3 finding fixed before H1; H1 shows "interfaces proven: n of m hops".
- **Boundary desk (Phase B):** a team blocked on a fact outside its box answers `"reason": "boundary"` with its
  question; the SIA answers by experiment, the fact goes to the shared facts file at once, a generic one to the harvest,
  a contract change to a CR draft (never a private deal between two teams); the team's session runs again with the
  answer, no attempt counted.
- **Owner of cross-ECU failures:** the test analyst's cause `integration` sends a failing bundle to the SIA instead of
  a team builder that can see only its side; the SIA names the owning package and the failing probe becomes a check.
- **B14:** the frozen acceptance test (`SIA-ACCEPT`) runs on the deployed release candidate next to the live rows.

Generic by construction: the core (`sia.py`) knows no stack; one **adapter** per ECU kind (`sia_adapters.py`:
container, QNX runner, host process, Android, Studio, stand-in) says how to reach an ECU, chosen by `sia.adapter` in its
catalogue entry. A missing ECU gets a **contract stand-in** (`sia_stub.py`: a stdlib SOME/IP offerer that ACKs/NACKs like
vsomeip, a Zenoh publisher). An isolated bench (`sia.py bench`, own network and image tags) copies existing ECUs only
with the PO's go; it is also the factory's test rig for system tests that need no CARLA: `sia.py replay` plays a
recorded trace into the bench ECUs and `sia.py delta` judges the result against the untouched installed ECU replayed on
the same bench (baseline-delta rule, L-30). `sia.py selftest` proves the probes on real sockets (the REQ-002 D4 major mismatch, replayed with
stand-ins). Role brief `roles/system-integration-architect.md`, agent `nivi-sia`, design `docs/proposals/P-006-…`.

### A factory that learns

At B16 the curator stages what the request proved (recipes, templates, traps, sources, learnt ECU catalogue entries)
in `<ws>/90-harvest/`. You approve it with H2; `harvest.py apply REQ` installs it under `knowledge/` only, and the
next factory release carries it. So the next user, on another computer, gets the same result without your folders.

## Install on any PC (v0.20)

Clone the factory anywhere, then:

```
./install.sh                          # links ~/xverse-factory and the Claude Code agents / commands, builds the signal catalog, checks
./install.sh --autoverse <dir>        # if the autoverse checkout is not found (written to config.local.yaml, not in git)
./install.sh --workspace <dir>        # the X-Verse vNext workspace, if not ~/xverse-ws
./install.sh check                    # check only
```

No machine path is written in the factory (test V2). `scripts/nivi_paths.py` resolves every path: env `NIVI_<KEY>`,
then `config.local.yaml`, then `config.yaml`, and it also searches the usual places for the autoverse checkout. The
factory carries what it needs: the guides (`knowledge/guides/`) and its own signal catalog (`scripts/signal_catalog.py`
→ `cache/catalog/`, built from the autoverse baseline). `xverse-kb` and `score-kb` are optional RAG helpers.

## Implementation quality of the S-CORE teams (v0.20.5–v0.20.6)

Every C++ change of an S-CORE crew (`SCORE-*` platform teams and the app team on an S-CORE ECU) leaves **SWE.3/SWE.4
evidence** that an assessor can read, produced by scripts in the warm build container (no LLM, no extra tokens):

| Evidence | How | Where |
|---|---|---|
| **Frozen tests first** | the test writer commits the tests, they are frozen for the builder (a guard blocks edits), the builder makes them pass | `<ecu>/<team>/tests.yaml` |
| **S-CORE coding rules** | `clang-tidy` with the repo's `.clang-tidy`, else **S-CORE's own** (pinned module, as the S-CORE CI enforces it); `shellcheck` on test scripts, `ruff` on Python; only findings on added or changed lines | `evidence/static-analysis/<n>/` |
| **MISRA C++:2023** | the CodeQL coding-standards pack shipped in the S-CORE image, on the changed packages only; the repo's `coding-standards.yaml` (deviations, disapplied rules) applies | `evidence/quality/<n>/quality.md` |
| **Coverage of the changed lines** | `bazel coverage` + the toolchain's own LLVM tools: line and branch coverage of exactly the lines the crew changed, with the uncovered lines named | same |
| **Mutation testing** | up to 12 seeded faults (comparisons, `&&`/`\|\|`, `+`/`-`, booleans) on the changed, covered lines: a surviving mutant is a missing assertion and goes to the test writer | same |
| **Independent review** | read-only code reviewer that sees the diff, the tests and all the evidence above, never the builder's reasoning; can check API use against the module sources | `<team>/reviews/` |

The crews build on the real S-CORE code, not on prose: builder, test writer, config crew and reviewer get the
**S-CORE module sources at the exact commit the repo builds** (read from its `MODULE.bazel` `git_override`), with the
module's own working examples first (`config.yaml team_modules`, `scripts/module_src.py`). At B2 the factory refuses a
`SCORE-*` package in a repo that does not use that team's module (or asks for `module_free: <reason>`), so no crew is
paid for a module the ECU does not have.

**Measured on real cruise-control work** (commit `de480af`, 400 lines, sandbox run):

| | Result |
|---|---|
| Changed-line coverage | 112/121 lines (92.6 %), 51/64 branches (79.7 %) |
| Mutation testing | 8 killed, 2 survived (score 80 %): two real test gaps found (an exact buffer-limit boundary, a `clock_gettime` failure path) |
| MISRA C++:2023 | 47 findings on the changed lines (`<cstdio>` use, C-style casts, signedness conversions) |
| S-CORE `clang-tidy` | magic numbers, `reinterpret_cast`, an uninitialised member |
| Static analysis on REQ-001 (AEB) | 12 `clang-tidy` findings in the new probe app (unchecked return values, exception escaping `main`) |

Gates are in `config.yaml quality` and default to **report only** (v1.0 targets QM features); an ASIL project switches
them on (ISO 26262-6 Table 9: statement coverage for ASIL A–B, branch for B–D; MC/DC for D is not measured yet).
Limits: Bazel C++ repos only (the CMake bridge keeps `cppcheck` + `clang-tidy`); MISRA findings are evidence, not a
compliance claim; about 15 min of wall time per crew change.

## A self-learning factory for the new X-Verse (v0.22)

The factory is meant to be the AI reference for X-Verse (Studio, XDL): it runs on any computer with the factory,
X-Verse and the vendor toolchains (for example your own QNX SDP), and what it learns stays inside the factory.

| Piece | What it does |
|---|---|
| **Request settings** (`nivi_state.py settings REQ ...`) | `--source vnext` (repos from the X-Verse vNext workspace, branched at their pinned commits; default `autoverse`), `--budget-m` (Phase B context budget), `--studio-runs ask\|auto` (ask before each Studio run, which takes over the desktop), `--reference DIR` (read-only input folders the crews may learn from) |
| **Machine paths** (`config.yaml machine:`, overridden per computer in `config.local.yaml`) | toolchains outside the build images, e.g. `qnx_sdp`, `qnx_license`; a harness uses them as `${QNX_SDP}` in `run.mounts`, and `run.devices` adds e.g. `/dev/kvm` |
| **Harness for `xverse-studio`** (`harness/xverse-studio.yaml`) | `uv sync --frozen` image, offline contract + integration suites |
| **Studio system tests** (B13, `studio: true` rows) | `studio_run.py` from the try-out clones; a busy Studio stops, `ask` stops for the PO first |
| **B16 harvest** (`harvest.py`, role `curator`) | stages what the request proved (`<ws>/90-harvest/`): `knowledge/platforms/<name>/` (recipe, templates, traps, sources), guide fixes, learnt ECU catalogue entries (`knowledge/catalogue/<ecu>.yaml`, merged over `config.yaml` at load). The PO approves it with H2; `harvest.py apply REQ` installs it under `knowledge/` only; the next release carries it |

Rules for learnt knowledge: only what the request's evidence proves; pointer-first and short; no machine paths, user
names, vendor binaries or licence files. ECU `references` point inside the factory (`knowledge/...`), never into a
checkout.

## Verification through X-Verse Studio (v0.21)

When this machine runs Studio (`xdl_bridge.py doctor`, skill `xdl-studio` §5), `scripts/studio_run.py run` verifies a vNext feature the way the PO
does: sign-in, project from a blueprint, validate, preflight (`autoverse.platform`), start, a scripted drive in the owned
manual window (XTest, the maintainer's method), stop, cleanup. A passive listener (`scripts/studio_monitor.py`) times
every hop, and the run is judged against criteria (defaults from a reference laptop, i7-10875H / RTX 2070 Max-Q;
override in `config.yaml vnext.studio_run.criteria`):

| Criterion | PASS |
|---|---|
| simulation speed (worst 10 s window) | ≥ 0.85 × real time |
| bridge outside ⇄ VCU, p95 | ≤ 60 ms |
| VCU reaction to S-CORE, p95 | ≤ 100 ms |
| VCU stalls ≥ 0.3 s | 0 |
| cruise request → status | ≤ 300 ms |
| cruise tracking (median, 8 s after engage) | ≤ 5 km/h |
| `NATIVE_INGRESS_BACKPRESSURE`, cleanup | none, complete |

`studio_run.py analyze <monitor.jsonl>` judges a run the PO drove. The system validator uses it for `studio: true` rows.
Paths come from `config.yaml vnext.studio_run` (relative to the workspace).

**Pointer-first ECU knowledge:** an ECU catalogue entry may carry `references` (working code to copy from) and `gotchas`
(one line each, where it is solved). The architect proposes them for a new ECU; crews get them in their brief with
read access, nothing longer (A/B 2026-11-11). `uc_tools.py check` warns (CHK-32) when a UC uses an ECU marked
`status: obsolete`.

## X-Verse vNext: Studio and XDL (v0.20, constitution v1.10)

X-Verse now describes the system in **XDL**, and **Studio** runs it (Maestro, X-COM, Argus). The ECU code stays in the
autoverse repositories. The factory uses the maintainer's Autoverse project XDL as the **interface contract** of every
existing element.

| Tool | What it does |
|---|---|
| `scripts/xdl_bridge.py doctor` | what works here (xdl tool, reference plan digest, pinned platform, Studio); mode `liverun` or `studio` |
| `xdl_bridge.py scenario <UC>` | UC §13 `nivi-criteria` → Scenario XDL (observers on System flows, metrics, `verifies` traces) |
| `xdl_bridge.py deployment <UC> --name <rc>` | a release candidate as its own Deployment (UC §11.7 rows `new deployment`, pinned digest, `satisfies` traces) |
| `xdl_bridge.py validate <dir>` | `xdl validate` + `experiment compile` with the generated files; lists the plan sections that changed |
| `xdl_bridge.py trace <UC>` / `check-catalog` | SYS → XDL element, criterion → metric; config routes and ECUs vs the System XDL and the signal catalog |

UC §11.7 (XDL realization) is checked by `uc_tools.py check` CHK-29..31. Skills `xdl-studio` and `xverse-upstream`
(loaded for repos with XDL, Studio or the platform). New teams `XV-STUDIO` and `XV-PLATFORM` (catalogue entry
`xverse-studio`). `xdl_bridge.py doctor` says whether a machine runs Studio; without it, verification stays on `liverun`.

## Commands

**You only type `/nivi`.** The steps below it run on their own.

| Command | What it does | Status |
|---|---|---|
| `/nivi "<free text>"` | New feature, change to a factory-built feature, problem, or question; NIVI triages it and starts the flow | built |
| `/nivi help` | Shows the commands and an example | built |
| `/nivi board` | Live board at http://127.0.0.1:8765: pipeline, crews, current agent, waiting question, tokens per role, events (local, read-only) | built |
| `/nivi status [REQ-nnn]` | All requests, or one request with its last steps; journal statistics | built |
| `/nivi resume REQ-nnn` | Continues a request at the step where it stopped | built |
| `/nivi approve REQ-nnn` | Human gates H1 (UC baseline `BL-REQ-<UC>-v<x.y>`) and H2 (release candidate `BL-RC-<UC>-v<x.y>`), local tags | built |
| `/nivi replay RUN` | Re-runs a recorded test bundle from its commits, no LLM | built |
| `/nivi demo <feature> [--version v] [--attended]` | Shows the demo bundle (expected view, recording); live CARLA run only with the deployed stack stopped | built (live run not yet proven) |
| `/nivi promote REQ-nnn` | After H2 and your explicit yes: pins `autoverse.repos` by commit, publishes `feat/<feature>` of every changed repo (ECUs first, Autoverse last) | built (v0.23) |

**Internal steps** (the conductor runs them; you normally never type them):

| Step | Command file | Agent (read-only reviewer) |
|---|---|---|
| A1 constitution | `nivi-constitution` | |
| A2 interview (SYS.1) | `nivi-interview` | |
| A3 / A4 UC writing (SYS.2 / SYS.3) | `nivi-uc` | |
| A4f feature interaction | | `nivi-feature-interaction` |
| A4i integration spike (P-006) | `sia.py` (scripts) | `nivi-sia` (System Integration Architect) |
| A4s cybersecurity (TARA) | *future work (PoC)* | `nivi-cybersecurity` (kept, not run) |
| A5 SYS.3 ↔ SYS.2 review | | `nivi-sys-reviewer` |
| A6 plan + try-out clones | `nivi-plan` | |
| A7 readiness | `nivi-analyze` | `nivi-readiness-reviewer` |

**Scripts** (used by the steps; handy for checking by hand, `F=~/xverse-factory`):

| Command | Use |
|---|---|
| `$F/scripts/uc_tools.py lint\|check\|parse\|roundtrip <UC.md>` | Linter, consistency check, YAML export, round-trip |
| `$F/scripts/nivi_state.py list\|show\|registry show` | Requests and the feature registry |
| `$F/scripts/journal.py stats\|tier <class>` | What each model solved; starting model per task class |
| `$F/scripts/golden-guard.sh check <snapshot>` | Proves the deployed X-Verse is untouched (PASS / FAIL) |
| `$F/scripts/kpi.py REQ` / `kpi.py compare REQ…` | KPIs of a request (no LLM): lead time, effort per Phase B step (sessions, tokens, USD, LLM h), first-time-right per task class, system-test verdicts, defects by the stage that found them, escaped-H2 count → `deliveries/<REQ>-<feature>/kpi.md` |
| `$F/scripts/sia.py map\|probe\|exp\|bench\|stub\|replay\|delta\|accept\|desk\|answer\|check\|selftest REQ` | The System Integration Architect's tool (P-006): integration map, measured interfaces, boundary desk, gate |
| `$F/scripts/spec-init.sh`, `tryout-create.sh` | Spec workspace and push-disabled clones (normally run by `/nivi`) |

## Phase B (after H1, unattended)

`/nivi` starts `scripts/phaseb.py` in the background after your H1 approval. It is a deterministic orchestrator: the script decides order, loops and gates; each LLM role (`roles/*.md`) runs as a fresh headless `claude -p` session on your Claude subscription (API keys are stripped), with a guard hook (`scripts/agent-guard.py`) that blocks writes outside the role's area, frozen tests, `~/autoverse`, push and non-try-out Docker use.

| Step | Who | Gate |
|---|---|---|
| B0 prep | script | H1 approval + `BL-REQ` tag, UC unchanged, golden guard |
| B2 SW architecture | script seeds `packages.yaml` from the UC classification → `sw-architect` (Opus: repos, owned paths, stage, contract, architecture; no TRS) → script writes TRS skeletons with the §4 SYS copies → `trs-writer` (Opus) per **in-stage** package writes the SWRs | `phaseb.py check-arch` (agents run it themselves): coverage, ownership, TRS lint, harness |
| B3 review | `sw-reviewer` (Opus, read-only); round 2+ reviews the **delta** only | GO / RETURN ×3 → you |
| B1 baseline | `harness.py` | baseline build + tests green |
| B5 crew per package (max 2 in parallel) | `test-writer` (Sonnet; Opus on rework) → red check → `builder` (Sonnet ×3 → Opus ×3) → static analysis (new findings only) → quality evidence (coverage, mutation, MISRA; Bazel C++) → `code-reviewer` (Opus; round 2+ on the delta) | tests frozen, owned paths only, APPROVE ×3 → you |
| B11 integration (SWE.5/6) | script + `test-analyst` on failure; cause `integration` (cross-ECU) → `system-integration-architect` reproduces it on every side and names the owner | green; replay bundle `20-ecu-integration/runs/<id>` |
| B13 system (SYS.4/5) | `system-validator` adapts the verified bench template `templates/system/<bench>/`; script runs it on an **internal** Docker network | green; bundle + recorded timeline |
| B14 runtime (CARLA) | `system-validator` writes the demo sources only if you choose to run it; script runs it after you stopped the deployed stack | you decide: run now or skip |
| B14 system rows | script: `live: true` rows + `SIA-ACCEPT` (the SIA's integration acceptance test, read-only) on the deployed release candidate | every row PASS or accepted by you (node `B14-system`) |
| B15 docs | script (no LLM) | evidence summary (one final verdict per system test) |
| B17 audit / B18 guard | scripts | trace v2 + gaps; golden guard |
| H2 | you | `BL-RC-<UC>-v<x.y>` local tags |

**Token discipline (v0.3, design §21):** every session's turns, context and output tokens are logged in `events.log`; a run stops at the human node `token-budget` above `limits.max_context_tokens` (8 M). Effort per role (`phaseb.py` `EFFORT`): high for architect and TRS writer, low for the test analyst. `scripts/tokens.py <workspace>` gives the per-role table.

**Shorter sessions (v0.4, design §21.4):**
- **Thin S0:** the in-stage package holds at most `limits.s0_max_sys` (12) SYS. The rest goes to a deferred `<key>#S1` package, so nothing is dropped; `check-arch` enforces it.
- **Turn cap:** architect, TRS writer, test writer, builder and system validator sessions end after 35–40 turns (`--max-turns`). A fresh session then continues the same attempt from the handoff, the shared facts and the files on disk, with up to `limits.continuations` (3) restarts. A restart is not a failed attempt.
- **Repo card:** every crew brief carries `10-teams/<ecu>/<team>/repo-card.md`, generated by script for each brief. It lists the build and test commands, build targets, existing tests, the declared API (`file:line`) and files, so there's no repo exploration.
- **Interface-first red check:** the test writer also writes the API skeleton (declarations + stub bodies) in the source paths, and the red check accepts only tests that build and fail on their assertions, not build failures.
- **Cheaper retries:** test-writer fix rounds stay on Sonnet (Opus after 2 failed rounds); the system validator starts on Sonnet (template), Opus on retry; `harness.py` retries network download failures itself (2×) instead of failing an agent attempt.
- **Shared facts:** `10-teams/shared/facts.md`, one line per verified fact, written by any role and read by every later session.

**Thin system level and fast lane (v0.7):**
- New UCs carry `SYS profile | thin`: the system level states only what is visible at the vehicle or ECU boundary (≤ 8 SYS per ECU, ≤ 30 in all), and §13 holds ≤ 15 scenario tests that each cover several SYS. How an ECU does it goes to the team's SWRs at SWE.1. `uc_tools.py check` enforces it (CHK-22..26); `stats` shows SYS per ECU. Older UCs (e.g. AEB, 99 SYS) get warnings only.
- **Fast lane:** a CHANGE or PROBLEM confined to one already-built team package, with no change to the UC, skips the UC edit, A5/A7 and H1: TRS edit → `fastlane.py check` → readiness reviewer (fast-lane mode) → `phaseb.py reopen … --phase tests` → crew, integration, system tests and H2 as usual.

**Modes (v0.8):** two choices per request, made in the board's **Modes** tab (or `config.yaml` / `requests/REQ/settings.yaml`):
- **Delivery flow:** `company` (default): spec + contract once, every impacted ECU's teams in parallel, automatic ECU sign-off, one system integration, one H2: the fewest token-heavy passes. `increments` (S0 app → S1 ECU → S2 all) is kept for later: **about 3–5 M tokens more per increment**, in exchange for earlier end-to-end feedback (design §21.9).
- **Autonomy:** `human` (default): the PO answers every decision. `autonomous`: the conductor and a scripted policy decide (one automatic answer per decision, logged), H1 / H2 only when every check is green; quota, merge conflicts, environment faults and the deployed X-Verse always stay with the PO.
ECU bench tests (`container/*` in tests.yaml) now run on the isolated bench at B13 (script only).

**Lean briefs and journal (v0.7.1):** a brief keeps only what a role needs on most turns (SWR index, contract IDs, `file:line` hits, repo card, latest facts, handoff); the full TRS, contract and code excerpts are in `<brief>.ref.md`, opened by section. Agents query the feature journal with `scripts/notes.py q --ws <ws> <words>` (facts, team lessons, handoffs) and record facts with `notes.py add`. Configuration-only packages get one **config crew** session (Sonnet, low effort: config + tests to green, then review). The code reviewer runs on Sonnet for config, small (≤ 200 lines) and delta reviews, Opus otherwise. At B14 the factory recommends **Skip** when the runtime tests cannot pass yet.

**Live board (v0.6):** run `scripts/nivi-board.py` and open http://127.0.0.1:8765 (local only, read-only). It shows:
- **Overview** (the default tab, for anyone): what is happening now and whether it needs you; key numbers; the 10-step journey in plain words (who does each step, what it produced, when); the delivery plan (delivery 1 = S0 thin slice, 2 = S1 one complete ECU, 3 = S2 the full feature) with every team package's state; what is still missing for the feature; what the factory itself does not do yet. A **Development stage** panel (v0.7.3) shows the one V-model as a track: the specification (SYS.1–SYS.3, H1) once, then the increments S0 App → S1 ECU → S2 Full simulation (the release) of the same V; the journey and the V-model show one chip per increment on steps 5–10, with what is built, what is tested, where it runs, packages built and the H2 acceptance date; the header shows the current stage on every tab. A **Kanban** tab (v0.7.4) shows every requirement of the feature as a card (SWR, or the allocated SYS while a team has none yet), one lane per ECU × team, columns Deferred · Backlog · To do · Tests first · Coding · Code review · Done, filtered by increment (S0 / S1 / S2), team or search, with the system-test evidence of each card's parent SYS. A **Help & glossary** tab explains the terms.
- **V-model:** SYS.1–SYS.3 and SWE.1–SWE.3 on the left, SWE.4–SWE.6, SYS.4, SYS.5 and the H2 acceptance on the right. Each level shows its status, a one-line meaning for the PO, counts (SYS, SWR, tests, runs) and the latest review verdict. Click a level to see its work products (they open in a viewer) and to filter the shells.
- **Agent shells:** one terminal per agent session, showing what it reads, runs and edits, the tool output and its messages. Running sessions update live. Phase B sessions stream to `.phaseb/logs/NNN-<role>.stream.jsonl` (`--output-format stream-json`). Phase A `nivi-*` agents and the `/nivi` conductor are read from Claude Code's transcripts in `~/.claude/projects`.
- The Phase B pipeline, team crews, tokens per role and the events log.

**Signal catalog:** `~/xverse-factory/cache/catalog/signal-catalog.json` (+ `.md`), built by `~/xverse-factory/scripts/signal_catalog.py build` (run by `install.sh`) from `UseCases/SDV_Hackathon_2026/Architecture/message_map.xlsx`, the SOME/IP bridge `mapping.json` and the CARLA `signals_config.json` (committed baseline, read-only). Every agent reads it instead of searching; `uc_tools.py check` rule CHK-20 fails a UC whose new SOME/IP IDs collide with it. `~/xverse-factory/scripts/signal_catalog.py show <key|name|id>`, `free`, `ecu <name>`.

Commands: `phaseb.py start|run|status|decide|h2|widen|reopen|replay|check-arch` (normally via `/nivi`). Repo build/test definitions: `harness/<repo>.yaml` (a package can bring its own, written by the SW architect).

| Built (v0.5.0) | Not yet |
|---|---|
| Phase A (triage → interview → UC → checks → reviews → H1) | Excel + ReqIF export |
| Phase B orchestrator, 8 roles, harness, static analysis, replay and demo bundles, H2 | Live CARLA demo run (scripted, not yet proven on the real runtime) |
| Journal + escalation ladder + adaptive start tier | Retrospective agent, factory evals |
| Golden guard (deployed image tags + factory traces), agent guard hook | |
| Promotion (`/nivi promote`, v0.23) | |

**Layout:**

| Path | Contents |
|---|---|
| `constitution.md` | binding rules (A1) |
| `config.yaml` | paths, models, limits, stage |
| `scripts/` | `uc_tools.py`, `nivi_state.py`, `journal.py`, `spec-init.sh`, `tryout-create.sh`, `golden-guard.sh`, `phaseb.py`, `harness.py`, `agent-guard.py` |
| `roles/` | Phase B role prompts (versioned with the factory) |
| `harness/` | build / test / static-analysis definition per repo |
| `templates/spec/` | `UC-000-TEMPLATE.md`, `TRS-TEMPLATE.md` |
| `registry/features.yaml` | features the factory built |
| `requests/REQ-nnn/` | state per request |
| `journal/` | one line per task attempt |
| `lessons/`, `evals/` | learning loop (§20), factory tests (§18.3) |
| `tests/fixtures/` | linter test UC |

**Commands and agents** (in `~/.claude`):
- `commands/nivi.md` (the conductor);
- `commands/nivi-{constitution,interview,uc,plan,analyze}.md` (the steps);
- `agents/nivi-{sys-reviewer,readiness-reviewer,feature-interaction,cybersecurity}.md` (independent, read-only).

**Which X-Verse (0.26, constitution v1.12):** the factory works on the **new X-Verse workspace** only (`$XVERSE_WS`, default `~/xverse-ws`: `autoverse/` = the pinned install, `xverse-studio`, `xverse-platform`). Try-outs branch from the commit each workspace repo is on; the live run deploys there (`rcdeploy.py` → `deploy.sh`, one deploy over the workspace, undo with `rcdeploy.py undo`) and runs in Studio. `~/autoverse` (the old X-Verse, `dev/sdv-hackathon-2026`) is not used by the factory at all.

**Golden rule:** nothing is ever committed, checked out, stashed or reset in your checkouts; the only change the factory makes there is an undoable, logged deploy-to-test after your go. Try-outs are worktrees under `~/xverse-tryout/<feature>` on push-blocked `nivi/<feature>` branches; only `/nivi promote` publishes, after H2 and your explicit yes.

## Delivery (v0.9)

After the system tests (B15) and again at H2, `scripts/delivery.py build REQ` writes `<spec folder>/50-delivery/`
(script only, no tokens):

```
50-delivery/
  README.md  manifest.yaml  deploy.sh
  specs/SYS.1-stakeholder-needs/  SYS.2-SYS.3-system/  SWE.1-software-requirements/<ecu>/<team>/  SWE.2-software-design/
  teams/<ecu>/<team>/SWE.3-code/NN-<repo>.patch   teams/<ecu>/<team>/SWE.4-unit-tests/   teams/<ecu>/SWE.5-integration/
  system/SYS.4-SYS.5-verification/
```

The patches are the first-parent commits of each repo's integration branch `tryout/<feature>` (each B11 merge
belongs to its team), numbered in apply order and proven in a throw-away clone to rebuild the tested tree.
The PO runs `50-delivery/deploy.sh apply` (dry run: `check`; `status`; `undo`; `--target <dir>`). It refuses if a
touched file has the user's own edits or a patch does not apply, never commits or switches branches, rolls back on a
failed patch, and logs to `patches/<feature>/APPLIED`. The board's Overview shows the delivery; the Kanban has an
**In progress** group (Tests first, Coding, Code review), an "In progress" filter and a "working now" mark.

## Token cuts (v0.10)

Measured on AEB delivery 1 (48.7 M context tokens, 1 175 turns; `tokens.py <spec folder>`), then cut where it was spent:

- **No constitution reads:** every role was told to read `constitution.md` first (7 KB that stays in context for every
  later turn). The rules agents need are in `roles/_common.md`; agents no longer open the constitution or factory scripts.
- **Architect seed:** `seed_packages` also fills `repo` from the A6 plan's work-package table and `harness` from
  `harness/<repo>.yaml` (AEB: 9 of 11 right, 2 left as TODO, none wrong). The brief carries a fixed "Factory facts"
  section (harness.yaml keys, what `check-arch` checks) and the repo-card paths. The first architect session of AEB
  spent 98 turns / 9.1 M tokens, partly reading phaseb.py and harness.py.
- **Rework on Sonnet:** architect rework rounds run on Sonnet; only the last allowed round runs on Opus.
- **Haiku for mechanical roles:** config crew round 1 (Sonnet on round 2, then the normal crew), test analyst
  (Haiku → Sonnet → Opus, until the cause and package are valid).
- **Failure digest:** a red `harness.py check` prints the failing test cases with their messages and the deduplicated
  error lines, not the last 60 log lines (AEB example: 5.3 k → 1.5 k characters); full logs stay on disk.

## Expert skills and imported sources (v0.12)

- **Skills for the factory's agents:** `skills/<name>/SKILL.md` (core rules, put into the brief) + `references/`
  (opened on demand; every session gets `--add-dir skills`). `phaseb.skills_of(<repo>)` picks them by build files.
  First skill: **android** (Kotlin, Compose, Hilt, JVM + Robolectric tests, offline Gradle harness, AAOS cluster facts),
  written from dpconde/claude-android-skill (MIT), Google's android/skills testing-setup (Apache-2.0) and the cluster
  app's own docs. Briefs of test writer, builder, config crew, code reviewer and TRS writer get it; the architect gets
  the harness recipe pointer.
- **`scripts/tryout-import.sh <feature> <src> <rel>`:** a PO source that is not an `~/autoverse` repo becomes a local
  repo in the try-out workspace (base branch = the files as given, work on `nivi/<feature>`, no remote, push guard).
  AEB: `android/digital-cluster-app` from `~/android-apps/digital-cluster-app-etas_score_mvp`.
- **Secrets:** keystores/keys/.env stay untracked; `agent-guard.py` now also runs on Read/Grep/Glob and blocks any
  agent access to them.

## Disk guard (v0.13)
`scripts/diskguard.py status|clean [--dry-run]`. Thresholds are in `config.yaml` `disk:`: clean below 20 GB free, up to 40 GB; pause below 8 GB. `harness.py` calls it before every `docker build` / `docker run`, and cleans up and retries once on "no space left on device". `phaseb.py` calls it before every agent session.

Tiers:
1. **Factory-owned:** stopped factory containers; images and `xvt-*` cache volumes of features with no active request; `dev-*` / `sa` images older than 12 h.
2. **Rebuildable leftovers:** dangling images; Docker build cache unused for 48 h.
3. **Below 8 GB only:** all unused build cache.

Never removed: baseline / `base-*` images of active features, other tagged images, running or user containers, other volumes, `~/.gradle`. If space is still too low after the cleanup, the run pauses at the human node `disk-full` (not a failed attempt; never auto-decided). Log: `journal/disk-cleanup.log`.

## Expert skills for every stack (v0.13)
`skills/` now holds:
- `android` (v0.12);
- `score-cpp` (S-CORE C++/Bazel, mw::com, someipd config; reference `someip-pitfalls.md`);
- `xcom-bridge` (Zenoh⇄SOME/IP mapping.json routes, ctest, ITC scripts);
- `python-zenoh` (vcu_zenoh, CARLA bridge, fake Zenoh/clock tests);
- `test-design` (frozen-test checklist for test writers, code reviewers and test analysts).

`phaseb.skills_of(repo, role)` picks them by build files, without an LLM. The rules go into each brief; references are opened on demand. The skills were built from REQ-001: 18 builder sessions ended blocked, mostly on defects in frozen tests (contradictory boundaries, `.h` read as C, missing assertions, hard-coded majors).

## Token cuts from the full-flow analysis (v0.13)
Measured on REQ-001: 81.2 M context tokens, 112 sessions, 2,694 turns (about 26k per turn).
1. **Refused tool calls** (16 % of 2,270 were refused, each one a wasted turn): read-only commands are allowed (`READ_ONLY_BASH`), and `_common.md` now says one simple command per Bash call (no `cd`, chains, loops, variables or heredocs; edits only with Edit/Write).
2. **Frozen-test defects reach the test writer, not the builder:**
   - a `freeze_gate` runs before tests freeze: tests.yaml names must match the junit names, tests that passed at baseline must not break, and static analysis must be clean (cpp-cmake);
   - a code-review REJECT whose major findings are all `target: tests` goes straight to the test writer, and the committed implementation is kept (it used to be `reset --hard`).
3. **Brief diet v2:**
   - the test diff is a file plus the list of new test names;
   - repo-card caps are 30 files, 3k API and 1.5k tests;
   - 4 journal facts;
   - SWR index rows are shorter, and TRS §6/§9 are capped at 1.8k;
   - the handoff is capped at 2.5k with a Read pointer;
   - skills go only to builders and test writers (test-design only to test writers), at most 2.6k chars each.

Brief sizes on the AEB packages: builder −16 % (plus the inline test diff, up to 12k, removed), test writer −5 %, code reviewer −27 %. Check with `tokens.py` after the next delivery.

## Phase A in the factory, spec skills (v0.13)
- The `/nivi` commands and the 5 Phase A agents now live in `claude/commands/` and `claude/agents/`, linked from `~/.claude/commands` and `~/.claude/agents`, so the whole factory is one folder. Edit them here.
- `skills/spec-writing` (classification, allocation, block format, EARS, thin level, signals) and `skills/spec-review` (A5 / A7 / fast-lane / B3 checklists, severity, delta rounds) **replace** the constitution and design-doc reads. The checklists moved out of the agent files, so nothing is duplicated.
- Guidance each agent loads (chars, re-read on every turn): UC writer 26.1k → 11.7k (−55 %), A5 reviewer 12.7k → 6.2k (−51 %), A7 reviewer 12.7k → 5.9k (−53 %), conductor 28.2k → 19.5k (−30 %; the constitution is read only at A1 or for an open golden-rule question).

## Shift-left and certified platforms (v0.19)
Generic for every feature; REQ-001 (AEB) was used only as real test data.

**1. The factory tests itself and runs pinned code**
- `tests/run.sh` is the regression suite (36 tests, no LLM, no network; `NIVI_SLOW=1` adds Docker replays). It checks that every human node has a way forward, that send-back paths reset the loop counters (`reset_package`), that nothing touches the git stash shared with `~/autoverse` (`wip_save`/`wip_restore` park work under `refs/nivi-wip/*`), and the behaviour of the CLI on a throw-away home.
- `scripts/factory_release.py cut|list|latest|verify|diff|path`: immutable releases in `releases/<v>/` (a copy of the code with a sha256 MANIFEST, symlinks to the live data). A cut is refused when the suite fails. A Phase B run is pinned on its first `start` and re-pinned on `reopen`; `phaseb.py pin REQ [--version V]` changes it at a gate only.
- The test writer's stop node now offers "3 more rounds" / "accept the tests (PO owns them)" / "stop".

**2. Executable acceptance criteria and trace-first tests**
- UC §13 carries a `# nivi-criteria` YAML block: the PO's pass criteria as checks on Zenoh keys (reaches, never, sequence, max/min, all, rate, within_s). `scripts/criteria.py lint|list|judge|expects` (lint rules CRT-00..12 run inside `uc_tools.py check`). `liverun.py` judges every live run against them automatically.
- `scripts/traces.py harvest|capture|list|replay|path`: every live run is kept as a gzip trace in `<ws>/40-traces/`. Golden traces are replayed against the criteria with no stack, and test writers get the real recorded lines in their briefs.
- `scripts/testlint.py` (TL-01..08): frozen tests are linted before they freeze and before each code review: probes that do not exist, case mismatches against the code, asserting exit codes of a kill, and so on. `limits.testlint: block|warn|off`.

**3. Isolated bench, scripted scenarios, spec simulation before H1**
- **PO rule (v0.19.5), existing-first:** tests run on the vECUs that already exist in X-Verse. New ECUs are allowed, but a copy of an ECU that already exists (the twin) is created only when the existing one cannot run the tests **and the PO accepts it** (asked even in autonomous mode): `xvtwin.py up` refuses without `--reason` and `--po-approved`, both recorded (`config.yaml twin.policy: existing-first`). Platform certification also runs on the existing vECUs.
- `scripts/xvtwin.py plan|up|down|status|env|zenoh`: (opt-in, PO request only) the verification twin `xvb-<feature>` is a snapshot of `nivi/<feature>` on its own subnet (172.31.142.0/24) and its own Zenoh router (127.0.0.1:17447). Lifecycle and throw-away tests run there, never on the PO's stack. `phaseb.py ecu-bench REQ --twin`; `xv-compose` has a twin mode.
- `scripts/scenarios.py expand|xosc|coverage`: a `sweep:` over the operating domain (up to 48 variants per scenario), OpenSCENARIO 1.0 export, and a coverage table in the live-run report.
- A6s `nivi-spec-sim` + `scripts/specsim.py check|run`: a small reference model of the UC runs the §13 scenarios in a 1-D longitudinal world before H1. Requirements that contradict each other show up in the H1 pack, not in Phase B.

**4. Certified platforms** (`platforms/README.md`, `scripts/nivi_platform.py`)
- A platform is defined once: S-CORE on Linux x86_64 (v1.0, the deployed baseline) and S-CORE on QNX x86_64 in QEMU (v0.1, defined; build it with `/nivi` and `platforms/score-qnx-x86_64-qemu/BUILD-REQUEST.md`). Its components (runtime image, mw::com config, gatewayd/someipd, toolchain) are repo path globs owned by the platform teams. A feature **pins** a version and normally adds only app packages.
- A feature **may** change the middleware or the image. That is a **platform change**: A6 runs `impact` and `pin`, and the PO decides (even in autonomous mode). `propose` creates a candidate version with a new image tag; a released version is never edited and an existing tag is never re-tagged. B2 refuses a package that touches a platform component without a candidate. After H2, `certify` runs the platform suite plus every consumer feature against the candidate, and `release` is the PO's call only (refused for the autonomous policy).

## v0.19.1–v0.19.24 (fixes from the REQ-001 run)
- 0.19.1: a PO path grant gives the package one more code review (the new code was going straight to "REJECT after N rounds" unreviewed).
- 0.19.2: the disk check knows the size of each harness image (`cache/image-sizes.json`, the S-CORE image is ~24 GB) and removes superseded commit images of that harness first (diskguard only); `diskguard` no longer crashes when its log cannot be written.
- 0.19.7: no copies for B13 either: the B11 bench reuses the base image + warm Bazel cache volume (a tag, no 12 GB commit), and B13 takes the B11 verdict for every system test that runs a test case B11 already ran on the same commit (PO, 2026-11-10); it starts a bench container only for tests B11 did not cover.
- 0.19.8: one system level on the existing X-Verse vECUs (PO, 2026-11-10). B14 first deploys the release candidate to `~/autoverse` with undo (`rcdeploy.py plan|apply|status|undo|restarted`: undo the previous deploys, `deploy.sh apply`, ECU builds with the user's tooling; never autonomous, PO node `B14-deploy`; the restart of a supervised container is handed to the PO). The live run is recorded against the release candidate; SYS.4 interface rows (`live: true`) run read-only on the running stack, SYS.5 rows (`scenario:`) take the CARLA verdicts. H2 is blocked until live evidence exists on the release candidate (`live_evidence`).
- 0.19.9: the RC deploy leaves out repos that are not part of `~/autoverse` (`deploy.sh --skip REPO`; e.g. the cluster app, shipped as an APK) and counts them at the release candidate when `APPLIED` records an install of the tested tip; ECUs without a recipe no longer block the deploy: the factory applies and builds the rest, then hands those ECUs to the PO. A deploy stopped after the undo is logged in `APPLIED`. The score-adas recipe also builds the `tests/integration/*_probe` targets the entrypoint links.
- 0.19.10: what is deployed is built before the release candidate (REQ-001: `aeb_probe` first compiled on the PO's X-Verse at the B14 deploy and failed). B11 also builds every Bazel package a team owns in the repo (`harness.py integrate --also`); every incremental check builds the Bazel packages among the harness's `source_paths`; a PO path grant extends the package harness's `source_paths` as well as `packages.yaml`.
- 0.19.11: cost and value per step (PO improvement 5): `stepcost.py show REQ` gives per Phase B step the LLM sessions, context/output tokens, USD, LLM time, wall time (human waits excluded) and what the step found (FAIL / RETURN / REJECT, routed back) or passed; shown on the board (Technical tab, "Cost and value per step") and in the H2 evidence summary. The UC stays within its budget (PO improvement 4): `uc_tools.py budget UC` (exit 1 when the UC is above 70 KB or an ECU above its SYS cap) is an A7 gate with one slim round by the UC writer (`slim`: merge and move detail to the SWRs, never drop content); still over → the H1 option reads "Approve … over budget (recorded)", and the autonomous policy never approves it. Earlier feedback per ECU (PO improvement 2): when every package of a repo is done, that repo is integrated during B5 (`early_integration`, config `limits.early_integration`, default on), while other ECUs' crews still run; an early FAIL that belongs to one package of that repo restarts its crew at once, and B11 reuses a run of the same merged commit. A reopened package branch is synced with `nivi/<feature>` (merge, no rebase) before its crew restarts, and the code-review diff starts at the merge-base with `nivi/<feature>` (REQ-001 PR-004: the review saw other teams' integrated work as reverted).
- 0.19.12: the board shows why a team went back (PO, 2026-11-10): ECUs & teams → click an ECU → under each team flow, "Why it went back" lists every return newest first (when, from → to, who: code reviewer / factory check / red check / ECU bench / integration / reopen, the reason, and an `open` link to the review, feedback, failure analysis or problem report), plus conductor notes and PO questions. The events log now says why a builder attempt failed, which package a failure was routed to and why a package was reopened. Fix: after a reopened branch is synced, the builder's scope check starts at the sync point (`scope_base`), so files the merge brought in are not counted as the builder's edits (REQ-001: a green fix was marked 'attempt failed').
- 0.19.13: the RC deploy's undo stack holds each undo command once (an apply logged on two `APPLIED` lines no longer gives a second, failing undo).
- 0.19.14: after a factory RC deploy, the drive's preflight checks the release candidate (`rcdeploy.py plan`), not the older delivery named in `live-run.yaml`; `deploy.sh status` reports a repo outside `~/autoverse` (APK) as such instead of 'changed'.
- 0.19.15: ECU health gate and progress (PO, 2026-11-10; PR-005: gatewayd segfaulted at start-up and the drive ran blind). `liverun.py health REQ` checks every ECU with a `liverun.ecu_runtime.<ecu>.health` entry (container up, entrypoint processes alive by executable name, no crash line in its log since the start); the drive preflight runs it, Phase B runs it before the drive (FAIL → PO node `B14-health`: restart, check again) and after it (FAIL → the run is BENCH INVALID, nothing is routed to the teams). Long B14 steps (drive, ECU bench) log a `PROGRESS` line every 60 s.
- 0.19.16: known gaps (PO, 2026-11-10, PR-006): `phaseb.py known-gap REQ --test NAME --pr PR-n --why … --by PO` records a test the PO accepts as a known gap in `30-system-verification/known-gaps.yaml`; the ECU-bench routing never sends it back to a team, and the H2 evidence summary lists it with the decision (never by the autonomous policy).
- 0.19.17: (REQ-001, 2026-11-10) an ECU-bench failure that the test writer keeps as "right test, wrong behaviour" goes straight to the builder (the offline red check cannot see a live-only failure; it looped the test writer, visits 174-175); `rcdeploy.py` says "APPLIED AND BUILT, WAITING FOR YOUR RESTART" instead of "DEPLOY FAILED" when only the PO's restart is missing.
- 0.19.18: names (PO, 2026-11-10): ART → **IT (Implementation Team)**, feature domain → **ITD (Implementation Team Domain)**, sub-ART → **SIT (Sub Implementation Team)**, always written with the meaning in parentheses (templates, skill, constitution, roles, commands, generated TRS skeletons, lint messages, design doc). `uc_tools.py` reads both the new and the old attribute names, so UC-001 and its TRSs (old names) still lint.
- 0.19.19: the ITD (Implementation Team Domain) is **derived** from the SIT (Sub Implementation Team) (`uc_tools.TEAM_DOMAIN`, design §1.2) instead of written in every requirement; app teams are SITs too (`sw-app-adas`, …; `NA` only for transversal SYS). Written by hand only for transversal requirements (every domain touched) and teams without one main domain (SCORE-BASE/INT/AI, XV-ADAPTIVE, XV-MCU): lint CLS-10. Old documents (UC-001: app SIT `NA` + written ITD) still lint clean.
- 0.19.20: every requirement lands with exactly one ECU and one team, as the org page says (PO, 2026-11-10). Lint CLS-11: SIT (Sub Implementation Team) `NA` only on a transversal system requirement (an app requirement names its `sw-app-…` team); CLS-12: a software requirement is never `sw-xverse-transversal` (split it per team); CLS-13: exactly one ECU per requirement. The TRS template no longer offers `NA (app team)`. UC-001/AEB (finished, pinned to 0.19.16) used app SIT `NA`; it now shows CLS-11 with this lint and is not rewritten.
- 0.19.21: valid combinations are checked (PO, 2026-11-10). `uc_tools.py check` CHK-12: the SIT (Sub Implementation Team) of a platform requirement must be an owning team of its ECU in UC §11.3 (an S-CORE ECU has SCORE-*, a Zenoh client or the gateway has XV-XCOM, the OS/VM layer XV-HPC, …). UC template §11.3 names the app team instead of `NA`. UC-001/AEB passes CHK-12.
- 0.19.22: the ITD (Implementation Team Domain, old feature domain) is **removed** (PO, 2026-11-10): it only repeated the SIT (Sub Implementation Team). Classification = ECU · IT (Implementation Team) · SIT. A transversal SYS lists `Teams touched (SIT, Sub Implementation Teams)` (≥ 2 known teams: CLS-10, CLS-02) and Phase B seeds it into the package of every team it touches (B2 allows a transversal SYS in several packages). Package key `<ecu>/<SIT>` (old keys still read: `phaseb.key_team`). An old ITD row is warning CLS-14. Constitution 1.7 §2, design §1 (§1.1 is now the app-team list), templates, skill, roles, `nivi-plan`. UC-001/AEB (pinned to 0.19.16) is not rewritten; with this lint it shows CLS-11 errors and CLS-14 warnings.
- 0.19.23: classification as between an OEM and a supplier (PO, 2026-11-10; constitution 1.8 §2). A **system requirement** (UC) carries only its **ECU**. A **software requirement** (TRS) carries **ECU**, **Component** and one **Responsible team**; the Layer (Application / Platform) follows from the team. IT, SIT, transversal and Teams touched are gone (old rows: warning CLS-14; an old SWR `Sub-ART`/`SIT` is read as the team). Phase B seeds one package per ECU × team of the ECU's stack (UC §11.3) with every SYS under `unallocated`; the SW architect allocates each SYS to the team(s) that implement it (one SYS may go to several teams, one SWR each). B2 check: every SYS allocated, team on the ECU's stack (was CHK-12), no empty package, SWR team/ECU = package. Fixes a v0.19.22 bug: `check_packages` used an undefined name (`transversal`). Platform impact reads the allocation. Templates, skill, roles (architect, TRS writer, SW reviewer), `nivi-plan`, `nivi-uc`, design §1. UC-001/AEB (pinned to 0.19.16) is unchanged.
- 0.19.24: platform teams beyond S-CORE (PO, 2026-11-10; constitution 1.9). AUTOSAR Adaptive (CAPI Machine1: emd, smd, nsomeipd, logd, phmd, cryptod, idsmd, ucmd) gets teams like S-CORE: `AP-COM`, `AP-LCM`, `AP-LOG`, `AP-SEC`, `AP-UCM`, `AP-BASE`, `AP-INT` (replace `XV-ADAPTIVE`: warning CLS-16 in old documents). New `XV-SIM` (CARLA, carla bridge, scenarios) and `XV-AAOS` (Android Automotive platform), both taken out of XV-HPC, which keeps hypervisor, VMs, OS images, boot and platform health. Planned, PO first (warning CLS-15): `XV-OTA`, `XV-SAFETY`, `AP-PER`, `AP-DIAG`, `AP-TIME`. Rule written down: the responsible team owns the code that changes (on Android: app code = app team, platform = XV-AAOS). Design: `xcom-gateway` runs no S-CORE (no SCORE-SEC there). §11.3 stack check reads AP-* teams.
- 0.19.25: focus on S-CORE ADAS / AD (PO, 2026-11-10); the other ECUs get the minimum to be classified. The ECU catalogue (`config.yaml liverun.ecu_runtime`) carries `teams: {platform, app}` for every ECU (score-adas, xcom-gateway, aaos-cluster, carla-sim, vcu, opensovd-gateway, radar-fusion-capi). `uc_tools.py check` CHK-27 (error): a §11.3 team that is not a team of that ECU in the catalogue; CHK-28 (warning): a §3 ECU without a catalogue entry with `teams`. B2 (`phaseb.check_packages`) also checks each package team against the catalogue. Runtime fixes: `vcu` was checked as the launcher `run_autoverse.py`, now `vcu_zenoh/src/main.py` (liverun matches cwd + args, `process_running`); `radar-fusion-capi` pointed at `bridge-e2e` (the X-COM gateway), now the default CAPI ECU container `xverse-adaptive-autosar` (QNX twin / board variants noted); `opensovd-gateway` is S-CORE diagnostics (inc_diagnostics) with SCORE-DIAG. Out of the catalogue until a UC needs them: BCM (Zephyr), ThreadX lights, vcu_can, OTA/RTCU, Simulink PID. UC-001/AEB and its packages pass.
- 0.19.6: the existing-first check reads the live ECU map (liverun.bench_services); the copy refusal now really fires.
- 0.19.5: existing-first instead of a ban on the twin (new ECUs allowed; a copy of an existing ECU only with a recorded reason and the PO's acceptance).
- 0.19.4: harness builds reuse an existing commit-tagged image (check before creating anything heavy; PO rule). Test containers (B13 replay bench) stay.
- 0.19.3: B11 integration no longer rebuilds S-CORE from scratch: `harness.py integrate` gates on the incremental build + all tests (base image + warm Bazel cache volume, offline tests), then makes the system bench image from the base + a copy of the warm cache (minutes instead of ~17 min). Tests run on the existing vECUs; isolated vECUs only on the PO's request.
- 0.26.0 (P-003, constitution v1.12, PO 2026-11-13): the new X-Verse only. Clone source and deploy root = the X-Verse workspace (`paths.autoverse: ~/xverse-ws/autoverse`, `nivi_paths.DEPLOY_ROOT`); base = the installed pin (`base_branch: HEAD`, requests default to `source: vnext`); delivery targets `autoverse/<repo>` / `xverse-studio` relative to the manifest's `deploy_root`, one `deploy.sh` for all; the PO's `local-*.patch` files (`vnext.local_patches`) are taken off for the run and put back by `rcdeploy.py undo`; ECU recipes take `{scripts}`/`{autoverse}` and build in the devcontainer that mounts the tree (`devcontainer-for.sh`); rule 1b allows deploy-to-test after the PO's go. `~/autoverse` is never used.
