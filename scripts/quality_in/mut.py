#!/usr/bin/env python3
"""Runs INSIDE the check container (v0.20.6): mutation testing of the changed, covered production lines. Each mutant
is one operator change (relational, equality, logical, arithmetic, boolean literal) outside strings and comments; the
unit tests run on it: a failing test kills it, a passing run lets it survive (an assertion is missing), a build error
makes it invalid (not counted).

  mut.py <in.json> <out.json>    in: {"tests": [...], "lines": {file: [n, ...]}, "max": n, "timeout": s}
"""
import json
import re
import subprocess
import sys

OPS = [(r" == ", " != "), (r" != ", " == "), (r" <= ", " < "), (r" >= ", " > "), (r" < ", " <= "), (r" > ", " >= "),
       (r" && ", " || "), (r" \|\| ", " && "), (r" \+ ", " - "), (r" - ", " + "), (r"\btrue\b", "false"),
       (r"\bfalse\b", "true")]


def code_mask(line):
    """True per character that is code (not inside a string / char literal or after a // comment)."""
    mask, q, i = [], None, 0
    while i < len(line):
        ch = line[i]
        if q:
            mask.append(False)
            if ch == "\\":
                mask.append(False)
                i += 2
                continue
            if ch == q:
                q = None
        elif line.startswith("//", i):
            mask += [False] * (len(line) - i)
            break
        elif ch in "\"'":
            q = ch
            mask.append(False)
        else:
            mask.append(True)
        i += 1
    return mask


def candidates(path, lines):
    src = open(path).read().splitlines(keepends=True)
    out = []
    for n in sorted(set(lines)):
        if n < 1 or n > len(src):
            continue
        ln = src[n - 1]
        s = ln.strip()
        if not s or s.startswith(("#", "//", "/*", "*")):
            continue
        mask = code_mask(ln)
        for pat, new in OPS:
            for m in re.finditer(pat, ln):
                if all(mask[m.start():m.end()]):
                    out.append({"file": path, "line": n, "col": m.start(), "old": m.group(0), "new": new,
                                "original": s[:160]})
    return out


def run_tests(tests, timeout):
    try:
        return subprocess.run(["bazel", "test", "--build_tests_only", "--test_output=summary", "--", *tests],
                              capture_output=True, text=True, timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        subprocess.run(["bazel", "shutdown"], capture_output=True)
        return 124


def main():
    a = json.load(open(sys.argv[1]))
    res = {"mutants": [], "baseline": None}
    cands = [c for f, ls in sorted(a["lines"].items()) for c in candidates(f, ls)]
    res["candidates"] = len(cands)
    if not cands or not a["tests"]:
        json.dump(res, open(sys.argv[2], "w"))
        return
    res["baseline"] = run_tests(a["tests"], a["timeout"])
    if res["baseline"] != 0:                      # the tests must be green before mutants mean anything
        json.dump(res, open(sys.argv[2], "w"))
        return
    k = min(a["max"], len(cands))
    pick = [cands[int(i * len(cands) / k)] for i in range(k)]   # deterministic, spread over the changed code
    for c in pick:
        text = open(c["file"]).read()
        lines = text.splitlines(keepends=True)
        ln = lines[c["line"] - 1]
        lines[c["line"] - 1] = ln[:c["col"]] + c["new"] + ln[c["col"] + len(c["old"]):]
        open(c["file"], "w").write("".join(lines))
        try:
            rc = run_tests(a["tests"], a["timeout"])
        finally:
            open(c["file"], "w").write(text)
        c["mutated"] = lines[c["line"] - 1].strip()[:160]
        c["status"] = {0: "survived", 3: "killed", 124: "killed (timeout)", 1: "invalid"}.get(rc, f"error rc={rc}")
        res["mutants"].append(c)
    json.dump(res, open(sys.argv[2], "w"))


if __name__ == "__main__":
    main()
