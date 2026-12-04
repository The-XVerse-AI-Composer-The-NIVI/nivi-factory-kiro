# P-003 — "New X-Verse only": the factory for a user with only the factory and the new X-Verse

Status: **implemented in 0.26.0** (PO 2026-11-13: "you can do this … we must only leave the old one for my personal working within my demos"). Constitution v1.12. Deviation: §2.1 base = the commit each workspace repo is **installed at** (`HEAD`, what really runs; equal to `autoverse.actual.repos` unless the PO moves a repo), not read from the manifest file. Before: proposal. Origin: REQ-002 B14 live run,
which worked on the PO's new X-Verse (`/data/xverse-ws`) only through PO exceptions and conductor hand steps.

## 1. Problem (REQ-002 evidence, 2026-11-13)
A new user has the factory and the new X-Verse workspace (`~/xverse-ws`: `autoverse/` installed from the pinned
manifest `autoverse.actual.repos`, `xverse-studio`, `xverse-platform`, toolchain). There is no `~/autoverse` and **no
`dev/sdv-hackathon-2026` branch**. The PO's own two-tree setup (old `~/autoverse` + new workspace) is a transition
workaround (memory `two-xverse-trees`). Today the factory still assumes the old world:

| # | Assumption | Where | What happened in REQ-002 |
|---|---|---|---|
| A-1 | base = branch `dev/sdv-hackathon-2026` | `config.yaml base_branch`, `tryout-create.sh`, `tryout-import.sh`, `phaseb.py`, `signal_catalog.py` | worked only because the try-out clones forked at the manifest pins (s-core 320508a, carla b10e6d8); delivery crashed on the branch name (fixed in 0.25.14 by the reflog fork point) |
| A-2 | the new workspace is read-only (constitution rule 1b) | `constitution.md` 1b, agent guard | the live run needs the release candidate there: PO exceptions |
| A-3 | one deploy target tree | `delivery.py` `target_of`, `deploy.sh --target`, `rcdeploy.py AUTOVERSE` | carla + s-core via `deploy.sh --target /data/xverse-ws/autoverse`; Studio (`xverse-ws/xverse-studio`) by hand with `git apply` |
| A-4 | old-world ECU recipes | `config.yaml liverun.ecu_runtime` (`score-adas`: first `vsc-s-core` container, builds `//score/aeb`), `deploy.sh` prints `run_autoverse.py` | the recipe would have built the wrong tree; build done by hand in the PO's devcontainer |
| A-5 | the user's local patches are "own edits" that block a deploy | `deploy.sh check` | the PO keeps local fixes as patch files (`local-*.patch`); taken off and re-applied by hand |

## 2. Proposal
### 2.1 Base = the new X-Verse's pins (A-1)
- `config.yaml`: `base: manifest` (default for new installs) or `base: branch <name>` (old world).
- `manifest`: per repo, the base commit is the `version:` of `autoverse.actual.repos` (Studio / platform: their
  pinned commits from the handoff manifest). `tryout-create.sh` creates `nivi/<feature>` at that commit;
  `signal_catalog.py` reads at that commit; `phaseb.py` / `delivery.py` use the recorded fork point (0.25.14).
- A changed manifest (the user updated X-Verse) is reported at B14-deploy as "base moved", like today's s-core case.

### 2.2 Constitution rule 1b reworded (A-2) — **PO decision**
Give the new workspace the same single allowance rule 1 gives `~/autoverse`, nothing more:
> … The factory reads them and runs the `xdl` tool from them, and — **for deploy-to-test only — applies a release
> candidate as working-tree edits through `deploy.sh` (recorded in `APPLIED`, taken out with `deploy.sh undo`), only
> after the PO's go at B14-deploy, and only when the touched files carry no edits of the user's own** (else it stops
> and asks). It never commits, checks out, switches, stashes, resets or deletes there. …

Checkouts of factory branches and stashes in the user's trees stay forbidden (REQ-002's were one-off PO exceptions).

### 2.3 One deploy over the whole workspace (A-3)
- The delivery manifest gets a target per repo, relative to the workspace root: `autoverse/<repo>` for vehicle repos,
  `xverse-studio`, `xverse-platform` for vNext repos. `deploy.sh --target <workspace>` applies, checks and undoes all
  of them in one go; `rcdeploy.py` plans against the same map.

### 2.4 Recipes per workspace (A-4)
- `liverun.ecu_runtime.<ecu>.deploy` names the tree by path, never "the first container of image X": e.g. the S-CORE
  build runs in the devcontainer **whose mount is** `<workspace>/autoverse/vecu/s-core`, targets from the feature's
  delivery (no `//score/aeb` unless delivered). The run hint is "restart Studio / start the run in Studio", not
  `run_autoverse.py`.

### 2.5 The user's local patches (A-5)
- `config.yaml vnext.local_patches: [<workspace>/local-*.patch]`: `deploy.sh check` recognises a touched file whose
  only edit is a listed local patch, and offers at B14-deploy "take off local patch X for the run, re-apply after"
  (recorded; the undo re-applies it). Any other own edit still stops the deploy.

## 3. Acceptance
- A fresh machine with only the factory + the new X-Verse (no `~/autoverse`, no sdv branch) runs a request from triage
  to H2, including the B14 live run, with no conductor hand step and no PO exception.
- The PO's two-tree setup keeps working (`base: branch`) until the PO retires `~/autoverse`.
- Factory tests: base from manifest; deploy over two repo roots; rule-1b guard allows `deploy.sh apply/undo` only.

## 4. Cost
Scripts only (no tokens at run time). One constitution change (v1.12). Estimated 1 factory release.
