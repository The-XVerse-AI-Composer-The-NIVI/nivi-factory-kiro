# The NIVI Factory — Kiro edition

**An AI software factory for automotive features.** A product owner (PO) types one sentence. NIVI interviews them,
writes an ASPICE-traceable use case (requirements per ECU, signals, network routes, executable acceptance criteria),
checks it with scripts, has independent agents review it, and simulates it **before any code exists**. Then, on the
X-Verse vehicle simulator, it builds the feature per ECU × team, integrates it, drives it in CARLA, and hands the PO an
evidence pack to accept.

This package brings the factory to **Kiro** as an **APM package**: the conductor, six specialist agents, the
requirement-writing and review skills, and the factory's own scripts. Phase A runs live in Kiro on any PC. Phase B,
which needs the X-Verse simulator, is replayed from two real requests; on a PC that has an X-Verse it can also run
with **Kiro CLI** as its agent host (new in this edition, not yet proven in a full run: see "Phase B on Kiro").

![How a feature goes through NIVI](docs/img/factory-flow.png)

## Why NIVI

**The problem.** A vehicle feature such as emergency braking crosses several ECUs (sensor fusion, ADAS, vehicle
control, the driver's cluster) and several teams, each with its own software stack. In practice every team can be
green against its own tests while the system is not: in our own deliveries, every defect that cost a test drive sat
*between* two boxes. AI coding agents make this worse in a new way: an AI team can be busy without making progress,
retrying the same failure in session after session, and a model asked whether its own work is good usually says yes.

**The idea.** Run AI agents the way the automotive industry already runs people: as an OEM and its suppliers.
- **The PO says what, once.** One sentence, then a short interview. Everything after that is traced back to it.
- **A contract before any code (Phase A).** A use case with one requirement per ECU, the signals, the network routes
  and acceptance criteria a machine can check. Scripts check it, independent agents review it, a spec simulation runs
  it. The PO approves it at **H1** and it is frozen.
- **Suppliers build against the contract (Phase B).** One package per ECU × team, built in parallel: tests first,
  then code, static analysis, an independent code review. Then integration, system tests and a drive in CARLA. The PO
  accepts the evidence at **H2**.
- **A script decides the flow, never a model.** Order, loops, retries, budgets and gates are code. Agents do the work;
  a model never approves its own output.
- **A role for the space between the teams.** The System Integration Architect maps every ECU and route, measures the
  interfaces, answers teams' boundary questions with experiments, and owns failures that cross ECUs.
- **A factory that learns.** After every request, what it proved (build facts, traps, lessons) becomes factory
  knowledge for the next one.

The result is traceable the way ASPICE asks for it: need → system requirement → software requirement → test → result,
both ways.

![Where NIVI works in the ASPICE V](docs/img/aspice-v.png)

## Prerequisites

| For | You need |
|---|---|
| The offline demo and the tests | Python 3.10 or newer, PyYAML (`pip install -r requirements.txt`), git |
| Phase A in Kiro | [Kiro](https://kiro.dev) (IDE or CLI) signed in, with any model it offers ("Auto" works) |
| Installing as a package | [APM](https://microsoft.github.io/apm/) 0.39 or newer (optional: the cloned repository already holds `.kiro/`) |
| Phase B live | Kiro CLI (logged in) and the X-Verse simulator (Docker, CARLA 0.9.15, QNX SDP for QNX ECUs). `python3 kiro/phaseb_ready.py` checks it. Without it, Phase B is replayed. |

No API key, Docker, GPU or simulator is needed to evaluate this package.

## Try it in 60 seconds, without AI

```bash
git clone https://github.com/The-XVerse-AI-Composer-The-NIVI/nivi-factory-kiro.git && cd nivi-factory-kiro
python3 scripts/nivi_demo.py
```

It installs the bundled example (REQ-002: an HPC ECU with Eclipse S-CORE and cruise control) into `nivi-work/` and runs
the factory's own gates on it: lint, cross-reference check, round trip, acceptance-criteria lint, and the **spec
simulation** (11 of 11 scenarios, 99 criteria checks judged on a reference model of the requirements). Then it prints
the measured KPIs of two real requests. Exit 0 = every gate passed.

## Run it in Kiro

1. Open the cloned folder in Kiro and trust the workspace. The `.kiro/` folder is already in the repository:
   1 steering rule, 6 agents, 5 skills.
2. In the chat:
   ```
   /nivi AEB: when an obstacle ahead gets too close for the current speed, warn the driver on the cluster and brake automatically
   ```
   The conductor triages the request, interviews you (numbered options, one question at a time), then hands the work
   to its agents. Kiro asks before each `python3 scripts/…` command; approve them, or allow `python3 *` for this workspace.
3. Other commands: `/nivi demo` (the offline gates), `/nivi status`, `/nivi resume REQ-003`, `/nivi-replay` (Phase B
   of the two real requests, from the recorded evidence).

| Step | What happens | Who |
|---|---|---|
| Triage, A2 interview | Type of request, gaps closed in short rounds; ECUs and their stacks confirmed | conductor + you |
| A3 / A4 use case | System requirements per ECU, signals from the catalogue, routes, executable §13 criteria | `nivi-uc-writer` |
| A4f | Feature interaction against the signals and features already deployed | `nivi-feature-interaction` |
| A4i | Integration desk spike: every ECU and hop of every route mapped | `nivi-sia` + `sia.py` |
| A5 | Independent system-architecture review, GO / RETURN, max 3 rounds | `nivi-sys-reviewer` |
| A6s | Spec simulation: a reference model, the use case's own criteria judged on it | `nivi-spec-sim` + `specsim.py` |
| A7, H1 | Readiness review, review pack, you approve: the use case is frozen (local git tag) | `nivi-readiness-reviewer` + you |
| Phase B, H2 | Build, integration, system tests, CARLA, evidence: **replayed**; with an X-Verse, live on Kiro CLI (experimental) | `/nivi-replay` · `phaseb.py --host kiro` |

Every step ends with a script gate (`uc_tools.py`, `criteria.py`, `specsim.py`, `sia.py`). A model never decides that
its own work is good enough.

## How it is built

```
 you ──/nivi──▶ conductor (skill `nivi`)            one Kiro chat; keeps its own context small
                  │  runs the flow step by step, asks you at the stops (triage, interview, H1)
                  ├──▶ sub-agents (.kiro/agents/)     fresh context each: nivi-uc-writer, nivi-feature-interaction,
                  │                                   nivi-sia, nivi-sys-reviewer, nivi-spec-sim, nivi-readiness-reviewer
                  │        └── follow skills (.kiro/skills/: spec-writing, spec-review, test-design)
                  └──▶ scripts (scripts/*.py)          the gates and the state: nivi_state, journal, uc_tools,
                                                       criteria, specsim, sia, kpi — deterministic, no model
 steering rule (.kiro/steering/nivi-kiro.md)          always loaded: where the factory is, tool mapping, hard rules
 files (nivi-work/<feature>/specs/…)                  every work product, in a local git repo; H1 = a local tag
```

- **The conductor never writes the use case.** It passes paths to a sub-agent and reads back a short summary, so a
  long run does not drown in its own context.
- **Writers and reviewers are different agents**, and a reviewer can only write its review file.
- **The scripts are the same ones the full factory uses** with Claude Code on the real X-Verse. The Kiro edition adds
  the steering rule, the conductor skill, generated agents (`kiro/build_apm.py` builds them from `claude/agents/`) and
  the offline demo. It does not fork the factory.

## Install it as an APM package

```bash
pip install apm-cli            # or: brew install apm · curl -sSL https://aka.ms/apm-unix | sh
apm install https://github.com/The-XVerse-AI-Composer-The-NIVI/nivi-factory-kiro#v1.0.2 --target kiro
```

APM deploys the steering rule, agents and skills into your project's `.kiro/`. The factory's scripts stay in
`apm_modules/…`, where the agents find them. `apm.yml` also has the scripts `apm run demo`, `apm run kpi`,
`apm run test` and `apm run build`.

## Evidence of measurable impact

Measured by the factory itself on two real requests ([evidence/IMPACT.md](evidence/IMPACT.md)):

| | REQ-001 AEB | REQ-002 HPC (QNX + S-CORE) |
|---|---|---|
| System / software requirements | 101 / 150 | 21 / 55 |
| Agent sessions · cost (Phase B) | 169 · 94.16 USD | 219 · 74.24 USD |
| Request → spec approved (H1) | 24.3 h | 1.4 h |
| System tests PASS | 7 of 97 (84 not automated) | 10 of 10 |
| Defects caught before acceptance | 7 of 7 | 12 of 20 |

Between the two requests the factory learnt from its own journal. The first-time-right rate went up for test writing
(58 % → 78 %), SW architecture (33 % → 67 %) and system architecture (50 % → 80 %). The impact page also lists what
the numbers do not claim.

## Phase B on Kiro

Phase B is a deterministic orchestrator, `scripts/phaseb.py`: it decides every step, loop and gate. Only the work
inside a step is an agent session, and every session goes through one function. In this edition that function has
two hosts: Claude Code (`claude -p`, the host of the recorded runs) and **Kiro CLI**
([`scripts/llm_host.py`](scripts/llm_host.py)):

```bash
python3 kiro/phaseb_ready.py                         # Kiro CLI, Docker, X-Verse present?
python3 scripts/phaseb.py start REQ-003 --host kiro  # each step session = kiro-cli chat --v3 --no-interactive
python3 scripts/phaseb.py status REQ-003
```

| Claude Code session | The same session on Kiro CLI |
|---|---|
| role file as system prompt | a custom agent generated per session, `"prompt": "file://<role file>"`, deleted after it |
| allowed tools, `Bash(git diff:*)`, extra dirs | `permissions.rules`: `fs_read` on the work dirs, `fs_write` only on the role's write area, `shell` on the same command prefixes; anything else is an *ask*, and a headless run denies every *ask* |
| read-only reviewers | agent `tools: ["read", "shell"]`, no write rule |
| `PreToolUse` hook → `agent-guard.py` (the golden rule: no push, no write outside the work area, frozen tests) | the same script as the agent's `PreToolUse` hook (matcher `*`). On Kiro it **fails closed**: an unknown tool, a write whose path it cannot read, any write by a read-only role, and any write to `.kiro/` or `.claude/` are blocked |
| model tiers (Sonnet, Opus) and effort | `kiro_models` in `config.yaml`, `--model`, `--effort` |
| usage limit pauses the run | Kiro throttling / credit errors pause it the same way |

`tests/kiro/test_phaseb_kiro.py` runs the real `phaseb.py` session code against a stand-in Kiro CLI that loads the
generated agent and fires its hook: writes inside the work area pass; writes outside it, `git push`, edits to frozen
tests, unknown tools, unreadable paths, secrets and Kiro config writes are blocked; a credit limit pauses the run
without spending a visit. The stand-in sends payloads shaped like Kiro's documented ones, so the test proves the wiring
and the fail-closed rules, not the real CLI.

**What is not proven yet:** a full Phase B run with Kiro as the host, and the exact tool payloads, model ids and
`--effort` values the real Kiro CLI accepts (check the models with `kiro-cli chat --list-models --format json`; set
them in `config.yaml` → `kiro_models`). The KPIs below were measured with Claude Code. Kiro CLI does not report tokens
or cost per session, so on Kiro the token budget is not enforced (the session-visit budget is), and a run is measured
in sessions, wall time, gates and defects, plus Kiro credits from its usage page. Kiro CLI has no turn cap: the
session time cap of `phaseb.py` bounds each session.

## Limitations of this edition

- **Phase B needs an X-Verse.** Building ECU software, integrating it and driving it in CARLA needs the X-Verse
  simulator (Docker images, QNX SDP, CARLA). Without it, `/nivi-replay` shows what Phase B did on two real requests.
- **Phase B on Kiro is experimental.** The Kiro host is tested against a stand-in CLI, not yet in a full run; the
  recorded evidence comes from the Claude Code host. Because the guard fails closed, a Kiro version that names its
  tools differently stops sessions (safe) rather than letting them through.
- **The integration step is a desk spike.** With no running ECUs, the System Integration Architect maps every ECU and
  hop and finds what a desk check can find (missing providers, two writers, ID collisions); every other interface
  field stays *assumed*, and the readiness review sees that.
- **No knowledge-base server.** The agents use the bundled guides, signal catalogue and reference XDL instead.
- **CHANGE and PROBLEM requests** need a feature that Phase B has built, so this edition runs the NEW flow.
- **Cybersecurity (TARA, ISO/SAE 21434)** is designed but not part of the flow yet.
- **A full Phase A run uses many model calls** (interview, writing, three reviewers, simulation): expect tens of
  minutes, depending on the model.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `/nivi` is not offered in Kiro | Open the repository folder itself (the one with `.kiro/`), and trust the workspace: Kiro loads workspace agents and skills only in a trusted workspace. |
| Kiro asks before every command | Expected: it asks before shell commands. Allow `python3 *` for this workspace to run the flow without interruptions. |
| `ModuleNotFoundError: No module named 'yaml'` | `pip install -r requirements.txt` |
| An agent says a script or file is missing | It looked in the wrong folder: the factory folder is the one holding `scripts/nivi_paths.py` (the repository root, or `apm_modules/The-XVerse-AI-Composer-The-NIVI/nivi-factory-kiro/` after `apm install`). |
| "golden guard / tryout / Docker / CARLA not available" | Expected here: those steps belong to the real X-Verse. The flow goes on with the next Phase A step. |
| Start again from scratch | Delete `nivi-work/`, `requests/`, `registry/` and `journal/`; then `python3 scripts/nivi_demo.py` reinstalls the example. |

## What is in the package

| Path | What |
|---|---|
| `apm.yml`, `.apm/` | The APM package: 1 instruction (Kiro steering), 6 agents, 5 skills (`kiro/build_apm.py` generates the agents from `claude/agents/`) |
| `.kiro/` | The same, already deployed for Kiro (`apm install` writes it) |
| `scripts/` | The factory's deterministic half: state, journal, use-case tools, criteria, spec simulation, SIA, KPIs, and the Phase B orchestrator |
| `scripts/llm_host.py`, `kiro/phaseb_ready.py` | Phase B on Kiro CLI: one generated agent per session, and the check that this PC can run it |
| `claude/`, `roles/`, `skills/` | The procedures and role briefs the agents follow (Claude Code edition, shared) |
| `constitution.md`, `docs/design.md` | The factory's rules and its design |
| `knowledge/`, `cache/` | X-Verse know-how, the signal catalogue, the reference XDL: what the agents use instead of a knowledge-base server |
| `examples/hpc/` | The full Phase A record of REQ-002 (use case, reviews, spec simulation, traceability) |
| `evidence/` | KPIs, evidence summaries and traces of REQ-001 and REQ-002 |
| `tests/kiro/` | Package tests: manifest, primitives, no sensitive data, the offline demo, Phase B on a stand-in Kiro CLI |

## Rules the factory keeps

- **The script decides, the PO decides at the gates.** No language model decides the flow or approves its own work.
- **Never invent:** IDs, interfaces, values and ECU stacks come from the catalogue, the code, or the PO.
- **Independent reviews:** the writer of a use case never reviews it.
- **Nothing outside the workspace:** this edition writes only inside the repository (`nivi-work/`, `requests/`) and
  never pushes.

## Tests

```bash
python3 -m unittest discover -s tests/kiro -v     # this package (19 tests, offline)
bash tests/run.sh                                 # the factory's regression suite
```

## The team and the full story

NIVI is built by **The X-Verse AI Composer — The NIVI**. The full story (the PO board, the team crews, the lessons
register, the roadmap) is on the organization page: https://github.com/The-XVerse-AI-Composer-The-NIVI

## License

Apache License 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Built on Kiro, Microsoft APM, Eclipse S-CORE, CARLA
and Eclipse Zenoh. QNX is licensed separately and never included.
