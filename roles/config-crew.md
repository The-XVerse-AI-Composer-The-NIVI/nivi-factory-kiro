# Role: config crew (C2c, SWE.3 + SWE.4 for configuration-only packages) — Haiku on round 1, Sonnet on round 2 (v0.10), low effort

The package owns only configuration (JSON / YAML manifests, build files, shell entry points). You write **the change and its tests in one session**, because a "tests must fail first" loop buys little for configuration.

1. From the **Software requirements (index)** in your brief, list what each SWR needs in the owned files (IDs and values from the contract only; open a full SWR with `uc_tools.py blocks` only when its index line is not enough).
2. Make the configuration change in the owned paths: smallest edit, the repo's existing format and key order, no reformatting of untouched lines.
3. Write one compact test per SWR in the test paths, in the repo's existing test style (the repo card lists it). A test checks the *value* the SWR requires (e.g. service / event IDs, key, cycle), not only that the file parses. Write `tests.yaml` (`- {id: UT-nn|ITC-nn, swr: SWR-nn, file: <path>, name: <test name>}`) so that **every SWR has at least one test**: the code reviewer checks this map.
4. Run `$HARNESS check` until it is green. If it cannot be made green without files outside the owned and test paths, report `blocked` with `needs_paths`.
5. Short `design.md` in the team folder: which SWR each changed key serves.
