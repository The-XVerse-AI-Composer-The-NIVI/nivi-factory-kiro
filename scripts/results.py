#!/usr/bin/env python3
"""Per-test results of a feature, linked to its SWRs (v0.7.5, design §21.8). Script only: no LLM, no tokens.

  results.py <spec folder>        one line per SWR: verdict and the tests behind it

Sources, newest first: the latest integration run of each repo (20-ecu-integration/runs/*/results/junit.xml), then the
latest crew build of each package (.phaseb/crews/<tag>/build-N/junit.xml). A tests.yaml entry matches a JUnit test case
by its `name`; a test that runs as one whole Bazel target (py_test / sh_test write no per-case XML) matches the target
whose last path part is the test file's stem, and is marked "target" (the target passed or failed as a whole).
"""
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml


def junit(path):
    """{case name: pass|fail}, {target basename: pass|fail} of one JUnit file."""
    cases, targets = {}, {}
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return cases, targets
    for t in root.iter("testcase"):
        name = t.get("name") or ""
        bad = any(c.tag in ("failure", "error") for c in t) or t.get("status") == "fail" or t.get("result") == "failed"
        v = "fail" if bad else "skip" if any(c.tag == "skipped" for c in t) else "pass"
        if t.get("classname") is None and "/" in name:     # a whole Bazel target
            targets[name.rsplit("/", 1)[-1]] = v
        else:
            cases[name] = v
    return cases, targets


def collect(ws):
    """Merged results; later sources only fill names the newer ones lack."""
    ws = Path(ws)
    files = []
    runs = sorted([*ws.glob("20-ecu-integration/runs/*/results/junit.xml"),
                   *ws.glob("30-system-verification/runs/*/results/container.xml"),      # ECU bench tests (v0.8)
                   *ws.glob("30-system-verification/live/*/results/container.xml")],     # on the live X-Verse (v0.17)
                  key=lambda f: f.stat().st_mtime, reverse=True)
    files += runs
    for d in sorted((ws / ".phaseb" / "crews").glob("*")) if (ws / ".phaseb" / "crews").exists() else []:
        b = sorted(d.glob("build-*/junit.xml"), key=lambda f: int(re.findall(r"\d+", f.parent.name)[-1]), reverse=True)
        b += sorted(d.glob("config-*/junit.xml"), key=lambda f: f.stat().st_mtime, reverse=True)
        files += b[:1]
    cases, targets, src = {}, {}, {}
    for f in files:
        c, t = junit(f)
        for k, v in c.items():
            if k not in cases:
                cases[k], src[k] = v, str(f.relative_to(ws))
        for k, v in t.items():
            targets.setdefault(k, v)
    return cases, targets, src


def verdict(t, cases, targets):
    """pass | fail | skip | 'pass (target)' | 'fail (target)' | unknown for one tests.yaml entry."""
    n = t.get("name")
    if n and n in cases:
        return cases[n]
    if t.get("ctest") and t["ctest"] in cases:
        return cases[t["ctest"]]
    stem = Path(str(t.get("file") or "")).stem
    if stem and stem in targets:
        return f"{targets[stem]} (target)"
    return "unknown"


def per_swr(ws):
    """{SWR id: {"verdict": pass|fail|partial|unknown|none, "tests": ["UT-01:pass", ...], "target": bool}}."""
    ws = Path(ws)
    cases, targets, _ = collect(ws)
    out = {}
    for f in sorted(ws.glob("10-teams/*/*/tests.yaml")):
        try:
            ts = [t for t in (yaml.safe_load(f.read_text()) or []) if isinstance(t, dict)]
        except yaml.YAMLError:
            continue
        for t in ts:
            swr = t.get("swr")
            if not swr:
                continue
            v = verdict(t, cases, targets)
            e = out.setdefault(swr, {"tests": [], "target": False})
            e["tests"].append(f"{t.get('test')}:{v}")
            e["target"] |= v.endswith("(target)")
    for e in out.values():
        vs = [x.split(":", 1)[1].split()[0] for x in e["tests"]]
        e["verdict"] = ("fail" if "fail" in vs else "pass" if all(v == "pass" for v in vs) else
                        "partial" if "pass" in vs else "unknown")
    return out


if __name__ == "__main__":
    res = per_swr(sys.argv[1])
    for k in sorted(res, key=lambda x: int(re.findall(r"\d+", x)[0])):
        print(f"{k}: {res[k]['verdict']}{' (target-level)' if res[k]['target'] else ''} · {', '.join(res[k]['tests'])}")
    vs = [v["verdict"] for v in res.values()]
    print(f"\n{len(vs)} SWRs with tests: " + ", ".join(f"{x} {vs.count(x)}" for x in ("pass", "fail", "partial", "unknown")))
