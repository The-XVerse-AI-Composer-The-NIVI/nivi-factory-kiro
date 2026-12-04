#!/usr/bin/env python3
"""NIVI Factory progress fingerprint (audit 2026-11-14, guard "progress fingerprint per loop turn").

A loop turn (builder attempt, review round, harness check, retry) is only worth running when its input changed since
the last turn. `fingerprint()` hashes that input: the clone's HEAD, its uncommitted diff and its untracked files under
the given paths, plus extra strings (review feedback, the last verdict, the TRS bytes, tests.yaml ...). `Tracker`
remembers the fingerprints per (package, loop) and reports `repeated` when the same one comes back: then the caller
puts the package at a human node with the diagnosis instead of rerunning.

  progress.py fp <clone> [--path P ...] [--extra S ...]     print the fingerprint (debugging)

How to wire (engineer A, crew()/_crew() in phaseb.py; nothing here touches the run state itself):
    import progress
    trk = progress.Tracker(ps.setdefault("progress", {}))            # ps = the package's state dict (persisted by r.save())
    fp = progress.fingerprint(c, owned_paths + [tdir], [feedback, verdict, trs_text])
    if trk.seen("builder", fp) == "repeated":                         # before starting the next builder attempt
        raise Human(f"crew:{k}", "no progress: same code, tests, TRS and feedback as the last turn ...", [...])
  Use one loop name per loop ("builder", "review", "check", "retry"); call trk.reset(loop) after a C7 / REOPEN / PO
  decision that brings new input. Only plain strings and ints go into the dict, so yaml.safe_dump keeps working.
"""
import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

REPEATED, NEW = "repeated", "new"
KEEP = 8          # fingerprints remembered per loop


def _git(clone, *args):
    try:
        p = subprocess.run(["git", "-C", str(clone), *args], capture_output=True, timeout=120)
        return p.stdout if p.returncode == 0 else b""
    except (OSError, subprocess.SubprocessError):
        return b""


def fingerprint(clone, paths=(), extra=()):
    """sha256 over HEAD, `git diff HEAD` and untracked file contents (limited to `paths` when given) plus `extra`.
    Works without git too (then only the untracked/explicit files and extra count)."""
    h = hashlib.sha256()
    clone = Path(clone)
    spec = ["--", *[str(p) for p in paths]] if paths else []
    h.update(b"HEAD\0" + _git(clone, "rev-parse", "HEAD").strip())
    h.update(b"\0DIFF\0" + _git(clone, "diff", "--binary", "HEAD", *spec))
    untracked = _git(clone, "ls-files", "-z", "--others", "--exclude-standard", *spec).split(b"\0")
    for rel in sorted(x for x in untracked if x):
        f = clone / rel.decode(errors="replace")
        h.update(b"\0U\0" + rel + b"\0")
        try:
            if f.is_file():
                h.update(hashlib.sha256(f.read_bytes()).digest())
        except OSError:
            pass
    for e in extra:
        b = e if isinstance(e, bytes) else str(e if e is not None else "").encode()
        h.update(b"\0X\0" + hashlib.sha256(b).digest())
    return h.hexdigest()


class Tracker:
    """Fingerprints per (package, loop) in a caller-owned dict (persist it with the run state).
    store layout: {"<pkg>|<loop>": [fp, ...]} or, with pkg=None at construction, {"<loop>": [...]}."""

    def __init__(self, store=None, pkg=None):
        self.store = {} if store is None else store
        self.pkg = pkg

    def _k(self, loop, pkg=None):
        p = pkg if pkg is not None else self.pkg
        return f"{p}|{loop}" if p else str(loop)

    def seen(self, loop, fp, pkg=None):
        """Record fp for this loop; `repeated` when the same fp was already recorded (unchanged input, or a cycle
        back to an earlier state within the last KEEP turns)."""
        k = self._k(loop, pkg)
        hist = self.store.setdefault(k, [])
        rep = fp in hist
        hist.append(fp)
        del hist[:-KEEP]
        return REPEATED if rep else NEW

    def count(self, loop, fp, pkg=None):
        """How often fp occurs in the remembered history of this loop (a cycle A-B-A also shows up here)."""
        return self.store.get(self._k(loop, pkg), []).count(fp)

    def reset(self, loop=None, pkg=None):
        if loop is None:
            pre = f"{pkg if pkg is not None else self.pkg}|"
            for k in [k for k in self.store if k.startswith(pre)]:
                self.store.pop(k)
        else:
            self.store.pop(self._k(loop, pkg), None)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fp")
    f.add_argument("clone")
    f.add_argument("--path", action="append", default=[])
    f.add_argument("--extra", action="append", default=[])
    a = ap.parse_args(argv)
    print(fingerprint(a.clone, a.path, a.extra))
    return 0


if __name__ == "__main__":
    sys.exit(main())
