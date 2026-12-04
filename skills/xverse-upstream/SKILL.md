---
name: xverse-upstream
description: Rules for NIVI Factory work packages of the teams XV-STUDIO (Studio providers and realizations) and XV-PLATFORM (XDL, Maestro, X-COM library, Argus) on the X-Verse vNext repositories xverse-studio and xverse-platform. Their own engineering rules (AGENTS.md, Spec Kit, ADRs, evidence) bind every change, otherwise the maintainers cannot accept it.
sources: xverse-studio c8e05dd AGENTS.md, .specify/memory/constitution.md, docs/architecture ADR-0033/0041/0048; xverse-platform main AGENTS.md, ADR-0016/0018/0019/0020. Checked 2026-11-10.
---

# Contributing to xverse-studio / xverse-platform (NIVI Factory skill, v0.20)

The factory works on a local `nivi/<feature>…` branch in a try-out worktree (never pushed, constitution rule 1/1b).
What you write there must also satisfy the target repository's own rules: read its `AGENTS.md` first
(`git -C <clone> show HEAD:AGENTS.md`). These are the rules that matter most:

## 1. Plan before code (Spec Kit in the repository)
- Studio: the active feature is `specs/001-industry-agnostic-studio` (`SPECIFY_FEATURE_DIRECTORY` set to it). Do not
  regenerate its requirements, task IDs, contracts or decisions; extend them through an amendment and update
  `tasks.md` and `traceability.json` together.
- A decision with alternatives is an ADR (`docs/architecture/ADR-<next>-<slug>.md`, Studio; `docs/adr/`, platform),
  short, with status and the evidence that would close it.
- Cross-repository changes are separate work under each repository's rules: a Studio package never edits the platform.

## 2. Architecture rules (both repositories)
- XDL validation and compilation are authoritative. Preserve identities, unknown payloads and semantic digests.
  Unsupported semantics block execution instead of being approximated.
- Keep role, realization and placement separate. Industry semantics go into profiles or blueprints. Providers
  implement integration. No industry dispatch in shared editor or runtime-control code.
- Maestro owns lifecycle, Argus evidence stays immutable, and X-COM communication is distinct from physical coupling.
- Never import a private entry point or invent a public API to make a demo pass. If integration is blocked, keep
  the offline work and record the exact prerequisite (today: platform `12615d4`, `xdl_bridge.py doctor`).
- Providers own processes: exact container IDs and owned PIDs, never kill by name or port; unknown resources are reported.
- Capabilities are enforced in the backend (button visibility is not enough). Never run commands that come from
  imported projects, profile metadata or logs.

## 3. A new realization of an existing element (the usual XV-STUDIO package)
Example: `score` on QNX Hypervisor next to the Linux container.
1. XDL first: a new Deployment from `xdl_bridge.py deployment` (skill `xdl-studio` §4), validated, with the artifact digest.
2. Provider: extend the enrollment in `providers/autoverse/installation.py` (pinned identity of the new target:
   image or VM artifact, required files) and the start and stop in `worker.py` by role. Keep the Linux realization
   working (two realizations, selected by the Deployment). For a VM in QEMU, the path that matches the existing
   provider is a runner container that boots the VM: `docker start <exact id>` + readiness + released cleanup.
3. Tests in the repository's style: a contract test for enrollment refusal (missing or changed artifact) and for
   cleanup. A live claim needs the complete Autoverse demo run (the repository's rule), so until Studio runs here
   the package ends at "offline verified".

## 4. Evidence and honesty
- Keep commands, versions, the candidate commit, the environment, outcomes and limitations. A mock, skip, screenshot
  or document alone does not satisfy a live acceptance case.
- Mark a task complete only with evidence. Use XDL `maturity: prototype` unless evidence verifies the claim.
- No machine-specific paths or credentials in committed files or exports.
- Studio targets native Linux and Windows: no Bash, WSL or container as an implicit application requirement
  (provider support is OS-specific and is declared).
