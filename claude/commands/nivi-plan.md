---
description: NIVI step A6 — plan repos, ECU × team work packages, environments and the rollout stage; create the try-out clones
argument-hint: "REQ-nnn"
allowed-tools: Bash, Read, Write, Edit, Glob, Grep
model: opus
---
Step **A6 — plan** of The NIVI Factory, for **$ARGUMENTS**. Input: the UC (§3, §6, §10, §11) and `~/xverse-factory/config.yaml`.

Write `04-readiness/plan.md`:
1. **Work packages:** one per ECU × team of that ECU's stack (UC §11.3), key `<ecu>/<team>`, with the estimated size (S / M / L). The SYS-xx carry only their ECU: the SW architect allocates them to the teams in Phase B.
2. **Repos:** per package, the X-Verse workspace repo to clone (`autoverse/<repo>` sub-repos, `xverse-studio`, `xverse-platform`) (e.g. `bridges/someip`, `vecu/s-core`, `core/zenoh`), each with a citation (repo card in `xverse-kb`). Mark new repos or ECUs (scaffolded from `~/xverse-factory/templates/<stack>` in Phase B). For a QNX ECU (S-CORE or CAPI on QNX, QEMU twin, `--hyp`, Pi), plan from `~/xverse-factory/knowledge/guides/08-howto-qnx-qemu-hypervisor-score.md` (§5 is the S-CORE QNX twin plan) and the `/xverse-qnx`, `/xverse-qnx-score` and `/xverse-qnx-vecu` skills. Check the QNX licence, nested KVM and disk (about 20–30 GB) in the environments section, and record the 0x0BB9 one-offer-at-a-time exclusivity.
3. **Environments:**
   - build and unit: try-out Docker image `xverse-tryout/<feature>/<name>`, no network;
   - integration: an isolated Docker network, never the deployed one;
   - system: X-Verse runtime only while the deployed stack is down (run lock).
4. **Stage (§18.2):**
   - **S0:** one package; recommend the smallest end-to-end slice.
   - **S1:** one ECU.
   - **S2:** all packages.
   Recommend a stage and explain the quota impact in one line.
5. **Risks and dependencies between packages:** the interface contract IDs they share.
6. **Certified platform (v0.19, `~/xverse-factory/platforms/README.md`):** after the clones exist, run
   `~/xverse-factory/scripts/nivi_platform.py pin <REQ>` (the feature uses the latest usable version of each platform)
   and `nivi_platform.py impact <REQ>`. If the impact is **app only**, write that line in the plan. If it **changes a
   platform** (middleware, mw::com config, gatewayd/someipd, runtime image, toolchain), that is allowed but it is a PO
   decision, **even in autonomous mode**: ask once with AskUserQuestion **Change the platform (new candidate
   version) (Recommended when the feature needs it)** · **Keep the platform: move the change into an app package** ·
   **Stop here**. On "Change": `nivi_platform.py propose <REQ>` (candidate vX.Y+1, certified with every consumer
   feature before it is released at H2). Write the platform section of the plan: platform, pinned and candidate
   version, components touched, consumer features to re-certify. Phase B (B2) refuses a package that touches a
   platform component without a candidate.

Then create the clones, only for the repos the plan names:
```
~/xverse-factory/scripts/tryout-create.sh [--source vnext] <feature> <repo> [<repo>…]   # source = the request's setting (nivi_state.py settings <REQ>)
```
A source the PO provides that is **not** an X-Verse workspace repo (e.g. an Android app folder or zip, no git) is imported
instead (v0.12): `~/xverse-factory/scripts/tryout-import.sh <feature> <source dir> <rel path, e.g. android/<app>>`. It
becomes a local repo (base branch = the PO's files as given, work on `nivi/<feature>`, no remote, push blocked);
keystores and keys stay untracked. The plan's Repo column names that rel path. Packages in a Gradle Android repo get the
factory's Android expert skill (`~/xverse-factory/skills/android/`) in their briefs automatically.
After that, run `golden-guard.sh check` (it must PASS) and log the step with `journal.py add --role planner --task-class uc-section ...`.

**Replaced ECUs (L-25, L-26):** when a new realization replaces an existing ECU, list every role the old one played, including hidden host roles (e.g. the vsomeip routing host `bridge-e2e` used), and give each side of every replaced link a package. Enrolments pin released artefacts, never a path inside a try-out build folder.
