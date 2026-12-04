#!/usr/bin/env python3
"""Runs INSIDE the check container (v0.20.6): `bazel coverage` of the C++ unit tests, then per test the LLVM raw
profile -> lcov with the toolchain's own llvm-profdata / llvm-cov (Bazel's lcov merger cannot read it), merged into
per-file line and branch hits of the repo's own sources.

  cov.py "<bazel patterns>" "<source path prefixes>" <out.json>
"""
import glob
import json
import os
import subprocess
import sys


def sh(*a, **kw):
    return subprocess.run(list(a), capture_output=True, text=True, **kw)


def parse_lcov(text, prefixes, files):
    cur = None
    for ln in text.splitlines():
        if ln.startswith("SF:"):
            p = ln[3:].replace("/proc/self/cwd/", "", 1)
            cur = files.setdefault(p, {"lines": {}, "branches": {}}) if p.startswith(tuple(prefixes)) else None
        elif cur is None:
            continue
        elif ln.startswith("DA:"):
            n, hits = ln[3:].split(",")[:2]
            cur["lines"][n] = max(cur["lines"].get(n, 0), int(float(hits)))
        elif ln.startswith("BRDA:"):
            n, blk, br, taken = ln[5:].split(",")
            k = f"{n},{blk},{br}"
            cur["branches"][k] = cur["branches"].get(k, False) or (taken not in ("-", "0"))


def main():
    pats, prefixes, out = sys.argv[1].split(), sys.argv[2].split(), sys.argv[3]
    res = {"tests": [], "files": {}, "errors": []}
    q = sh("bazel", "query", f'kind("cc_test", {" + ".join(pats)})')
    res["tests"] = q.stdout.split()
    if not res["tests"]:
        res["errors"].append("no cc_test target in " + " ".join(pats))
        json.dump(res, open(out, "w"))
        return
    p = sh("bazel", "coverage", "--nocache_test_results", "--", *res["tests"])
    res["coverage_rc"] = p.returncode           # 3 = a test failed: the profiles are still written
    if p.returncode not in (0, 3):
        res["errors"].append(p.stderr[-1500:])
    ob, tl, bb, er = (sh("bazel", "info", k).stdout.strip() for k in ("output_base", "bazel-testlogs", "bazel-bin",
                                                                      "execution_root"))
    bins = sorted(glob.glob(f"{ob}/external/*llvm_toolchain_llvm/bin")) + ["/usr/bin"]
    tool = {t: next((f"{d}/{t}" for d in bins if os.path.exists(f"{d}/{t}")), t) for t in ("llvm-profdata", "llvm-cov")}
    for t in res["tests"]:
        rel = t.lstrip("/").replace(":", "/")
        dat, exe = f"{tl}/{rel}/coverage.dat", f"{bb}/{rel}"
        if not os.path.exists(dat):
            res["errors"].append(f"{t}: no coverage.dat")
            continue
        with open(dat, "rb") as f:
            head = f.read(3)
        if head in (b"SF:", b"TN:"):                       # gcc toolchain: already lcov text
            parse_lcov(open(dat, errors="replace").read(), prefixes, res["files"])
            continue
        m = sh(tool["llvm-profdata"], "merge", "-sparse", dat, "-o", "/tmp/cov.profdata")
        e = sh(tool["llvm-cov"], "export", "-format=lcov", "-instr-profile=/tmp/cov.profdata", exe, cwd=er) \
            if m.returncode == 0 else m
        if e.returncode:
            res["errors"].append(f"{t}: {e.stderr[-400:]}")
            continue
        parse_lcov(e.stdout, prefixes, res["files"])
    json.dump(res, open(out, "w"))


if __name__ == "__main__":
    main()
