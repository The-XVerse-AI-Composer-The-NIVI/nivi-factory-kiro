#!/usr/bin/env python3
"""NIVI Factory v0.20.6: quality evidence of a crew's C++ change (SWE.3/SWE.4), no LLM, in the warm check image.

  coverage   line and branch coverage of the changed production lines by the C++ unit tests (bazel coverage + LLVM)
  mutation   seeded faults on the changed, covered lines: does a unit test fail? (killed / survived)
  misra      MISRA C++:2023 (CodeQL coding-standards pack shipped in the S-CORE image) on the changed lines; the repo's
             own coding-standards.yaml (deviations, disapplied rules) applies when it has one

Called by `harness.py quality` after the harness check passed; thresholds in config.yaml `quality` (0 = report only).
Exit code: 0 = evidence written and every gate met, 1 = a gate failed, 2 = could not run (reported, not blocking).
"""
import csv
import io
import json
import os
import random
import re
import subprocess
from pathlib import Path

import harness
import nivi_paths

QIN = Path(__file__).resolve().parent / "quality_in"
CPP = (".cpp", ".cc", ".h", ".hpp")


def cfg():
    q = nivi_paths._load("config.yaml").get("quality") or {}
    return {"enabled": q.get("enabled", True),
            "coverage": {"min_diff_line": 0, "min_diff_branch": 0, **(q.get("coverage") or {})},
            "mutation": {"enabled": True, "max_mutants": 12, "timeout_s": 300, "min_score": 0, **(q.get("mutation") or {})},
            "misra": {"enabled": True, "blocking": False, **(q.get("misra") or {})}}


def bazel_pkg(c, src, rel):
    """//pkg of the nearest BUILD above a path (relative to the Bazel workspace), or None."""
    d = Path(rel) if (c / src / rel).is_dir() else Path(rel).parent
    while True:
        if any((c / src / d / b).exists() for b in ("BUILD", "BUILD.bazel")):
            return "//" + ("" if str(d) == "." else str(d))
        if str(d) in ("", "."):
            return None
        d = d.parent


def scope(c, h, base):
    """Changed production C++ (not tests) and the Bazel patterns of the package's sources and tests."""
    src = h["check"]["src"].strip("/")
    strip = lambda p: p[len(src) + 1:] if p.startswith(src + "/") else None  # noqa: E731
    tests = [t for t in (strip(str(x).strip()) for x in h.get("test_paths") or []) if t is not None]
    srcs = [s for s in (strip(str(x).strip()) for x in h.get("source_paths") or []) if s is not None]
    diff = subprocess.run(["git", "-C", str(c), "diff", "--name-only", "--diff-filter=AM", base], capture_output=True,
                          text=True).stdout.split()
    prod = [f for f in diff if f.endswith(CPP) and strip(f) is not None and (c / f).is_file()
            and any(strip(f).startswith(s.rstrip("/")) for s in srcs)
            and not any(strip(f).startswith(t.rstrip("/")) for t in tests)
            and not re.search(r"(_test|_tests|_mock|_fake)\.(cpp|cc|h|hpp)$", f)]
    pats = sorted({p + "/..." if p != "//" else "//..." for p in (bazel_pkg(c, src, x) for x in srcs + tests) if p})
    return src, prod, pats


def container(feature, c, h, out, script, network=False, extra=()):
    ck = h["check"]
    img, rc = harness.base_image(feature, c, h, out / "base.log")
    if rc:
        return None
    wd, cache = ck["workdir"], ck["cache"]
    prep = (f"mkdir -p {wd} && cp -a /src/. {wd}/ && rm -rf {wd}/.nivi-repo-cache && "
            f"echo 'common --repository_cache={cache}/_repo' >> /root/.bazelrc; cd {wd}")
    cmd = ["docker", "run", "--rm", *([] if network else ["--network", "none"]), "-v", f"{c / ck['src']}:/src:ro",
           "-v", f"xvt-{feature}-{h['image']}-cache:{cache}", "-v", f"{QIN}:/q:ro", "-v", f"{out}:/out",
           "--label", "nivi.tryout=1", *extra, *harness.run_extras(h),
           *[x for k, v in (ck.get("env") or {}).items() for x in ("-e", f"{k}={v}")], img, "sh", "-c",
           f"{prep} && {{ {script}; }}; rc=$?; chown -R {os.getuid()}:{os.getgid()} /out; exit $rc"]
    return harness.run(cmd)


def pct(a, b):
    return round(100.0 * a / b, 1) if b else None


def coverage(feature, c, h, out, src, prod, pats, changed):
    container(feature, c, h, out, "bazel fetch @bazel_tools//tools/test:lcov_merger "
              "@bazel_tools//tools/test:coverage_report_generator >/dev/null 2>&1", network=True)
    prefixes = sorted({str(Path(f[len(src) + 1:]).parent) + "/" for f in prod})
    p = container(feature, c, h, out, f"python3 /q/cov.py '{' '.join(pats)}' '{' '.join(prefixes)}' /out/coverage-raw.json")
    raw = out / "coverage-raw.json"
    if p is None or not raw.exists():
        return {"error": "coverage did not run" + (f": {p.stderr[-600:]}" if p else "")}
    r = json.loads(raw.read_text())
    files, dl, dh, db, dbh = {}, 0, 0, 0, 0
    for f in prod:
        cov = r["files"].get(f[len(src) + 1:])
        if cov is None:            # not compiled into any unit test binary: no evidence at all, say so
            files[f] = {"lines": "-", "branches": "-", "changed_lines": "-", "changed_branches": "-",
                        "uncovered_changed_lines": [], "covered": [], "note": "not in any unit test"}
            continue
        ch = changed.get(f, set())
        inst = {int(n): v for n, v in cov["lines"].items()}
        cl = [n for n in ch if n in inst]
        clh = [n for n in cl if inst[n] > 0]
        br = [(int(k.split(",")[0]), t) for k, t in cov["branches"].items()]
        cb = [t for n, t in br if n in ch]
        files[f] = {"lines": f"{sum(1 for v in inst.values() if v)}/{len(inst)}",
                    "branches": f"{sum(1 for _, t in br if t)}/{len(br)}",
                    "changed_lines": f"{len(clh)}/{len(cl)}", "changed_branches": f"{sum(cb)}/{len(cb)}",
                    "uncovered_changed_lines": sorted(set(cl) - set(clh))[:40],
                    "covered": sorted(clh)}
        dl, dh, db, dbh = dl + len(cl), dh + len(clh), db + len(cb), dbh + sum(cb)
    return {"tests": r.get("tests"), "errors": r.get("errors"), "files": files, "diff_line_pct": pct(dh, dl),
            "diff_branch_pct": pct(dbh, db), "diff_lines": f"{dh}/{dl}", "diff_branches": f"{dbh}/{db}"}


def mutation(feature, c, h, out, src, cov, q):
    lines = {f[len(src) + 1:]: v["covered"] for f, v in (cov.get("files") or {}).items() if v.get("covered")}
    if not lines:
        return {"note": "no changed line is covered by a unit test: nothing to mutate (see coverage)"}
    (out / "mut-in.json").write_text(json.dumps({"tests": cov.get("tests") or [], "lines": lines,
                                                 "max": q["max_mutants"], "timeout": q["timeout_s"]}))
    container(feature, c, h, out, "python3 /q/mut.py /out/mut-in.json /out/mutation-raw.json")
    raw = out / "mutation-raw.json"
    if not raw.exists():
        return {"error": "mutation testing did not run"}
    r = json.loads(raw.read_text())
    if r.get("baseline") not in (0, None):
        return {"error": f"the unit tests are not green before mutation (bazel rc {r['baseline']})"}
    ms = r.get("mutants", [])
    k = sum(1 for m in ms if m["status"].startswith("killed"))
    s = [m for m in ms if m["status"] == "survived"]
    for m in ms:
        m["file"] = f"{src}/{m['file']}"
    return {"candidates": r.get("candidates", 0), "run": len(ms), "killed": k, "survived": len(s),
            "invalid": sum(1 for m in ms if m["status"] == "invalid"), "score_pct": pct(k, k + len(s)),
            "survivors": s, "mutants": ms}


def misra(feature, c, h, out, src, prod, changed):
    dirs = sorted({str(Path(f[len(src) + 1:]).parent) for f in prod})
    pkgs = sorted({p for p in (bazel_pkg(c, src, d) for d in dirs) if p})
    kinds = " + ".join(f"{p}:all" for p in pkgs)
    copt = ",".join(re.escape(d) + "/.*" for d in dirs) + f"@-DNIVI_CODEQL={random.randint(1, 10 ** 9)}"
    script = (f"T=$(bazel query 'kind(\"cc_(library|binary|test)\", {kinds})' 2>/dev/null | tr '\\n' ' '); "
              "bazel shutdown >/dev/null 2>&1; "
              f"codeql database create /tmp/db --language=cpp --overwrite --command=\"bazel build --spawn_strategy=local "
              f"--per_file_copt={copt} -- $T\" > /out/misra-db.log 2>&1; bazel shutdown >/dev/null 2>&1; "
              "codeql database analyze /tmp/db codeql/misra-cpp-coding-standards --format=csv --output=/out/misra.csv "
              "--threads=0 > /out/misra-analyze.log 2>&1")
    container(feature, c, h, out, script)
    f = out / "misra.csv"
    if not f.exists():
        return {"error": "MISRA analysis did not run (see misra-db.log)"}
    rows, total = [], 0
    for r in csv.reader(io.StringIO(f.read_text(errors="replace"))):
        if len(r) < 6:
            continue
        path = f"{src}{r[4]}" if r[4].startswith("/") else f"{src}/{r[4]}"
        if path not in prod:
            continue
        total += 1
        if int(r[5]) in changed.get(path, ()):
            msg = re.sub(r'\[\["([^"]*)"\|"[^"]*"\]\]', r"\1", r[3])      # CodeQL link markup -> the name only
            rows.append({"rule": r[0].split(":")[0], "title": r[0], "file": path, "line": int(r[5]), "message": msg})
    by = {}
    for x in rows:
        by[x["rule"]] = by.get(x["rule"], 0) + 1
    dev = (c / src / "coding-standards.yaml").exists()
    return {"findings": rows, "on_changed_lines": len(rows), "in_changed_files": total, "by_rule": by,
            "deviations_file": f"{src}/coding-standards.yaml" if dev else None}


def run(feature, clone, h, base, out):
    q = cfg()
    c, out = Path(clone), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not q["enabled"] or "bazel" not in str((h.get("check") or {}).get("build", "")):
        (out / "quality.md").write_text("# Quality evidence\n\nNot run: only for Bazel C++ harnesses with a check section.\n")
        return 0
    src, prod, pats = scope(c, h, base)
    rep = {"base": base, "production_files": prod, "test_patterns": pats, "thresholds": q}
    if not prod:
        (out / "quality.json").write_text(json.dumps(rep, indent=1))
        (out / "quality.md").write_text("# Quality evidence\n\nNo changed production C++ in this package.\n")
        return 0
    changed = harness.changed_lines(c, base, prod)
    rep["coverage"] = coverage(feature, c, h, out, src, prod, pats, changed)
    rep["mutation"] = mutation(feature, c, h, out, src, rep["coverage"], q["mutation"]) \
        if q["mutation"]["enabled"] and "error" not in rep["coverage"] else {"note": "not run"}
    rep["misra"] = misra(feature, c, h, out, src, prod, changed) if q["misra"]["enabled"] else {"note": "not run"}
    gates = []
    cv, mu, mi = rep["coverage"], rep["mutation"], rep["misra"]
    if cv.get("diff_line_pct") is not None and cv["diff_line_pct"] < q["coverage"]["min_diff_line"]:
        gates.append(f"changed-line coverage {cv['diff_line_pct']}% < {q['coverage']['min_diff_line']}%")
    if cv.get("diff_branch_pct") is not None and cv["diff_branch_pct"] < q["coverage"]["min_diff_branch"]:
        gates.append(f"changed-branch coverage {cv['diff_branch_pct']}% < {q['coverage']['min_diff_branch']}%")
    if mu.get("score_pct") is not None and mu["score_pct"] < q["mutation"]["min_score"]:
        gates.append(f"mutation score {mu['score_pct']}% < {q['mutation']['min_score']}%")
    if q["misra"]["blocking"] and mi.get("on_changed_lines"):
        gates.append(f"{mi['on_changed_lines']} MISRA C++:2023 findings on changed lines")
    rep["gates_failed"] = gates
    errors = [x["error"] for x in (cv, mu, mi) if x.get("error")]
    (out / "quality.json").write_text(json.dumps(rep, indent=1))
    (out / "quality.md").write_text(markdown(rep, errors))
    print(f"quality: coverage {cv.get('diff_lines', '-')} changed lines, mutation {mu.get('killed', '-')}/"
          f"{(mu.get('killed') or 0) + (mu.get('survived') or 0)} killed, MISRA {mi.get('on_changed_lines', '-')} on "
          f"changed lines; gates failed: {len(gates)}" + (f"; not run: {errors}" if errors else ""))
    return 1 if gates else (2 if errors else 0)


def markdown(rep, errors):
    cv, mu, mi = rep["coverage"], rep["mutation"], rep["misra"]
    md = ["# Quality evidence (SWE.4): coverage, mutation, MISRA C++:2023", "",
          f"Base `{rep['base']}` · production files {len(rep['production_files'])} · tests {len(cv.get('tests') or [])}",
          ""]
    if rep.get("gates_failed"):
        md += ["**Gates failed:** " + "; ".join(rep["gates_failed"]), ""]
    md += [f"- Not run: {e}" for e in errors]
    md += ["## Coverage of the changed lines", "",
           f"Lines {cv.get('diff_lines', '-')} ({cv.get('diff_line_pct')}%) · branches {cv.get('diff_branches', '-')} "
           f"({cv.get('diff_branch_pct')}%)", "", "| File | Changed lines hit | Changed branches | File lines | File branches | "
           "Uncovered changed lines |", "|---|---|---|---|---|---|"]
    md += [f"| {f} | {v['changed_lines']} | {v['changed_branches']} | {v['lines']} | {v['branches']} | "
           f"{v.get('note') or ', '.join(map(str, v['uncovered_changed_lines'])) or '-'} |"
           for f, v in (cv.get("files") or {}).items()]
    md += ["", "## Mutation testing (seeded faults on covered changed lines)", ""]
    if mu.get("run"):
        md += [f"Score {mu['score_pct']}%: {mu['killed']} killed, {mu['survived']} survived, {mu['invalid']} invalid "
               f"(of {mu['candidates']} candidates, {mu['run']} run). A survivor is a fault no test detects: add an "
               "assertion (finding for the test writer).", "", "| File:line | Original | Mutant | Result |", "|---|---|---|---|"]
        md += [f"| {m['file']}:{m['line']} | `{m['original']}` | `{m.get('mutated', '')}` | {m['status']} |"
               for m in mu["mutants"]]
    else:
        md += [mu.get("note") or mu.get("error") or "-"]
    md += ["", "## MISRA C++:2023 (CodeQL coding-standards) on the changed lines", ""]
    if "findings" in mi:
        md += [f"{mi['on_changed_lines']} on changed lines ({mi['in_changed_files']} in the changed files). Deviations file: "
               f"{mi['deviations_file'] or 'none (all rules apply)'}.", "", "| Rule | File:line | Message |", "|---|---|---|"]
        md += [f"| {x['rule']} | {x['file']}:{x['line']} | {x['message'][:160]} |" for x in mi["findings"][:80]]
    else:
        md += [mi.get("note") or mi.get("error") or "-"]
    return "\n".join(md) + "\n"
