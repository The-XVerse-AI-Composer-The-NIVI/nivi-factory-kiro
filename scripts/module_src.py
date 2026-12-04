#!/usr/bin/env python3
"""NIVI Factory v0.20.5: the S-CORE module sources a team's crew may read, pinned by the repo itself.

A platform team's modules (config.yaml team_modules) are found in the repo's MODULE.bazel; a module with a
`git_override` (commit + remote) is fetched once, read-only, to cache/modules/<module>@<sha12>. The crews get the folder
plus the module's own working examples (team_modules.<team>.examples), the cheapest correct reference (A/B 2026-11-11:
crews that copied score/mw/com/example used 1.2 M context against 2.7 M with a prose skill, at the same quality).

  show  <clone> <team>          the team's modules in this clone: pin, local folder, examples (fetches what is missing)
  uses  <repo> <rev> <team>     exit 0 if the repo at rev depends on one of the team's modules (bazel_dep), 1 if not
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402

CACHE = nivi_paths.HOME / "cache" / "modules"
DEP = re.compile(r'bazel_dep\(\s*name\s*=\s*"([\w.-]+)"')
OVR = re.compile(r'git_override\((.*?)\)', re.S)


def team_cfg(team):
    return (nivi_paths._load("config.yaml").get("team_modules") or {}).get(team) or {}


def module_files(clone):
    c = Path(clone)
    return [f for f in [c / "MODULE.bazel", *c.glob("*/MODULE.bazel")] if f.is_file()]


def pins(text):
    """{module: (remote, commit)} of the git_override blocks of one MODULE.bazel text."""
    out = {}
    for b in OVR.findall(text):
        kv = dict(re.findall(r'(\w+)\s*=\s*"([^"]*)"', b))
        if kv.get("module_name") and kv.get("commit") and kv.get("remote"):
            out[kv["module_name"]] = (kv["remote"], kv["commit"])
    return out


def fetch(module, remote, commit):
    d = CACHE / f"{module}@{commit[:12]}"
    if (d / ".nivi-complete").exists():
        return d
    tmp = d.with_name(d.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for cmd in (["init", "-q"], ["fetch", "-q", "--depth", "1", remote, commit], ["checkout", "-q", "FETCH_HEAD"]):
        p = subprocess.run(["git", "-C", str(tmp), *cmd], capture_output=True, text=True, timeout=600)
        if p.returncode:
            shutil.rmtree(tmp, ignore_errors=True)
            raise RuntimeError(f"{module}@{commit[:12]}: git {cmd[0]} failed: {p.stderr.strip()[-300:]}")
    shutil.rmtree(tmp / ".git")
    (tmp / ".nivi-complete").write_text(f"{remote} {commit}\n")
    shutil.rmtree(d, ignore_errors=True)
    tmp.rename(d)
    return d


def refs(clone, team):
    """[{module, commit, dir, examples}] of the team's modules that the clone pins with git_override. A module the
    clone uses from the registry (no override) is listed without a folder; a fetch failure is reported, not raised."""
    mods = team_cfg(team).get("modules") or []
    if not mods:
        return []
    text = "\n".join(f.read_text(errors="replace") for f in module_files(clone))
    used, pin = set(DEP.findall(text)), pins(text)
    out = []
    for m in mods:
        if m not in used:
            continue
        if m not in pin:
            out.append({"module": m, "commit": None, "dir": None, "examples": [], "note": "registry version, no pinned source"})
            continue
        try:
            d = fetch(m, *pin[m])
        except Exception as e:  # noqa: BLE001
            out.append({"module": m, "commit": pin[m][1], "dir": None, "examples": [], "note": str(e)})
            continue
        ex = [str(d / x) for x in (team_cfg(team).get("examples") or {}).get(m, []) if (d / x).exists()]
        out.append({"module": m, "commit": pin[m][1], "dir": str(d), "examples": ex})
    return out


def uses(repo, rev, team, owned=()):
    """True/False: the repo at rev has a bazel_dep on one of the team's modules, or an owned path contains one of the
    team's markers; None when the team maps to no module."""
    mods = set(team_cfg(team).get("modules") or [])
    if not mods:
        return None
    if any(mk in str(o) for o in owned for mk in team_cfg(team).get("markers") or []):
        return True
    ls = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "--name-only", rev], capture_output=True, text=True)
    text = ""
    for f in ls.stdout.split():
        if f.endswith("MODULE.bazel") and f.count("/") <= 2:
            text += subprocess.run(["git", "-C", str(repo), "show", f"{rev}:{f}"], capture_output=True, text=True).stdout
    return bool(mods & set(DEP.findall(text)))


def brief_lines(rs):
    out = []
    for x in rs:
        if not x["dir"]:
            out.append(f"- {x['module']}: {x.get('note')}")
            continue
        ex = "; ".join(f"`{e}`" for e in x["examples"]) or "(no example folder configured)"
        out.append(f"- {x['module']}@{x['commit'][:12]} (the version this repo builds): `{x['dir']}` - working examples "
                   f"first: {ex}")
    return out


def main():
    a = sys.argv[1:]
    if len(a) == 3 and a[0] == "show":
        for ln in brief_lines(refs(a[1], a[2])) or ["(the team has no S-CORE module in this clone)"]:
            print(ln)
        return 0
    if len(a) == 4 and a[0] == "uses":
        u = uses(a[1], a[2], a[3])
        print({True: "yes", False: "no", None: "no module mapped"}[u])
        return 0 if u is not False else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
