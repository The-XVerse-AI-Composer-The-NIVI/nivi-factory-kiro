#!/usr/bin/env python3
"""NIVI fast lane gate (v0.7, design §21.6): may a CHANGE or PROBLEM skip the system level (UC edit, A5/A7, H1)?

  fastlane.py check REQ [--cr changes/CR-nnn.md] [--since <commit of the Phase B state before the CR>]
  (default --since: the newer of the latest `[phase-b-state]` commit (phaseb.py, every human node, reopen, ERROR,
  H2) and the latest BL-RC tag)

Deterministic, no LLM. It compares the spec workspace with its latest baseline tag (BL-RC-* or BL-REQ-*) and passes
only when:
  1. the UC is unchanged (no system-visible behaviour, signal, route or §13 test changes);
  2. the architecture is unchanged (packages.yaml, interface-contract.yaml, 03-system-architecture/);
  3. the TRS changes belong to exactly one ECU × team package, and that TRS lints clean;
  4. that package was already built by Phase B (phase done).
On PASS it prints the package key and the reopen command. Exit 0 = fast lane allowed, 1 = use the full CHANGE flow.
"""
import argparse
import subprocess
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uc_tools  # noqa: E402
import nivi_paths  # noqa: E402  (v0.27.1: the single run.lock check)

HOME = Path(__file__).resolve().parents[1]
ARCH = ("10-teams/packages.yaml", "10-teams/interface-contract.yaml", "03-system-architecture/")


def git(repo, *a, rc=False):
    p = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)
    return p.returncode if rc else p.stdout.strip()


def base_since(repo):
    """v0.27.1: the default --since = the NEWER of the latest `[phase-b-state]` commit and the latest BL-RC tag (an H2
    after the last Phase B stop is the newer approved state); None when neither exists."""
    state = git(repo, "log", "-1", "--format=%H", "--fixed-strings", "--grep", "[phase-b-state]") or None
    rc = git(repo, "describe", "--tags", "--abbrev=0", "--match", "BL-RC-*")
    rc = git(repo, "rev-list", "-n", "1", rc) if rc else None
    if not (state and rc):
        return state or rc
    if subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", state, rc], capture_output=True).returncode == 0:
        return rc
    if subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", rc, state], capture_output=True).returncode == 0:
        return state
    ts = {x: int(git(repo, "log", "-1", "--format=%ct", x) or 0) for x in (state, rc)}
    return rc if ts[rc] > ts[state] else state


def cr_range(repo, rel, cr, crc, diff):
    """The files the committed CR `cr` (added by commit `crc`) is judged on: `crc^` .. (the commit before the next
    commit that adds another `CR-*.md` in the CR's folder) or `crc^` .. working tree + untracked when there is none.
    None when `crc` is a `[phase-b-state]` commit (the caller keeps its --since delta)."""
    if "[phase-b-state]" in git(repo, "log", "-1", "--format=%B", crc):
        return None
    folder = (rel / cr).parent
    nxt = None
    out = git(repo, "log", "--reverse", "--ancestry-path", "--diff-filter=A", "--format=@%H", "--name-only",
              f"{crc}..HEAD", "--", str(folder))
    cur = None
    for ln in out.splitlines():
        if ln.startswith("@"):
            cur = ln[1:]
        elif ln and cur and Path(ln).name.startswith("CR-") and ln.endswith(".md") and Path(ln) != rel / cr:
            nxt = cur
            break
    if nxt is None:
        return diff(f"{crc}^")
    return {str(Path(c).relative_to(rel)) for c in
            git(repo, "diff", "--name-only", f"{crc}^", f"{nxt}^", "--", str(rel)).splitlines() if c}


def check(req, cr, since=None):
    rs = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text()) or {}
    ws = Path(rs.get("workspace") or "/nonexistent")
    repo = Path(git(ws, "rev-parse", "--show-toplevel") or ws)
    tag = git(repo, "describe", "--tags", "--abbrev=0", "--match", "BL-*")
    if not tag:
        return [f"no baseline tag (BL-*) in {repo}: the feature was never approved, use the full flow"], None
    rel = ws.relative_to(repo)

    def diff(ref):
        ch = set(git(repo, "diff", "--name-only", ref, "--", str(rel)).splitlines())
        ch |= set(git(repo, "ls-files", "--others", "--exclude-standard", "--", str(rel)).splitlines())
        return {str(Path(c).relative_to(rel)) for c in ch if c}
    # v0.16: the UC is always compared with the approved baseline; architecture and TRS with --since (the committed
    # Phase B state before the CR) when given, so Phase B's own SWE.2 / SWE.1 output after H1 is not counted as the CR
    # v0.27 (P-004): without --since, the latest committed Phase B spec state (phaseb.py commits it at every human
    # node and reopen, marked [phase-b-state]); REQ-002 CR-002 compared with H1 counted all 5 packages' TRSs
    explicit = since is not None
    since = since or base_since(repo)
    uc_changed = diff(tag)
    changed = diff(since) if since else uc_changed
    # v0.28 (P-005, REQ-002 PR-008): two fast-lane CRs from one problem, each committed with its own TRS (CR-003
    # XV-STUDIO, CR-004 SCORE-COM). Once a CR is committed, judge exactly the commit that added it, so the other CR's
    # commit is not counted as a change across teams. Only when that commit is newer than the Phase B state.
    # P-005 review: the CR's own RANGE, not only its commit: from the parent of the CR commit up to the next commit that
    # adds another CR file (else up to the working tree + untracked), so a later architecture change or a second
    # team's TRS still fails. A CR committed inside a [phase-b-state] commit keeps the --since path.
    crc = git(repo, "log", "--diff-filter=A", "--format=%H", "-1", "--", str(rel / cr)) if cr else ""
    if crc and not explicit and (not since or git(repo, "merge-base", "--is-ancestor", since, crc, rc=True) == 0):
        own = cr_range(repo, rel, cr, crc, diff)
        if own is not None:
            changed = own
    why = []
    uc = [c for c in uc_changed if c.startswith("UC-") and c.endswith(".md")]
    if uc:
        why.append(f"the UC changed since {tag} ({', '.join(uc)}): system-level change, use the full CHANGE flow")
    arch = sorted(c for c in changed if c.startswith(ARCH))
    if arch:
        why.append(f"the software architecture changed ({', '.join(arch)}): use the full flow")
    pk = (yaml.safe_load((ws / "10-teams/packages.yaml").read_text()) or {}).get("packages") or []
    by_trs = {p["trs"]: p for p in pk if p.get("trs")}
    trs = sorted(c for c in changed if c.startswith("10-teams/") and Path(c).name.startswith("TRS-"))
    unknown = [t for t in trs if t not in by_trs]
    if unknown:
        why.append(f"TRS file(s) not owned by any package: {', '.join(unknown)}")
    owners = {by_trs[t]["key"] for t in trs if t in by_trs}
    if not owners:
        why.append("no TRS changed yet: write the changed or new SWRs into the team's TRS first")
    elif len(owners) > 1:
        why.append(f"the change touches {len(owners)} team packages ({', '.join(sorted(owners))}): "
                   "a change across teams is a system-level change, use the full flow")
    key = next(iter(owners)) if len(owners) == 1 else None
    if key:
        p = next(x for x in pk if x["key"] == key)
        res = uc_tools.lint(uc_tools.parse(ws / p["trs"]))
        errs = [m for _, findings in res for sev, _r, m in findings if sev == "error"]
        if errs:
            why.append(f"{p['trs']}: {len(errs)} lint error(s); run `uc_tools.py lint {ws / p['trs']}`")
        stp = ws / ".phaseb" / "state.yaml"
        st = (yaml.safe_load(stp.read_text()) or {}) if stp.exists() else {}
        ps = (st.get("packages") or {}).get(key) or {}
        phase = ps.get("phase")
        if phase != "done" and not ps.get("head"):     # v0.27: a reopened package was built before (head kept)
            why.append(f"package {key} is not built yet (phase {phase or 'none'}): it gets the change in its normal crew")
        if nivi_paths.lock_alive(ws / ".phaseb" / "run.lock"):     # v0.27.1 (audit #16)
            why.append("Phase B is running for this request: wait until it stops")
    if cr and not (ws / cr).exists():
        why.append(f"{cr} does not exist in {ws}")
    return why, key


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("check")
    p.add_argument("req")
    p.add_argument("--cr", help="the CR or PR file, relative to the workspace")
    p.add_argument("--since", help="git ref of the committed Phase B state before the CR (architecture/TRS delta); "
                                   "the UC is always checked against the BL-* baseline")
    a = ap.parse_args()
    why, key = check(a.req, a.cr, a.since)
    if why:
        print("FAST LANE NO:\n" + "\n".join(f"- {w}" for w in why))
        sys.exit(1)
    fb = a.cr or "changes/CR-nnn.md"
    print(f"FAST LANE OK: one team package, UC and architecture unchanged.\npackage: {key}\n"
          f"next: phaseb.py reopen {a.req} --package {key} --phase tests --feedback {fb} && phaseb.py start {a.req}")


if __name__ == "__main__":
    main()
