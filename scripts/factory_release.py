#!/usr/bin/env python3
"""NIVI Factory releases (v0.19): immutable, pinned snapshots of the factory code a Phase B run executes.

A release is `releases/<version>/`: a COPY of the code (scripts, roles, skills, templates, harness, VERSION) and
SYMLINKS to every other top-level entry of the factory home (config.yaml, requests, journal, deliveries, ...), so a run
that executes a release still reads and writes the one live data set. A run is pinned to one release (phaseb.py
records `factory:` in its state) and only moves to a newer one at a gate (start of a run, reopen, `phaseb.py pin`),
never mid-crew.

  cut   [--version V] [--force]   run the regression suite, then snapshot the live code as release V (default VERSION)
  list                            releases, newest last; LATEST marked
  latest                          print the latest release version
  verify V                        compare a release with its MANIFEST (immutability check)
  diff   V1 [V2]                  files that differ between two releases (V2 default: the live code)
  path   V                        print the release folder
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HOME = Path(os.environ.get("NIVI_LIVE_HOME") or Path(__file__).resolve().parents[1])
if HOME.parent.name == "releases":        # called from inside a release: work on the live home
    HOME = HOME.parent.parent
REL = HOME / "releases"
CODE = ("scripts", "roles", "skills", "templates", "harness", "VERSION")
NOT_LINKED = {"releases", ".git", "__pycache__"}


def files_of(root):
    out = {}
    for name in CODE:
        p = root / name
        if p.is_file():
            out[name] = p
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts and not f.name.endswith(".pyc"):
                    out[str(f.relative_to(root))] = f
    return out


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def latest():
    f = REL / "LATEST"
    return f.read_text().strip() if f.exists() else None


def path_of(v):
    return REL / v


def link_data(dest):
    """(Re)create the symlinks to the live data; new top-level data entries appear in old releases too."""
    for e in HOME.iterdir():
        if e.name in NOT_LINKED or e.name in CODE:
            continue
        ln = dest / e.name
        if ln.is_symlink() or not ln.exists():
            if ln.is_symlink():
                ln.unlink()
            ln.symlink_to(e)


def run_suite():
    if os.environ.get("NIVI_SKIP_SUITE"):      # only the suite itself cuts throw-away releases this way
        return 0, "suite skipped"
    t = HOME / "tests" / "run.sh"
    if not t.exists():
        return 0, "no tests/run.sh"
    p = subprocess.run(["bash", str(t)], capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr)[-3000:]


def cut(version, force=False):
    version = version or (HOME / "VERSION").read_text().strip()
    dest = path_of(version)
    live = files_of(HOME)
    if dest.exists():
        man = json.loads((dest / "MANIFEST.json").read_text())
        same = man["files"] == {k: sha(v) for k, v in live.items()}
        sys.exit(f"release {version} exists and is immutable ({'identical to' if same else 'DIFFERENT from'} the live "
                 f"code); bump VERSION to cut a new one")
    rc, out = run_suite()
    if rc and not force:
        sys.exit(f"regression suite FAILED, no release cut:\n{out}")
    tmp = REL / f".{version}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    for rel, src in live.items():
        d = tmp / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, d)
    (tmp / "VERSION").write_text(version + "\n")
    man = {"version": version, "cut": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
           "suite": "PASS" if rc == 0 else "FAILED (forced)",
           "files": {k: sha(tmp / k) for k in files_of(tmp)}}
    (tmp / "MANIFEST.json").write_text(json.dumps(man, indent=1, sort_keys=True))
    for f in tmp.rglob("*"):
        if f.is_file():
            f.chmod(f.stat().st_mode & ~0o222)          # read-only: a release is never edited in place
    tmp.rename(dest)
    link_data(dest)
    (REL / "LATEST").write_text(version + "\n")
    print(f"release {version}: {len(man['files'])} files, suite {man['suite']} -> {dest}")


def verify(v):
    d = path_of(v)
    man = json.loads((d / "MANIFEST.json").read_text())
    now = {k: sha(f) for k, f in files_of(d).items()}
    bad = sorted(k for k in set(man["files"]) | set(now) if man["files"].get(k) != now.get(k))
    print(f"release {v}: " + ("OK" if not bad else f"MODIFIED {bad[:20]}"))
    return 1 if bad else 0


def diff(v1, v2=None):
    a = json.loads((path_of(v1) / "MANIFEST.json").read_text())["files"]
    b = (json.loads((path_of(v2) / "MANIFEST.json").read_text())["files"] if v2
         else {k: sha(f) for k, f in files_of(HOME).items()})
    for k in sorted(set(a) | set(b)):
        if a.get(k) != b.get(k):
            print(("+ " if k not in a else "- " if k not in b else "M ") + k)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("cut"); p.add_argument("--version"); p.add_argument("--force", action="store_true")
    sp.add_parser("list"); sp.add_parser("latest")
    p = sp.add_parser("verify"); p.add_argument("version")
    p = sp.add_parser("diff"); p.add_argument("v1"); p.add_argument("v2", nargs="?")
    p = sp.add_parser("path"); p.add_argument("version")
    a = ap.parse_args()
    if a.cmd == "cut":
        cut(a.version, a.force)
    elif a.cmd == "list":
        lt = latest()
        for d in sorted((x for x in REL.glob("*") if (x / "MANIFEST.json").exists()),
                        key=lambda x: json.loads((x / "MANIFEST.json").read_text())["cut"]):
            m = json.loads((d / "MANIFEST.json").read_text())
            print(f"{m['version']:<10} {m['cut']}  suite {m['suite']}{'  LATEST' if m['version'] == lt else ''}")
    elif a.cmd == "latest":
        print(latest() or "")
    elif a.cmd == "verify":
        sys.exit(verify(a.version))
    elif a.cmd == "diff":
        diff(a.v1, a.v2)
    elif a.cmd == "path":
        print(path_of(a.version))


if __name__ == "__main__":
    main()
