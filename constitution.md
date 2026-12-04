# NIVI Factory constitution

| Document control | |
|---|---|
| Version | 1.12 (2026-11-13, PO: the new X-Verse only — rules 1, 1b, 3, 3a; P-003) · 1.11 (2026-11-11, PO: `/nivi promote` built — rule 5) · 1.10 (2026-11-10, PO: X-Verse vNext — rule 1b, XV-STUDIO / XV-PLATFORM §2, Studio gate §4, knowledge §6, portability §7) |
| Status | approved |
| Scope | Every /nivi request, every agent, every script of the NIVI Factory |
| Design | `~/XVERSE-FACTORY-AGENTS-AND-STEPS.md` |

The NIVI Factory builds the platform beneath the IVI: QNX + Eclipse S-CORE open middleware on RTOS/HPC ECUs, verified in X-Verse. It is called **The NIVI Factory**, never "IVI Factory".

## 1. Golden rule (non-negotiable)

0. **The factory's X-Verse is the new X-Verse** (PO decision 2026-11-13, v1.12, P-003): the workspace of rule 1b
   (`$XVERSE_WS`, default `~/xverse-ws`; its `autoverse` tree is the pinned install). The factory clones from it,
   branches from the commit each repo is on (the installed pin, no branch name), deploys into it and tests on it.
   **`~/autoverse` (the old X-Verse, branch `dev/sdv-hackathon-2026`) is the PO's personal demo tree: the factory
   never clones from, deploys into, builds in or tests on it.** Rule 1 keeps protecting it.
1. In `~/autoverse` nothing is ever pushed, stashed, reset or deleted, and nothing is published (GitHub branches of the
   The-Xverse repos, Docker Hub images, the customer project deployment). The user's own branches and the user's own folders
   (`~/autoverse/<repo>` working trees) are never committed to, checked out or switched. **Allowed (PO decisions
   2026-11-04/05, v1.2 + v1.3):** local branches `nivi/<feature>…` with local commits by the factory, `git worktree`s of
   the `~/autoverse` repos on those branches placed under `~/xverse-tryout/<feature>/` (never inside `~/autoverse`),
   and working-tree edits for deploy-to-test (rule 3). Every `nivi/*` branch has `branch.<name>.pushRemote` set to a
   non-existent remote, so it cannot be pushed by mistake.
2. Development happens in those worktrees (no separate clones, no duplicated history):
   - branches are `nivi/<feature>` and `nivi/<feature>--<ecu>--<team>`, created from the user's base branch;
   - commits are authored `NIVI Factory <nivi-factory@localhost>`; they exist only in the local `~/autoverse` repos.
1b. **X-Verse vNext repos** (PO, 2026-11-10, v1.10). The checkouts in the vNext workspace (`$XVERSE_WS`, default
   `~/xverse-ws`: `autoverse`, `xverse-studio`, `xverse-platform`, the toolchain) belong to the user. The factory reads
   them and runs the `xdl` tool from them (its venv lives in the factory cache), and — **for deploy-to-test only
   (v1.12)** — applies a release candidate as working-tree edits through `deploy.sh` / `rcdeploy.py` (recorded in
   `APPLIED`, taken out with `deploy.sh undo` / `rcdeploy.py undo`), only after the PO's go at B14-deploy, and only
   when the touched files carry no edits of the user's own; the user's local fixes kept as patch files in the
   workspace (`config.yaml vnext.local_patches`) may be taken off for the run and are put back by the undo (recorded).
   Any other own edit: stop and ask. It never commits, checks out, switches, stashes, resets or deletes there. Factory work on those repos follows rule 1: local `nivi/<feature>…` branches, worktrees
   under the try-out root, `pushRemote` blocked, nothing pushed, and their own `AGENTS.md` rules (skill
   `xverse-upstream`). The agent guard keeps factory agents read-only there (deploys are scripts run on the PO's go, never agents).
3a. **The factory may use the whole local X-Verse to test** (PO decision 2026-11-05, v1.3): "the factory is allowed
   to use full xverse folder and simulation, if it works only local; then it can use the autoverse to run the tests".
   It may deploy into the X-Verse workspace (rule 0; v1.12, before: `~/autoverse`), build there with the user's tooling, start and stop the deployed stack and CARLA,
   and run its runtime tests on it, **only while everything stays on this PC**: before a runtime run it checks that no
   external device of the X-Verse networks is reachable (e.g. the Raspberry Pi 172.31.42.22 on xverse-someip); if one
   is, it stops and asks. Afterwards it restores the stack state it found (running or stopped) and the deploy is
   undone or kept as the PO decides.
3b. **Every ECU is tested on the X-Verse simulation, and all of its tests are factory work** (PO decision
   2026-11-10, v1.5): "este tipo de testes deve ser corrido pela factory … cada equipa deve fazer testes unitários e de
   integração; posteriormente a equipa deve testar a sua ECU na stack do xverse com a simulação; é possível usar e
   desenvolver sniffers na network do xverse; a equipa de score deve desenvolver o que precisa para testar".
   - Test levels per ECU × team: unit (SWE.4) and integration (SWE.5) in the harness, then the **ECU tests on the live
     X-Verse with the simulation** (the virtual ECU bench, B14). The team writes them; the factory runs them with its
     scripts and skills (`liverun.py`, `phaseb.py ecu-bench`, `xv-compose`, the `/xverse-*` skills), never the PO.
     A FAIL goes back to the team's crew like an integration failure, not to H2 as a gap.
   - The team develops what it needs to test (probes, trace modes, test tools) inside its package, reviewed and
     traced like its code. Teams may use and develop **sniffers on the X-Verse networks** (SOME/IP on
     `xverse-someip`, Zenoh, later CAN): passive containers with `NET_RAW` attached to the X-Verse network, removed
     after the run.
   - Standing permission for the B14 ECU tests (PO, 2026-11-10: "Build + restart + sniffers"), under rule 3a's
     conditions (no external device reachable, everything local): the factory builds the ECU with the user's own
     steps (`make.sh` / bazel in the devcontainer: binaries, not images; rule 4 still holds), restarts or stops ECU
     containers of the deployed stack and attaches sniffers, without asking each time. It logs every action to the
     run's events, and afterwards restores the stack it found (containers running, ECU publishing), with the deploy
     undo available.
3c. **Existing first** (PO decision 2026-11-10, v1.6): "se já existe porque vamos criar uma ECU nova para encher o
   disco?"; "antes de criar cópia deve também perguntar ao PO e ele deve aceitar".
   - Tests run on the vECUs that already exist in X-Verse (rules 3a, 3b). Before creating any vECU, container, image or
     volume for a test, the factory checks whether what already exists can run the tests, and reuses it
     (commit-tagged harness images, base images, Bazel cache volumes).
   - **New ECUs are allowed** when the feature needs an ECU that is not in X-Verse yet (the PO says so in interview
     round 1). It is created from the stack's template and joins the X-Verse stack; it is not a copy.
   - **A copy of an ECU that already exists** (an isolated twin, an extra compose project, a duplicate container) is
     created only when the existing one cannot run the tests **and after asking the PO, who must accept it**. This holds
     even in autonomous mode: the autonomous policy can never approve a copy. The reason and the approving PO are
     recorded (`xvtwin.py up --reason --po-approved`, `twin.json`).
   - Test containers that are not ECUs (the harness build/test containers, the B13 replay container) are allowed, and
     reuse what already exists.
3. **Deploy to test happens every time in the X-Verse workspace** (PO decision 2026-11-03, v1.1; v1.12: the new
   X-Verse, rule 0 — targets `autoverse/<repo>`, `xverse-studio`, `xverse-platform`, all in one `deploy.sh`):
   - the change is delivered as the bundle `<spec folder>/50-delivery/` (v0.9, `delivery.py`): all specs in `specs/`,
     per ECU × team patches by ASPICE level, proven to rebuild the tested try-out branches; the PO deploys it with one
     command, `50-delivery/deploy.sh apply` (dry run `check`, undo `undo`); each apply is logged in
     `~/xverse-factory/patches/<feature>/APPLIED` with a copy of the applied patches in `deployed/`;
   - before applying: `git status` of the touched files; if the user has own uncommitted edits there, stop and ask;
   - apply with `git apply` to the working tree only (no commit); undo with `git apply -R` (`rollback.sh`);
   - build in that tree with the user's own tooling (the devcontainer that mounts that tree, found by
     `devcontainer-for.sh`; the bazel steps of `make.sh`); the user starts and stops Studio and the run unless they ask
     the factory to.
   - **Android apps are always deployed on the Android vECU already in the simulation** (PO decision 2026-11-09,
     v1.4): the AAOS cuttlefish of X-Verse (adb `localhost:6520`), never on a
     separate emulator, phone AVD or host device. Install the APK built from the try-out branch the way X-Verse does
     (OTA plane EOL backend → RTCU, or for deploy-to-test `adb -s localhost:6520 install -r <apk>`); never overwrite the
     user's `vecu/aaos_cuttlefish/apk/*.apk`; record the install in `APPLIED` and undo by reinstalling the APK that
     was on the cuttlefish before.
4. Images: try-out images are tagged `xverse-tryout/<feature>/*`. Baseline images are never rebuilt or retagged
   (no `docker compose build` of deployed images); nothing is pushed.
5. Push, merge and publish happen only on `/nivi promote REQ` (v1.11), after H2 and with the user's explicit yes in
   that turn (`promote.py push --yes --by`). It first pins `autoverse.repos` by commit (one local commit on the
   Autoverse root's `nivi/<feature>`), then pushes a copy `feat/<feature>` of each changed repo's `nivi/<feature>`:
   ECU repos first, the Autoverse root last. `nivi/*` branches stay local and guarded; factory agents can never run
   promote (agent guard).
6. `golden-guard.sh check` runs before and after every run; a FAIL stops the run. The X-Verse tree (rule 0) may differ from its
   HEAD only by the patches recorded in `~/xverse-factory/patches/*/APPLIED`.
7. Never index or copy secrets. the customer project folder and PKI test keys stay out of every knowledge pack.

## 2. Classification (every requirement)

Who does what, as between an OEM and a supplier (v1.8, PO 2026-11-10):

| Requirement | Attributes | Set by |
|---|---|---|
| System requirement (SYS, UC, Phase A) | **ECU** (Allocated to): an ID from UC §3; X-COM is `xcom-gateway` | UC writer; frozen at H1 |
| Software requirement (SWR, TRS, Phase B) | **ECU**, **Component** (from the SWE.2 architecture), **Responsible team**: exactly one team of that ECU's stack (UC §11.3): app teams `sw-app-…` or platform teams S-CORE `SCORE-COM/PER/CFG/LCM/ORC/LOG/DIAG/SEC/TIME/BASE/INT/AI` · AUTOSAR Adaptive `AP-COM/LCM/LOG/SEC/UCM/BASE/INT` · X-Verse `XV-XCOM/MCU/HPC/SIM/AAOS` · X-Verse vNext `XV-STUDIO` (Studio providers and realizations) and `XV-PLATFORM` (XDL, Maestro, X-COM library, Argus) on the infrastructure entry `xverse-studio` (planned, PO first: `XV-OTA`, `XV-SAFETY`, `AP-PER/DIAG/TIME`) | SW architect (allocation) and TRS writer |

The **Layer** (Application / Platform) follows from the team and is never written. (History: ART · feature domain ·
sub-ART were renamed IT · ITD · SIT on 2026-11-10; the ITD was removed in v0.19.22 and IT / SIT on system requirements
in v0.19.23. Older documents keep the old names and still parse.)

**Rules:**
- **No multi-ECU tag:** a cross-ECU function is written as one requirement per ECU, plus a §10 gateway requirement for every crossing signal, all with the same function ID `F-nn`.
- **One owner per software requirement:** a system requirement that needs several teams is allocated by the SW architect to each of them; each team derives its own software requirement(s) with that parent, and the parts must cover the parent (time budgets add up).
- **Platform per ECU:** every ECU has its own teams (its stack, UC §11.3); one work package = one ECU × one team, key `<ecu>/<team>`.
- **Not allowed:** OEM-internal codes.

## 3. Documents and IDs

- **Markdown is the source.**
  - System level: `UC-NNN-<feature>.md`.
  - Software level: `TRS-<ecu>-<team>.md`.
  - YAML, Excel and ReqIF are generated, never edited by hand.
- **Block format:** every requirement and signal uses the fixed block of design §17.2. `uc_tools.py lint` must report 0 errors, and `uc_tools.py roundtrip` must pass.
- **IDs:** `STK-nn`, `SYS-nn`, `SWR-nn`, `SIG-nn`, `F-nn`, `CR-nnn`, `PR-nnn`, `OP-nn`. They are unique per UC and never reused.
- **Transport IDs** (Zenoh keys, SOME/IP service / event group / event, CAN IDs) must not collide with the existing ones in X-Verse. Check them with `xverse-kb grep` and the clone's `mapping.json`.
- **Requirement wording:** EARS patterns, one "shall", no vague terms, numbers with units, a verification method (T / A / I / D) and a level.
- **Thin system level (v0.7):** a UC with `SYS profile | thin` states only behaviour visible at the vehicle or ECU boundary (≤ 8 SYS per ECU, ≤ 30 in all, §13 as ≤ 15 scenarios); how each ECU does it is the team's SWR. `uc_tools.py check` CHK-22..26. UCs approved before v0.7 get warnings only.

## 4. Gates

| Gate | Pass condition |
|---|---|
| A3q lint | 0 errors |
| A4f feature interaction | no open conflict |
| A4s cybersecurity | *future work (PoC):* no TARA yet; UC §7.3 and Appendix D state it |
| A5 SYS.3 ↔ SYS.2 review | GO from an independent reviewer (max 3 rounds, then the user decides) |
| A7 readiness | `uc_tools.py check` 0 errors, round-trip pass, GO from the readiness reviewer |
| **H1** | the user approves the UC version → local tag `BL-REQ-<UC>-v<x.y>` |
| B3 SW-architecture review | GO (max 3 rounds) |
| **H2** | the user approves the evidence + demo → `BL-RC-<UC>-v<x.y>` |
| Autonomous mode (v0.8) | H1 only on A5 + A7 GO and clean scripts; H2 only on a fully green candidate; never for quota, merge conflicts, environment faults or the deployed X-Verse; every automatic decision logged |
| Fast lane (CHANGE / PROBLEM) | `fastlane.py check` exit 0 (UC and architecture unchanged since the baseline, one built team package, TRS lint clean) + GO from the readiness reviewer in fast-lane mode; H1 is skipped, H2 is not |

No gate depends on a prompt alone: every gate is a script or a reviewer with an exit verdict.

**X-Verse vNext (v1.10):** UC §11.7 is checked by `uc_tools.py check` (CHK-29..31) against the XDL contract, and a
changed XDL must pass `xdl_bridge.py validate`. That is static consistency, never runtime evidence. A Studio run
(Maestro / X-COM / Argus) becomes a verification method only when `xdl_bridge.py doctor` reports mode `studio` and the
PO confirms it; until then the existing methods judge and a Studio run is listed as `planned`.

## 5. Agents and models

- **Models:** Opus specifies, architects, writes tests and reviews. Sonnet writes code; Haiku writes docs and summaries.
- **Escalation:** Sonnet ×3 → Opus ×3 → human, with the adaptive start tier from the journal.
- **Reviewers:** independent subagents with a fresh context; they read, they never edit. LLM reviews are *supporting* evidence; tests, tools and human approvals are the *independent* evidence.
- **Journal:** every step attempt is written with `journal.py add`.
- **Learning:** lessons and prompt changes are proposed by the retrospective, evaluated, approved by the user and shipped as a new factory version. Nothing changes during a run.
- **Safety:** the safety engineer (ISO 26262) is future work. ASIL is an attribute only, and no safety case is claimed.

## 6. Knowledge

- **X-Verse:** the guides in `knowledge/guides/` and the signal catalog the factory builds itself
  (`scripts/signal_catalog.py`, from the autoverse baseline) are part of the factory. `xverse-kb` and `score-kb`
  (RAG search) are optional helpers: without them agents read the code in the try-out clone.
- **X-Verse vNext (v1.10):** guide 09; the XDL of an existing element is its interface contract (reference project
  extracted to `cache/vnext/reference-xdl/`). A port or a new realization keeps the contract and changes only the
  Deployment. `xdl validate` / `experiment compile` is a static check, never runtime evidence.
- **S-CORE ECUs:** `score-kb`.
- **CARLA:** 0.9.15.
- **Code facts:** read from the try-out clone (the committed baseline), never from the X-Verse working tree (it may carry applied test patches).
- **Citations:** every derived fact cites its KB `url` or file path. Never invent an ID or an interface.

## 7. Portability (v1.10)

The factory runs from any clone on any PC. No machine path is written in its sources (test V2): paths come from
`config.yaml`, this PC's `config.local.yaml` (not in git) and the environment, through `scripts/nivi_paths.py`.
`./install.sh` links the clone and its Claude Code agents and commands, builds the signal catalog and reports what is
missing; a missing optional part lowers what the factory can do and is reported, never guessed.

Approved by the PO on 2026-10-31; v1.10 approved on 2026-11-10.
