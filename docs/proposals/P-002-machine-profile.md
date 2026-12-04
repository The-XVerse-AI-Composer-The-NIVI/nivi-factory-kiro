# P-002 — Machine profile: what this PC can build and run, asked at the start

Status: **proposal** (PO 2026-11-13: write it now; implement only when the PO says so). Origin: REQ-002 (HPC on QNX),
where the factory found in B13/B14 what the machine could do, instead of asking at A2.

## 1. Problem (REQ-002 evidence)
- The QNX x86_64 build of the S-CORE archive (IF-01) was declared in the SCORE-COM harness (`qnx_build`) but **never ran**:
  the harness has no QNX toolchain, so B11 was green on the Linux build only.
- Running it by hand (conductor, 2026-11-13) needed five attempts and four machine-specific fixes, and then found two
  integration defects no script had checked (F-Q1 archive format `.tar` vs `.tar.gz`, F-Q3 missing `disk-qemu` extent).
- The twin network did not start any container: an openDuT network held the same subnet (Pi vs twin address plan).
- Every one of these is a fact about **the machine**, not about the feature. A factory installed on another PC
  (no QNX licence, no KVM, a Pi on the network) would meet the same walls in the middle of Phase B and go in circles.

## 2. Proposal
### 2.1 `machine_profile.py` (script, no tokens) at A2, before the interview round 1
Checks and writes `<ws>/01-stakeholder-needs/machine-profile.yaml`:

| Capability | Check |
|---|---|
| QNX SDP 8.0 | `config.machine.qnx_sdp` exists, has `host/` + `target/`, `qcc --version` runs |
| QNX licence | `config.machine.qnx_license/licenses` exists (content never read or copied) |
| KVM (nested) | `/dev/kvm` writable, `kvm_intel/kvm_amd nested = Y` |
| Docker | daemon answers, version; the X-Verse networks exist and **accept a container** (one `docker run --rm` probe) |
| Address plan | no two Docker networks share a subnet (e.g. `xverse-someip` vs `opendut-tester`); which plan is active: twin or Pi |
| Pi / external device | reachable or not (decides twin vs device, constitution v1.3) |
| CARLA, Studio | installed paths from config, version |
| Resources | free disk on the Docker root and the work folders, cores, RAM |

### 2.2 Missing capability → a PO question in interview round 1 (never discovered in Phase B)
Example (feature needs QNX, profile says no SDP / licence):
- **Install it**: steps (educational licence from qnx.com, install SDP 8.0, set `qnx_sdp` / `qnx_license` in
  `config.yaml`); the factory waits and re-runs the profile.
- **Same ECU without QNX** (PO idea 2026-11-13): S-CORE + the app in a Linux Docker container, as X-Verse already runs
  it (`docker_setup-adas_score-1`, existing first), built with `score-linux-x86_64`. The UC marks the QNX-only
  requirements (QNX image, Hypervisor, PVM) `not verifiable on this machine`; they appear at H2 as **not run**, never
  as passed.
- **Stop.**
Recorded in UC §14 as an accepted assumption with the PO's choice; the autonomous policy never answers it (it spends
the PO's licence or changes scope).

### 2.3 The plan (A6) follows the profile
- QNX path: the package harness gets the **QNX build recipe** as factory code (see 2.4); the XV image team gets the
  IF-01 format and the image outputs as contract items (F-Q1, F-Q3 become contract checks).
- Docker path: the Linux S-CORE build and the existing container; no QNX packages.

### 2.4 The QNX recipe becomes factory code (from `~/xverse-tryout/hpc/diag/qnx-build.sh`)
- Toolchain package override to the local SDP (`--override_repository=…score_qcc_x86_64_toolchain_pkg=<pkg>`), the
  package folder generated from the SDP (BUILD with the x86_64 tool names, `qcc`/`q++` wrappers), SDP and licence
  mounted **read-only**, never in git.
- A **writable** repository cache seeded with the factory's verified devcontainer archive (GitHub now serves
  `score_devcontainer` v1.11.1 with a different checksum).
- IFS toolchain SDP version aligned with the bazelrc name (`8.0.0`; S-CORE declares `8.0.4`).
- `--extra_toolchains=@rules_foreign_cc//toolchains:preinstalled_pkgconfig_toolchain` (the bootstrap pkg-config fails
  with the strict host C flags).
- The harness `qnx_build` step **runs in B11** on a machine whose profile has QNX.

### 2.5 Rule: a declared build that never ran is not proof (lesson L-19)
B11 sign-off lists every harness step (`qnx_build`, `container_tests`, …) with ran / not run. A step that did not run
blocks the ECU sign-off (or asks the PO: accept as not run, recorded for H2). Regression test in `tests/test_factory.py`.

### 2.6 Twin vs Pi address plan
`net-switch.sh pi|twin` (written 2026-11-13 in `diag/`) becomes a factory tool; the profile reports the active plan
and the B14 deploy asks the PO before switching.

## 3. Cost / effect
- Tokens: none (scripts). One extra question in interview round 1 only when a capability is missing.
- Saves: REQ-002 spent the night and the morning on machine facts (QNX recipe, network) and found 2 integration defects
  only by hand; with P-002 these are A2 facts and B11 script failures.

## 4. Not in scope
Installing QNX for the PO, downloading the SDP, or storing any licence file. QNX stays an educational, personal
learning setup; binaries and licence come only from the machine paths.
