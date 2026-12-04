# The NIVI Factory — Kiro edition

**An AI software factory for automotive features.** A product owner (PO) types one sentence. NIVI interviews them,
writes an ASPICE-traceable use case (requirements per ECU, signals, network routes, executable acceptance criteria),
checks it with scripts, has independent agents review it, and simulates it **before any code exists**. Then, on the
X-Verse vehicle simulator, it builds the feature per ECU × team, integrates it, drives it in CARLA, and hands the PO an
evidence pack to accept.

This package brings the factory to **Kiro** as an **APM package**: the conductor, six specialist agents, the
requirement-writing and review skills, and the factory's own scripts. Phase A runs live in Kiro on any PC. Phase B,
which needs the X-Verse simulator, is replayed from two real requests.

![How a feature goes through NIVI](docs/img/factory-flow.png)

## Try it in 60 seconds, without AI

Python 3.10+ and PyYAML (`pip install -r requirements.txt`):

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
| Phase B, H2 | Build, integration, system tests, CARLA, evidence: **replayed** here | `/nivi-replay` |

Every step ends with a script gate (`uc_tools.py`, `criteria.py`, `specsim.py`, `sia.py`). A model never decides that
its own work is good enough.

## Install it as an APM package

```bash
pip install apm-cli            # or: brew install apm · curl -sSL https://aka.ms/apm-unix | sh
apm install The-XVerse-AI-Composer-The-NIVI/nivi-factory-kiro#v1.0.1 --target kiro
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

## What is in the package

| Path | What |
|---|---|
| `apm.yml`, `.apm/` | The APM package: 1 instruction (Kiro steering), 6 agents, 5 skills (`kiro/build_apm.py` generates the agents from `claude/agents/`) |
| `.kiro/` | The same, already deployed for Kiro (`apm install` writes it) |
| `scripts/` | The factory's deterministic half: state, journal, use-case tools, criteria, spec simulation, SIA, KPIs, and the Phase B orchestrator |
| `claude/`, `roles/`, `skills/` | The procedures and role briefs the agents follow (Claude Code edition, shared) |
| `constitution.md`, `docs/design.md` | The factory's rules and its design |
| `knowledge/`, `cache/` | X-Verse know-how, the signal catalogue, the reference XDL: what the agents use instead of a knowledge-base server |
| `examples/hpc/` | The full Phase A record of REQ-002 (use case, reviews, spec simulation, traceability) |
| `evidence/` | KPIs, evidence summaries and traces of REQ-001 and REQ-002 |
| `tests/kiro/` | Package tests: manifest, primitives, no sensitive data, the offline demo |

## Rules the factory keeps

- **The script decides, the PO decides at the gates.** No language model decides the flow or approves its own work.
- **Never invent:** IDs, interfaces, values and ECU stacks come from the catalogue, the code, or the PO.
- **Independent reviews:** the writer of a use case never reviews it.
- **Nothing outside the workspace:** this edition writes only inside the repository (`nivi-work/`, `requests/`) and
  never pushes.

## Tests

```bash
python3 -m unittest discover -s tests/kiro -v     # this package (9 tests, offline)
bash tests/run.sh                                 # the factory's regression suite
```

## License

Apache License 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Built on Kiro, Microsoft APM, Eclipse S-CORE, CARLA
and Eclipse Zenoh. QNX is licensed separately and never included.
