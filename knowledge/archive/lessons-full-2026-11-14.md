# 10 — Factory lessons (what went wrong, the rule it became)

Each lesson is enforced by code and a regression test (`tests/test_factory.py`); this file is the human-readable
index for the conductor, the architect and every reviewer of the factory. Add a row per new lesson.

| # | Date / request | What happened | Rule now (release) | Test |
|---|---|---|---|---|
| L-01 | 2026-11-12 REQ-002 XV-STUDIO | One untouched baseline run let a flaky upstream test file (`test_platform_owner`: 3/2/7 failures in 3 later baseline runs) count as "must pass"; builders 078/082 chased it for ~1.1 M tokens as "host load" and added an unproven workaround | **Verdict = delta to the untouched baseline run `limits.baseline_runs` (3) times** (PO rule): failing in any baseline run = may fail; everything else and new tests must pass; agents are told the list (0.24.0) | `T_Circles` C6/C7 |
| L-02 | same | A team repeated the same failure; nobody gathered evidence until the PO asked | **Circle detector**: same failures after two builder attempts → scripted evidence (the tests on the baseline commit) → PO question; never a third blind session. Foreign-only failures get one free rerun first (0.24.0) | `T_Circles` C1–C4 |
| L-03 | same | Baseline measured under a different load than the checks | Baseline and diagnosis runs take the **heavy test slot**, same harness settings as the checks (0.24.1) | `T_HeavySlot` |
| L-04 | 2026-11-12 REQ-002 | Studio timing tests failed while S-CORE Bazel / CodeQL used the cores (load 32–38) | **Heavy test slot**: `heavy: true` harnesses run their Phase B checks one at a time; Bazel jobs follow the CPU share; agents' quick checks never wait (0.23.23) | `T_HeavySlot` |
| L-05 | 2026-11-12 REQ-002 | Conductor switched Studio to 6 parallel workers on 7 CPUs after a 4-worker trial: changed two variables at once | Change one test-environment variable at a time, and only to a setting a trial proved; record it as a CONDUCTOR event | (process) |
| L-06 | 2026-11-12 REQ-002 SCORE-COM | The PO's own answer ("test writer fixes R1+R2") was overwritten by the next routing step and reached the builder | **PO note** goes to every session of the package until done; each option shows who runs next (0.23.21) | `T_Flows21` |
| L-07 | same | "Give 3 more rounds" granted 1 review; reopen overwrote review evidence | `more_reviews`: 3 more reviews, numbered on; reviews never overwritten (0.23.21/22) | `T_Flows21` F3 |
| L-08 | 2026-11-12 REQ-002 | Some run-level answers were never read ("Retry one more loop", "Skip" after a red demo) → the same question forever | Every answer is read by its step; a re-asked node drops its old answer (0.23.22) | `T_Flows22` |
| L-09 | 2026-11-12 REQ-002 | A non-reentrant lock froze Phase B for 40 min unnoticed | RLock + watchdog heartbeat + stack dump; the board shows "not responding" (0.23.18/19) | `T_Robust` |
| L-10 | 2026-11-12 REQ-002 | A crash of one team ended Phase B for all; the autonomous policy could override a PO "Stop" on a team question | Crashed team parked with Retry/Stop; `crew:*` questions never answered by the policy (0.23.21) | `T_Flows21` F1/F2 |
| L-11 | 2026-11-12 REQ-002 | A 30-min early integration build blocked board answers and free crew slots | Early integration runs beside the crews (0.23.22) | `T_Flows22` G2 |
| L-12 | 2026-11-13 REQ-002 XV-STUDIO | Three full baseline runs still missed 4 flaky tests that failed on the untouched code when their file ran alone | A flaky file needs targeted evidence: the circle / foreign-test diagnosis must repeat the failing tests on the baseline, not only one full run (backlog; conductor added the isolated-run evidence by hand) | (backlog) |
| L-13 | 2026-11-13 REQ-002 XV-STUDIO | Three code reviews (085-087) said "REJECT" in their summary but ended with status `done`; read as "no verdict", two extra review sessions | The verdict is read from the summary's first word or the review's `VERDICT:` line (0.24.2) | `T_Verdict` V1 |
| L-14 | 2026-11-13 REQ-002 XV-STUDIO | Builders 089/090 said "blocked: the fix is in `security/files.py`, outside the owned paths"; the red check skipped the owned-paths question, so the circle detector asked about more builder attempts and claimed the team's NEW tests "PASS on the baseline" (they do not exist there) | A path-blocked builder always gets the owned-paths question; the circle diagnosis runs only foreign tests on the baseline, names the team's own new tests and the blocked reason, and offers the paths option (0.24.2) | `T_Circles` C4/C8/C9 |
| L-15 | 2026-11-13 REQ-002 XV-STUDIO | Blocked on a non-owned file (`security/files.py`), Sonnet 092 edited it anyway (caught by the owned-path check); Opus 093 then reached the goal from owned code by replacing `projects.import_archive` / `projects.create` at runtime (a monkey-patch around another team's security module); the review approved it | Backlog: the reviewer flags runtime replacement of non-owned functions as a scope finding; an ownership block goes to the PO before the next tier | (backlog) |
| L-16 | 2026-11-13 REQ-002 | A restart drops undecided team questions; the crew re-runs its last builder session to ask again (one session + one heavy check per open question) | Backlog: keep an undecided crew question across a restart and park the crew on it | (backlog) |
| L-17 | 2026-11-13 REQ-002 B13 | With `studio_runs: ask` the autonomous policy still answered the Studio-run question once ("Run now") at night; the run failed in 1 s on setup, so the desktop was not used | The policy never answers `B13-studio` when `studio_runs: ask` (0.24.3) | `T_StudioAsk` S1 |
| L-18 | 2026-11-13 REQ-002 B13 | The system validator wrote Studio tests that need `PLATFORM_TREE`, a variable the factory never sets (it passes `TRYOUT_ROOT`, `OUT`, `STUDIO_RUN`); B13 failed on setup, the analyst found no product defect | Backlog: the factory states the full Studio-run environment (incl. the platform tree) in the validator brief and lints the scripts' variables before a run | (backlog) |
| L-19 | 2026-11-13 REQ-002 HPC | The SCORE-COM harness declared a QNX build (`qnx_build`) and a PVM bench (`container_tests`), but `harness.py` supports neither: they never ran, B11 was green on the Linux build. The first real QNX run (conductor, by hand) found F-Q1..F-Q5 (archive format, missing vsomeip libraries, LoLa `/tmp_discovery`, VMDK extent) — all known in the PO's own references | Guide 11 (the PO's QNX/S-CORE/CAPI/Pi knowledge) goes to every QNX package's knowledge pack (0.24.5). Backlog (P-002): a declared harness step that never ran is not proof; `qnx_build` / boot check run in B11 | `T_QnxGuide` Q1 |

## How to use
- **Conductor:** before changing a test environment or answering a stuck team, read L-01–L-05: evidence first
  (repeat runs, baseline comparison, scripts, no tokens), then one change at a time.
- **Harvest (B16):** a run's new lessons are proposed as new rows here; the PO approves them with H2.
- **L-20** (REQ-002, 2026-11-13): when the conductor fixes the harness/bench itself, the circle and foreign-test questions
  need a "check again now, no builder session" option (the `recheck_only` path exists; it is only offered after known red).
  Backlog; this time a short builder pass was used.
- **L-21** (REQ-002, 2026-11-13): a team the PO stopped ("Stop here") is started again by `phaseb.py start` after another package's reopen (XV-HPC builder 112). Stopped must stay stopped until the PO reopens it. Backlog.

- **L-22 (REQ-002, 2026-11-13):** the B13 Studio bench has no enrolled Autoverse installation, so Studio system
  tests of Autoverse cards always block (`PROVIDER_UNAVAILABLE`, `CAUSALITY_CONTRACT_UNSUPPORTED`; the reference card
  too) and land on `system-red` with cause `environment`. Until the bench can enrol a copy of the installation, B13
  should mark them "not run (bench)" by itself and send them to B14, instead of asking the PO twice.


- **L-23 (REQ-002, 2026-11-14):** two attended live runs of the HPC card failed after an all-green readiness page,
  each on a different start-path bug the builder's fakes hid: PR-004 (enrolment looked up through an env var nothing
  sets; tests injected the data root) and PR-005 (the card's own host-network `bridge-e2e` refused because the fake
  bridge had an IP). Since the B13 bench cannot run Studio tests (L-22), the PO's live run was the first real test, and
  each run stops at the first refusal, so it finds one bug at a time. Rule: (1) a builder test of a start path uses the
  real wiring (launcher data dir → provider → runner, real container shapes), not injected values; (2) before asking
  the PO for a live run, the conductor runs a dry pre-start check on the deployed X-Verse (the runner's own refusal
  checks with the earlier phases' containers up, no VM boot), with the PO's OK, and asks for the run only when it passes.

- **L-24 (REQ-002, 2026-11-14):** B14-health asked for the Linux `docker_setup-adas_score-1` to be running before the
  drive, but the HPC card *replaces* that container and refuses to start while it runs (SYS-07). The health check
  uses the old stack's ECU list, not the realization of the card under test. Backlog: B14-health reads the card's
  `replaces` list and expects those containers stopped; Studio cards go to the attended Studio run, not the stack drive.

- **L-25 (REQ-002, 2026-11-14, PR-007):** when a new realization *replaces* an existing ECU, list every role the old
  one played, including hidden host-side roles. The Linux `docker_setup-adas_score-1` was also the vsomeip routing
  host (`someipd`, `/tmp/vsomeip-0`) of `bridge-e2e` (a vsomeip proxy, `routing: someipd`, SD `224.0.0.1`); the bridge
  and the ECU never talked over the network. The QNX twin (unicast 172.31.42.20, SD `224.244.224.245`) left the bridge
  with no routing host: all phases ready, cruise never engaged. Rule: at A6 the plan names a package for each side of
  every replaced link (here the host-side SOME/IP peer), and the dry pre-start check (L-23) includes one round trip
  over that link (bridge offer seen by the ECU, ECU event reaching Zenoh).

- **L-26 (REQ-002, 2026-11-14):** `studio_preflight.py` found the enrolled HPC QNX image pointing at
  `~/xverse-tryout/hpc/vecu/hpc/build/qnx.ifs`, a file inside the factory try-out that the PR-007 rebuild of XV-HPC
  replaces: the card would refuse to start ("image digest changed since enrolment") after every rebuild. Rule: an
  enrolment pins a released artefact (deployed path, digest), never a try-out build folder.

## L-33 full story (REQ-002 v1.1 ITC round, 2026-11-16; active rows L-33..L-38 in guides/10-factory-lessons.md)
- **Run every SWE.5 ITC before H2**, even when the system level is green: 7 never-run ITCs found a real product defect
  (SWR-19: someipd kept offering after gatewayd ended), a latency budget miss (LoLa's one-time 50 ms first send) and
  three bench defects. A bench test that kills nothing passes nothing: check `pidin` formats (QNX `-f pan` puts the
  priority first; use `-f an`) and assert that the kill really happened.
- **A reopen whose new tests only fail on a live bench skips the builder** (they are green offline): reopen at
  `--phase build` with the code task in the feedback, or the package is "done" with no fix.
- **Test writers may not touch BUILD files or source**: a test that needs a new Bazel target or code moved for
  testability loops (3 rounds, then a question with only "more rounds / stop"). Send that part to the builder first.
- **Easing a timing SWR must keep the parent budget closed**: check the SWE.2 split (app + COM in + COM out) and
  re-split inside the same package when one share grows (CR-007: 60 + 10 + 30 = 100 ms).
- **Live evidence must carry the current RC**: any commit after the deploy (even a host-only test file) makes the
  live run stale; deploy the final RC, then drive. Every RC redeploy also needs Studio stop -> retire-all -> start.
- **Check a failing inspection test before changing the product**: SYS-T-03 flagged any `qnx*/` folder; narrowing
  it (PO decision) needed a guard so nothing real slips through (text-only, no licence content, binary detection with
  `grep -a`).
- The interactive shell's `grep` may be a wrapper (ugrep): verify patterns with `/usr/bin/grep`, as scripts use it.
