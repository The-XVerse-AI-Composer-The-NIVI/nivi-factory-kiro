---
name: test-design
description: "Test-design rules for NIVI Factory test writers on every stack (v0.13: only the test writer gets it in its brief; §4 is for reviewers on demand). Tests are frozen for the builder once committed, so a wrong test blocks every later build attempt."
sources: "REQ-001 (AEB) Phase B events and team lessons, 2026-11-02..09 (18 builder sessions blocked; most by defects in frozen tests). Checked 2026-11-09."
---

# Test design (NIVI Factory skill, v0.13)

**Why this matters:** your tests are frozen once committed. The builder may not edit them, so every defect in them costs the
builder an attempt and sends the package back to you. On AEB, most blocked builder sessions came from these cases:
boundaries that contradict each other, test helpers that fail static analysis, a missing assertion found only in code
review, and expectations that hard-code today's config.

## 1. Before you commit: the frozen-test checklist
- **Boundaries:** for every threshold in the SWR, state *inclusive or exclusive* in a comment, test both sides
  (`== limit` and `limit ± 1 unit`), and check that no other test in the package assumes the opposite. (AEB UT-43 rejected a
  sample at exactly 40 ms while UT-44 accepted it: neither code could pass.)
- **Fails for the right reason:** run the harness on the skeleton. Every new test must fail on an *assertion* (not on a
  compile, link, import or fixture error), and every existing test must still pass.
- **Complete:** each SWR verification criterion has an assertion. Reviewers reject a missing one, and only you can add it.
- **No hard-coded current state:** derive expectations from the TRS / contract (IDs, majors, keys, ranges), not from
  the config as it is today. A check like "major is 1 only for service 3000" breaks the moment the contract adds 3003.
- **Static-analysis clean:** test code goes through the same analysis as production code (cppcheck, clang-tidy). C++
  headers are `.hpp` (cppcheck reads `.h` as C), no `printf` (use streams), mark necessary escapes with `NOLINT(<check>)`
  plus a reason.
- **Deterministic:** no real sleeps, wall clocks, network or load-sensitive timing. Inject a fake clock or dispatcher.
  If a real-time bound must be measured, give it margin, tag the target `exclusive`, and say in a comment why it is load-sensitive.
- **Names map to requirements:** each test name carries the test ID and SWR (e.g. `UT_43_SWR_53_min_sample_gap`), and
  the names in `tests.yaml` match the junit names exactly. pytest: no `parametrize` for SWR tests (names become
  `name[id]`); if you must use it, ids are `[A-Za-z0-9_]`.

## 2. Levels and where tests run
- **Unit (SWE.4):** runs in `harness.py check` with `--network none`. Fakes, not mocks; one behaviour per test.
- **Integration (SWE.5) / ITC scripts:** run only on the B13 system bench (compose, env `OUT`, `COMPOSE`, `PROJECT`). They
  are not part of ctest or pytest unit runs. Make them fail clearly when `COMPOSE` is unset, and parse logs with anchored
  regexes (match the whole ID, e.g. `\b0x0BB8\b`, never a bare substring).
- **Bench tools:** any tool a test needs (tcpdump, bash ≥ 5, pygame) must be in the harness or bench image. Name it in your
  handoff, because the builder cannot change the Dockerfile.

## 3. Working inside the guard
- One command per Bash call: no loops, shell variables, `&&` chains or heredocs. Use the `Edit` / `Write` tools for files.
- To restore earlier work after a branch reset, run `git show <rev>:<path>`, one file per call. `git checkout <rev> -- path`
  needs approval.
- Never run pytest, ctest, bazel or docker directly; use only the `HARNESS` command from your brief.

## 4. For code reviewers and test analysts
- A finding in a frozen test path goes to the **test writer**, not the builder. Say so in the finding, so the round is
  not spent on a builder that can only answer "blocked".
- Before you return a test failure as a code defect, check the test against the TRS boundary (§1) and other tests in the package.
