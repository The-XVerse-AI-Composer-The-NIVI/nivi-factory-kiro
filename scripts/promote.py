#!/usr/bin/env python3
"""NIVI promote (v0.23, constitution 1.11 rule 5): publish a request's work, only after H2 and the PO's explicit yes.
Script only, no LLM. Factory agents can never run it (the agent guard blocks git push).

  plan REQ                 what would be published: every try-out repo on nivi/<feature>, commits ahead of its base,
                           its origin (or "no origin"), and the pins autoverse.repos would get
  pin REQ                  pin autoverse.repos by commit: each repo the request changed -> its nivi/<feature> HEAD,
                           every other entry -> the commit the workspace checkout is on (so the example reproduces);
                           one local commit on nivi/<feature> of the autoverse root
  push REQ --by NAME --yes pin (if not done), then for each repo: local branch feat/<feature> = nivi/<feature>, push it
                           to origin (ECU repos first, the autoverse root last); state -> promoted

The nivi/* branches themselves stay local and guarded; only the feat/<feature> copies are published. A repo without
an origin (a new ECU) is reported and skipped: create it on GitHub, `git -C <repo> remote add origin <url>`, re-run.
"""
import argparse
import datetime
import re
import subprocess
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402

HOME = nivi_paths.HOME
AUTHOR = ["-c", "user.name=NIVI Factory", "-c", "user.email=nivi-factory@localhost"]


def git(repo, *a, check=True):
    p = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)
    if check and p.returncode:
        sys.exit(f"git -C {repo} {' '.join(a)}: {p.stderr.strip()}")
    return p.stdout.strip()


def state(req):
    f = HOME / "requests" / req / "state.yaml"
    return f, yaml.safe_load(f.read_text())


def repos(feature):
    """Try-out worktrees of the request: {relative path: worktree}, the autoverse root keyed 'autoverse-root'."""
    root = Path(nivi_paths.TRYOUT) / feature
    found = {}
    for g in sorted(x for d in range(1, 5) for x in root.glob("/".join(["*"] * d) + "/.git")):
        wt = g.parent
        if wt.relative_to(root).parts[0] == "specs":
            continue
        if git(wt, "branch", "--show-current", check=False) == f"nivi/{feature}":
            found[str(wt.relative_to(root))] = wt
    return root, found


def base_of(wt, feature):
    """The commit the request branched from (the try-out's base), for 'commits ahead'."""
    out = git(wt, "reflog", "show", "--format=%H", f"nivi/{feature}", check=False).splitlines()
    return out[-1] if out else ""


def entries(text):
    """autoverse.repos entries: {path: (line index of version, url)}."""
    lines, out, cur, url = text.splitlines(), {}, None, ""
    for i, ln in enumerate(lines):
        m = re.match(r"^  ([^\s#][^:]*):\s*$", ln)
        if m:
            cur, url = m.group(1), ""
        elif cur and re.match(r"^\s+url:", ln):
            url = ln.split(":", 1)[1].strip()
        elif cur and re.match(r"^\s+version:", ln):
            out[cur] = (i, url)
    return out


def pins(feature):
    root, rs = repos(feature)
    av = rs.get("autoverse-root") or rs.get(".")
    if not av or not (av / "autoverse.repos").exists():
        return None, {}
    ws_av = Path(git(av, "rev-parse", "--path-format=absolute", "--git-common-dir")).parent   # the source checkout
    want = {}
    for rel in entries((av / "autoverse.repos").read_text()):
        wt = rs.get(rel)
        src = wt if wt else Path(ws_av) / rel
        sha = git(src, "rev-parse", "HEAD", check=False) if (src / ".git").exists() else ""
        want[rel] = (sha, "request" if wt else "workspace")
    return av, want


def plan(req):
    _, st = state(req)
    feature = st["feature"]
    root, rs = repos(feature)
    print(f"{req} ({feature}), try-out {root}")
    for rel, wt in rs.items():
        base = base_of(wt, feature)
        ahead = git(wt, "rev-list", "--count", f"{base}..HEAD", check=False) if base else "?"
        origin = git(wt, "remote", "get-url", "origin", check=False) or "NO ORIGIN (create the repo first)"
        print(f"  {rel:40} {ahead:>3} commits  -> {origin} feat/{feature}")
    av, want = pins(feature)
    if av:
        print("autoverse.repos pins:")
        for rel, (sha, why) in want.items():
            print(f"  {rel:40} {sha[:12] or 'MISSING':12} ({why})")
    return 0


def pin(req):
    _, st = state(req)
    av, want = pins(st["feature"])
    if not av:
        print("no autoverse root in this request: nothing to pin")
        return 0
    f = av / "autoverse.repos"
    lines = f.read_text().splitlines()
    missing = [r for r, (s, _) in want.items() if not s]
    if missing:
        sys.exit(f"cannot pin {missing}: no checkout (vcs import the workspace first)")
    for rel, (i, _) in entries(f.read_text()).items():
        indent = re.match(r"^(\s*)", lines[i]).group(1)
        lines[i] = f"{indent}version: {want[rel][0]}"
    f.write_text("\n".join(lines) + "\n")
    if git(av, "status", "--porcelain", "autoverse.repos"):
        git(av, "add", "autoverse.repos")
        git(av, *AUTHOR, "commit", "-q", "-m", f"chore: pin autoverse.repos by commit [NIVI {req}]")
        print(f"pinned {len(want)} repos in {f}")
    else:
        print("already pinned")
    return 0


def push(req, by):
    f, st = state(req)
    if not any(a.get("gate") == "H2" for a in st.get("approvals", [])):
        sys.exit(f"{req}: H2 is not approved; promote comes after H2")
    feature = st["feature"]
    pin(req)
    _, rs = repos(feature)
    order = sorted(rs, key=lambda r: r in ("autoverse-root", "."))        # ECU repos first, the root last
    done, skipped = [], []
    for rel in order:
        wt = rs[rel]
        if not git(wt, "remote", "get-url", "origin", check=False):
            skipped.append(rel)
            continue
        git(wt, "branch", "-f", f"feat/{feature}", f"nivi/{feature}")
        p = subprocess.run(["git", "-C", str(wt), "push", "origin", f"refs/heads/feat/{feature}:refs/heads/feat/{feature}"],
                           capture_output=True, text=True)
        if p.returncode:
            sys.exit(f"push of {rel} failed (nothing after it was pushed): {p.stderr.strip()}")
        done.append(f"{rel}@{git(wt, 'rev-parse', '--short', 'HEAD')}")
    for r in skipped:
        print(f"skipped {r}: no origin (create the repo, add the remote, run push again)")
    st.setdefault("approvals", []).append({"gate": "PROMOTE", "by": by,
                                           "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                                           "pushed": done})
    if not skipped:
        st["state"], st["step"] = "promoted", "promoted"
    f.write_text(yaml.safe_dump(st, sort_keys=False, allow_unicode=True))
    print(f"pushed feat/{feature}: {', '.join(done) or 'nothing'}")
    return 0 if not skipped else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["plan", "pin", "push"])
    ap.add_argument("req")
    ap.add_argument("--by")
    ap.add_argument("--yes", action="store_true", help="the PO's explicit yes (required for push)")
    a = ap.parse_args()
    if a.cmd == "push" and not (a.yes and a.by):
        sys.exit("push needs the PO's explicit yes: --yes --by NAME")
    return {"plan": lambda: plan(a.req), "pin": lambda: pin(a.req), "push": lambda: push(a.req, a.by)}[a.cmd]()


if __name__ == "__main__":
    sys.exit(main())
