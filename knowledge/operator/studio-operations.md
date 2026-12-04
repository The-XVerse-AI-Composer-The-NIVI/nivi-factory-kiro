---
id: operator-studio-operations
title: "Operating the PO's X-Verse Studio during a live run (conductor only)"
audience: conductor / operator — NOT in team knowledge packs
source: split from guides/09 §7a (2026-11-14, context budget)
---
# Operating the PO's Studio during a live run (conductor only)

Teams never read this file. The executable form of these checks is `scripts/studio_preflight.py` (run it before
asking the PO for any live run, L-23/L-25/PR-006); this text explains what it checks and how to recover.

## Rules (REQ-002, 2026-11-13/14)

- **Every Studio restart after a platform run is fenced** (REQ-002, 23:00 run ended `failed` with cleanup complete, still
  fenced after the restart): the marker lists the previous process's runs, and each must be retired once (below).
  Keep Studio running across runs; restart it only when needed, and plan a retirement after each restart.
- **Stop a run in Studio before stopping Studio.** If Studio stops while a platform run is registered, the run's
  owner is lost. The next Studio fences the provider: every project shows readiness `blocked` with
  `AUTOVERSE_PLATFORM_OWNER_RECOVERY_REQUIRED` ("The original Maestro owner is unavailable").
  The fence is `<data-dir>/platform-runtime/autoverse/.studio-owner.json` (it lists `runIds`).
- **Recovery (Studio's own host script; needs Studio stopped, it takes Studio's root lock):**
  ```
  source <ws>/env.sh        # REQUIRED: same PATH as start-studio.sh (pinned python/uv/zenohd are in the binding)
  cd <ws>/xverse-studio
  uv run python scripts/recover_platform_registration.py --data-dir <ws>/private/studio-data \
    --autoverse-root <ws>/autoverse --autoverse-native-bridge <ws>/private/native-bridge-release \
    --run-id <run id from .studio-owner.json>                       # read-only inspection: eligible?
  ... same ... --retire --approval-reference "PO <date> <why>"      # only after the PO's go
  ```
  The retirement writes `<run>.<binding>.retired.json`; it keeps the old claims and evidence, and deletes nothing.
  Status `verified` = done. **A receipt made without `env.sh` has another binding digest (file name) and Studio never
  finds it** (REQ-002: `ba30ced…` without vs `0b1a5cc…` with env.sh); Studio's guide: `docs/user/platform-recovery.md`. Log it in `patches/<feature>/APPLIED` and in events.log.
- **Every deploy that changes Studio code invalidates all earlier retirement receipts** (the binding includes the
  installation identity). After a deploy, with Studio stopped, re-inspect *every* `*.claim.json` run and re-retire it,
  then check activation, not only the fence: every `root_claims` entry must be `verified` (REQ-002 PR-006: readiness was
  green, start refused with `MPX-ORIGINAL-OWNERSHIP-UNAVAILABLE`).
- **A run refused before its claim fences Studio for good** (it lists the run in `.studio-owner.json`, the run is not
  retirable). Workaround with the PO's go: archive the marker unchanged as `.studio-owner-<sha256>.json` (what Studio
  does itself after accepting receipts). Gap reported as PR-006.
- **Then restart Studio once more and press "Recheck readiness" (never reuse an old snapshot).** Studio
  recognises the receipt only at the start of a new process (it then writes `.studio-owner-<digest>.json`), and only
  when the binding matches (see `env.sh` above). Check without the UI, under `env.sh` too
  (read-only apart from that history file): build `PlatformProvider(enroll_platform(...))` and call
  `verify_installation()`; expect `fenced = False`.
- **The factory's B13 Studio bench cannot run Autoverse cards:** its own data folder has no enrolled installation, so
  preflight gives `PROVIDER_UNAVAILABLE` plus `CAUSALITY_CONTRACT_UNSUPPORTED` (the reference card too). Such
  system tests are "not run" at B13 and run live in the PO's enrolled Studio at B14 (backlog L-22).

