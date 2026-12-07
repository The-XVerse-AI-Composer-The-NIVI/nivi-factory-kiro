---
description: NIVI Factory, Kiro edition — how the factory's procedures map onto Kiro (paths, tools, questions, sub-agents) and what runs on a PC without X-Verse
---
# NIVI Factory — Kiro edition (always on)

The NIVI Factory turns one sentence from a product owner (PO) into a verified automotive feature: Phase A writes and
checks the contract (ASPICE SYS.1–SYS.3), Phase B builds it per ECU × team and verifies it on X-Verse (SWE.1–SWE.6,
SYS.4–SYS.5). A script decides the order and the gates; agents do the work; the PO decides at H1 and H2.

## Where the factory is (`NIVI`)
`NIVI` is the folder that holds `scripts/nivi_paths.py`: the workspace root when this repository is opened in Kiro,
otherwise `apm_modules/<owner>/<repo>/` (find it with `find . -path '*scripts/nivi_paths.py' -not -path '*/nivi-work/*'`).
The factory's procedure files were written for Claude Code. Read their paths this way:
- `~/xverse-factory/<x>` or `$F/<x>` → `NIVI/<x>`; `~/.claude/commands/<x>` → `NIVI/claude/commands/<x>`;
- `~/xverse-tryout/<feature>` → `NIVI/nivi-work/<feature>` (all work of this edition stays inside `NIVI/nivi-work/`).
Run every script as `python3 NIVI/scripts/<script>.py …` (or `bash NIVI/scripts/<script>.sh …`) from the workspace root.

## Tool mapping
| The procedure says | In Kiro |
|---|---|
| `AskUserQuestion` with options | Ask in chat: the question, numbered options (the recommended one first, marked *Recommended*), then **stop and wait** for the answer. One question at a time. |
| `Agent nivi-uc-writer` (or any `nivi-*` agent), task `…` | Use the Kiro sub-agent of the same name (`nivi-uc-writer`, `nivi-sys-reviewer`, `nivi-readiness-reviewer`, `nivi-feature-interaction`, `nivi-spec-sim`, `nivi-sia`). Pass paths and the task, never file contents. |
| `xverse-kb` / `score-kb` queries | Not installed here. Use `NIVI/knowledge/guides/` (X-Verse, X-COM, S-CORE, QNX know-how), `NIVI/cache/catalog/signal-catalog.md` (every deployed signal, owner, IDs) and `NIVI/cache/vnext/reference-xdl/`. Cite the file path. |
| `golden-guard.sh`, `tryout-create.sh`, `harness.py`, Docker, CARLA, `phaseb.py start` | Not available on this PC (no X-Verse). Say so in one line and continue with the next Phase A step. |

## What runs here and what does not
- **Runs (live, with your models):** triage → A2 interview → A3/A4 use case → A4f feature interaction → A4i desk spike
  (`sia.py map`: every ECU and hop, fields *assumed* because no ECU runs here) → A5 independent review → A6 plan
  (no clones) → A6s spec simulation → A7 readiness → H1 approval (local git tag in the spec folder).
- **Phase B and H2: replayed; live on Kiro only where an X-Verse exists (experimental).** After H1 run
  `python3 NIVI/kiro/phaseb_ready.py`. Exit 1 (no X-Verse, the usual case): offer the `nivi-replay` skill: it walks the
  recorded evidence of REQ-001 (AEB) and REQ-002 (HPC) in `NIVI/evidence/` (recorded with Claude Code as the host).
  Exit 0: also offer `python3 NIVI/scripts/phaseb.py start REQ --host kiro`, saying it is experimental (Kiro CLI
  sessions, one generated agent per role session, the golden-rule guard as a fail-closed PreToolUse hook; not yet
  proven in a full run).
- **Offline proof, no model:** `python3 NIVI/scripts/nivi_demo.py` (checks + spec simulation on the bundled example).

## Hard rules (from the constitution, binding)
- Never invent an ID, interface, value or ECU stack: take it from the catalogue, the guides or the PO; otherwise ask.
- Scripts are the gate: a step is done only when its script check passes (`uc_tools.py lint|check|roundtrip`,
  `criteria.py lint`, `specsim.py run`). Never edit evidence or a model to make a check pass.
- Context discipline: never read or print a whole use case; use `uc_tools.py index|blocks|stats`.
- Reviewers are independent: the writer never reviews its own use case.
- Write only inside `NIVI/nivi-work/`, `NIVI/requests/`, `NIVI/registry/` and `NIVI/journal/`. Never push, never
  change git config, never touch files outside the workspace.
