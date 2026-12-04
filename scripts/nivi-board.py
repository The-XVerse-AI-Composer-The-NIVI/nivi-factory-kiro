#!/usr/bin/env python3
"""NIVI live board: watch a request move through the V-model, with one live shell per agent. Local only
(127.0.0.1), no LLM. Read-only except the Modes tab, which writes the delivery flow and autonomy (config.yaml defaults or
requests/REQ/settings.yaml) through POST /api/settings, accepted only from the board's own page.

  nivi-board.py [--port 8765] [--home DIR ...]

--home adds more factory homes (e.g. a self-test copy); the default is ~/xverse-factory.
Open http://127.0.0.1:8765

Shells: Phase B sessions stream to <ws>/.phaseb/logs/NNN-<role>.stream.jsonl (factory v0.5+); Phase A agents
(nivi-* subagents of the /nivi conductor) are read from Claude Code's own transcripts in ~/.claude/projects.
"""
import argparse
import hashlib
import json
import datetime as dt
import re
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import results  # noqa: E402
import uc_tools  # noqa: E402
import conductor_job as conductor_job_mod  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402  (v0.20: portable paths)

STEPS = ["B0-prep", "B2-architecture", "B1-baseline", "B5-crews", "B11-integration", "B13-system",
         "B14-runtime", "B15-docs", "B16-harvest", "B17-audit", "B18-guard", "H2"]
LABEL = {"B0-prep": "Prep", "B2-architecture": "SW architecture", "B1-baseline": "Baseline", "B5-crews": "Team crews",
         "B11-integration": "Integration", "B13-system": "System tests", "B14-runtime": "CARLA runtime",
         "B15-docs": "Evidence", "B16-harvest": "Harvest (learning)", "B17-audit": "Trace audit", "B18-guard": "Golden guard", "H2": "H2"}
CREW = ["branch", "tests", "red", "build", "review", "done"]
PHASE_A = ["0-triage", "A1-constitution", "A2-interview", "A2i-intake", "A3-sys2", "A3q-lint", "A4-sys3",
           "A4f-interaction", "A4-relint", "A5-review", "A6-plan", "A6s-spec-sim", "A7-readiness", "H1"]
# v0.18: the board parses large state/plan YAML on every poll: use libyaml (5-10x faster) when available
if getattr(yaml, "__with_libyaml__", False):
    yaml.safe_load = lambda stream, _L=yaml.CSafeLoader: yaml.load(stream, Loader=_L)
PROJECTS = Path.home() / ".claude" / "projects"
HOMES = []
CACHE = {}

# The V-model: (left level, right level) per row; each level says what it means for a PO, which factory steps
# and agents do it, and where its work products are.
LEVELS = {
    "SYS.1": dict(name="Stakeholder needs", plain="What you asked for, clarified in the interview.",
                  a=["0-triage", "A1-constitution", "A2-interview", "A2i-intake"], roles=["conductor"],
                  files=["01-stakeholder-needs/*", "changes/*", "problems/*"]),
    "SYS.2": dict(name="System requirements", plain="What the vehicle system shall do, per ECU (SYS-nn), in the UC.",
                  a=["A3-sys2", "A3q-lint"], roles=["nivi-uc-writer"], files=["UC", "02-subsystem-requirements/*"]),
    "SYS.3": dict(name="System architecture", plain="Signals, gateway routes and which ECU does what; checked by "
                  "independent reviewers, then approved by you at H1.",
                  a=["A4-sys3", "A4f-interaction", "A4-relint", "A5-review", "A6-plan", "A6s-spec-sim", "A7-readiness", "H1"],
                  roles=["nivi-uc-writer", "nivi-feature-interaction", "nivi-sys-reviewer", "nivi-readiness-reviewer"],
                  files=["UC", "03-system-architecture/**", "04-readiness/*", "90-traceability/trace-v1.md", "approvals.md"]),
    "SWE.1": dict(name="Software requirements", plain="Each team's requirements (SWR-nn), derived from the SYS it owns.",
                  b=["B2-architecture"], roles=["trs-writer", "sw-architect"], files=["10-teams/**/TRS-*.md"]),
    "SWE.2": dict(name="Software architecture", plain="Teams, repos, owned code and the interface contract between them.",
                  b=["B2-architecture"], roles=["sw-architect", "sw-reviewer"],
                  files=["10-teams/packages.yaml", "10-teams/interface-contract.yaml", "10-teams/swe2-architecture.md",
                         "10-teams/reviews/*", "10-teams/handoff.md", "10-teams/shared/facts.md"]),
    "SWE.3": dict(name="Detailed design and code", plain="The builder writes the code until the frozen tests pass; "
                  "a reviewer must approve it.", crew=["build", "review"], roles=["builder", "code-reviewer"],
                  files=["10-teams/*/*/design.md", "10-teams/*/*/reviews/*", "10-teams/*/*/repo-card.md",
                         "10-teams/*/*/handoff*.md"]),
    "SWE.4": dict(name="Unit verification", plain="Test specification first (tests written from the SWRs before the "
                  "code, red); verified only when the same tests are green on the code.", crew=["tests", "red", "build", "review"],
                  roles=["test-writer"],
                  files=["10-teams/*/*/tests.yaml", "10-teams/*/*/harness*.log", "10-teams/*/*/knowledge.md"]),
    "SWE.5": dict(name="Software integration test", plain="The teams' images run together; their interfaces are tested.",
                  b=["B11-integration"], roles=["test-analyst"], files=["20-ecu-integration/**"]),
    "SWE.6": dict(name="Software qualification", plain="Every team package is green against its software requirements.",
                  crew=["done"], roles=[], files=["10-teams/*/*/tests.yaml"]),
    "SYS.4": dict(name="System integration test", plain="The ECUs together on an isolated bench (Zenoh, SOME/IP, CAN).",
                  b=["B13-system"], roles=["system-validator", "test-analyst"], files=["30-system-verification/system-tests/**",
                                                                                         "30-system-verification/runs/**"]),
    "SYS.5": dict(name="System qualification", plain="The feature in the X-Verse runtime with CARLA, against the UC §13 tests.",
                  b=["B14-runtime"], roles=["system-validator"], files=["30-system-verification/demo/**",
                                                                         "30-system-verification/demo-src/**"]),
    "ACC": dict(name="Evidence and acceptance (H2)", plain="Trace audit, evidence and the golden guard; then you accept "
                "or return the result.", b=["B15-docs", "B16-harvest", "B17-audit", "B18-guard", "H2"], roles=[],
                files=["90-traceability/**", "approvals.md"]),
}
VROWS = [("SYS.1", "ACC"), ("SYS.2", "SYS.5"), ("SYS.3", "SYS.4"), ("SWE.1", "SWE.6"), ("SWE.2", "SWE.5"), ("SWE.3", "SWE.4")]


def cached(path, fn):
    """fn(path) memoised on (path, mtime, size)."""
    p = Path(path)
    try:
        s = p.stat()
    except OSError:
        return None
    k = (str(p), fn.__name__)
    hit = CACHE.get(k)
    if hit and hit[0] == (s.st_mtime, s.st_size):
        return hit[1]
    try:
        v = fn(p)
    except Exception:  # noqa: BLE001
        v = None
    CACHE[k] = ((s.st_mtime, s.st_size), v)
    return v


def runs():
    out = []
    for h in HOMES:
        for st in sorted((h / "requests").glob("REQ-*/state.yaml")):
            try:
                rs = yaml.safe_load(st.read_text())
            except Exception:  # noqa: BLE001
                continue
            ws = Path(rs.get("workspace") or "/nonexistent")
            out.append({"id": f"{h.name}:{rs['id']}", "home": str(h), "req": rs["id"], "feature": rs.get("feature"),
                        "title": rs.get("title"), "state": rs.get("state"), "step": rs.get("step"), "uc": rs.get("uc"),
                        "phaseb": (ws / ".phaseb" / "state.yaml").exists(), "ws": str(ws), "reqfile": str(st)})
    return out


# ───────────────────────────── V-model

def verdict(p):
    t = p.read_text(errors="replace")[:6000]
    m = re.search(r"VERDICT:\s*\**\s*(GO|RETURN|APPROVE|REJECT)|Verdict:?\**\s*\**\s*(GO|RETURN|APPROVE|REJECT)", t)
    return (m.group(1) or m.group(2)) if m else None


def uc_counts(p):
    d = uc_tools.parse(p)
    k = {}
    for b in d["blocks"]:
        k[b["kind"]] = k.get(b["kind"], 0) + 1
    return {"kinds": k, "version": d["control"].get("Version"), "status": d["control"].get("Status")}


def tests_count(p):
    return len([x for x in (yaml.safe_load(p.read_text()) or []) if isinstance(x, dict)])


def level_files(ws, pats, uc):
    out = []
    for pat in pats:
        if pat == "UC":
            if uc and uc.exists():
                out.append(uc)
            continue
        out += [x for x in ws.glob(pat) if x.is_file() and x.suffix in (".md", ".yaml", ".yml", ".json", ".log", ".sh",
                                                                         ".txt", ".csv", ".mmd")]
    seen, res = set(), []
    for x in sorted(out, key=lambda f: f.stat().st_mtime, reverse=True):
        if x not in seen:
            seen.add(x)
            res.append({"path": str(x.relative_to(ws)), "kb": round(x.stat().st_size / 1024, 1),
                        "verdict": cached(x, verdict) if "review" in x.name else None})
    return res[:30]


def vmodel(r, st, running, active_step):
    ws = Path(r["ws"])
    rs = yaml.safe_load(Path(r["reqfile"]).read_text()) or {}
    uc = next(iter(sorted(ws.glob("UC-*.md"))), None)
    in_b = r.get("state") in ("building", "done", "closed") or bool(st)
    cur = rs.get("step")
    ci = PHASE_A.index(cur) if cur in PHASE_A else (len(PHASE_A) if in_b else -1)
    pk = st.get("packages") or {}
    phases = [p.get("phase") for p in pk.values()]
    pend = None if running else (st.get("pending") or {}).get("step")   # a running process has moved past it
    out = {}
    for lid, L in LEVELS.items():
        status = "todo"
        if "a" in L:
            idx = [PHASE_A.index(s) for s in L["a"]]
            status = "done" if ci > max(idx) else "active" if cur in L["a"] else "todo"
            if status == "active" and lid == "SYS.3" and cur == "H1":
                status = "waiting"
        elif "b" in L:
            sts = [(st.get("steps") or {}).get(s) for s in L["b"]]
            status = ("done" if all(v == "done" for v in sts) else
                      "waiting" if pend in L["b"] else
                      "active" if (running and active_step in L["b"]) or any(v == "done" for v in sts) else "todo")
            if lid == "SWE.1" and status != "done" and (st.get("loops", {}).get("arch", {}).get("phase") == "arch"):
                status = "todo" if status == "active" else status
        elif "crew" in L and phases:
            order = CREW
            if L["crew"] == ["done"]:
                status = "done" if all(p == "done" for p in phases) else "todo"
            else:
                hi = max(order.index(c) for c in L["crew"])
                lo = min(order.index(c) for c in L["crew"])
                ix = [order.index(p) if p in order else 0 for p in phases]
                status = ("done" if all(i > hi for i in ix) else
                          "waiting" if pend == "B5-crews" and any(lo <= i <= hi for i in ix) else
                          "active" if any(lo <= i <= hi for i in ix) else "todo")
        metric = []
        if lid == "SYS.1":
            n = sum(len(set(re.findall(r"\bSTK-\d+", f.read_text(errors="replace"))))
                    for f in (ws / "01-stakeholder-needs").glob("*.md")) if (ws / "01-stakeholder-needs").exists() else 0
            metric.append(f"{n} stakeholder needs" if n else "interview")
        if lid in ("SYS.2", "SYS.3") and uc:
            c = cached(uc, uc_counts) or {}
            k = c.get("kinds", {})
            metric.append(f"{k.get('SYS', 0)} SYS" if lid == "SYS.2" else f"{k.get('SIG', 0)} signals")
            if lid == "SYS.2":
                metric.append(f"UC v{c.get('version')} {c.get('status')}")
        if lid == "SWE.1":
            n = 0
            for t in ws.glob("10-teams/**/TRS-*.md"):
                c = cached(t, uc_counts)
                n += (c or {}).get("kinds", {}).get("SWR", 0)
            metric.append(f"{n} SWR")
        if lid == "SWE.2" and (ws / "10-teams/packages.yaml").exists():
            try:
                pp = (yaml.safe_load((ws / "10-teams/packages.yaml").read_text()) or {}).get("packages", [])
                metric.append(f"{len(pp)} packages, {sum(1 for p in pp if p.get('in_stage'))} in stage")
            except Exception:  # noqa: BLE001
                pass
        if lid == "SWE.4":
            n = sum(cached(t, tests_count) or 0 for t in ws.glob("10-teams/*/*/tests.yaml"))
            spec = any(CREW.index(p) > CREW.index("red") for p in phases if p in CREW)
            metric.append(f"spec: {n} tests written" if spec else f"spec: {n} tests in progress" if n else "spec: not yet")
            metric.append("results: green" if phases and all(p == "done" for p in phases) else "results: pending (needs the SWE.3 code)")
        if lid == "SWE.3":
            rr = [p.get("review_round", 0) for p in pk.values()]
            if rr and max(rr):
                metric.append(f"review round {max(rr)}")
        runs_ = (st.get("runs") or {})
        if lid in ("SWE.5", "SYS.4"):
            k = "integration" if lid == "SWE.5" else "system"
            rr = runs_.get(k) or []
            if rr:
                metric.append(f"{sum(1 for x in rr if x.get('pass'))}/{len(rr)} runs pass")
        files = level_files(ws, L["files"], uc)
        vs = [f["verdict"] for f in files if f["verdict"]]
        if vs:
            metric.append(f"last review {vs[0]}")
        out[lid] = {"id": lid, "name": L["name"], "plain": L["plain"], "status": status, "metric": " · ".join(metric),
                    "roles": L["roles"], "files": files}
    return {"levels": out, "rows": VROWS}


# ───────────────────────────── overview: the whole journey in plain words, for anyone

ROLE_NAME = {"conductor": "Conductor (your Claude chat)", "nivi-uc-writer": "Spec writer",
             "nivi-feature-interaction": "Feature-interaction analyst", "nivi-sys-reviewer": "System reviewer",
             "nivi-readiness-reviewer": "Readiness reviewer", "nivi-cybersecurity": "Cybersecurity engineer",
             "sw-architect": "Software architect", "trs-writer": "Team requirements writer",
             "sw-reviewer": "Architecture reviewer", "test-writer": "Test writer", "builder": "Builder (writes code)",
             "code-reviewer": "Code reviewer", "test-analyst": "Test analyst", "team-advisor": "Team advisor", "system-validator": "System validator"}
CREW_NAME = {"branch": "prepare branch", "tests": "write tests", "red": "tests fail first", "build": "write code",
             "review": "code review", "done": "done"}
DELIVERY = {"S0": ("Increment S0 · App", "the app only: one team, the core logic"),
            "S1": ("Increment S1 · ECU", "one complete ECU: the app plus its platform teams"),
            "S2": ("Increment S2 · Full simulation", "every ECU of the feature, end to end in X-Verse with CARLA (the release)")}
LADDER = {"S0": ("App", "One slice: the app's core logic"), "S1": ("ECU", "One ECU: everything inside it"),
          "S2": ("Full simulation", "The whole feature in X-Verse")}
STAGES = [
    dict(id="understand", title="Understand the request", lv=["SYS.1"], who=["conductor"],
         a=["0-triage", "A1-constitution", "A2-interview", "A2i-intake"],
         plain="The factory sorts your request (new feature, change or problem) and interviews you until nothing "
               "important is left open."),
    dict(id="spec", title="Write the system specification", lv=["SYS.2", "SYS.3"],
         who=["nivi-uc-writer", "nivi-feature-interaction"], a=["A3-sys2", "A3q-lint", "A4-sys3", "A4f-interaction", "A4-relint"],
         plain="A writer turns your answers into the use-case document (UC): what each ECU shall do, the signals and "
               "the routes between ECUs. A script checks the format; an analyst checks clashes with existing features."),
    dict(id="review", title="Independent reviews and plan", lv=["SYS.3"],
         who=["nivi-sys-reviewer", "nivi-readiness-reviewer"], a=["A5-review", "A6-plan", "A6s-spec-sim", "A7-readiness"],
         plain="Reviewers who did not write the spec check it (GO or RETURN). The plan splits the work into team "
               "packages and increments (S0, S1, S2), and makes the try-out copies of the repos."),
    dict(id="h1", title="You approve the specification (H1)", lv=["SYS.3"], who=[], a=["H1"], human=True,
         plain="Nothing is built until you approve the spec. Your approval freezes it as a baseline."),
    dict(id="design", title="Design the software", lv=["SWE.1", "SWE.2"], who=["sw-architect", "trs-writer", "sw-reviewer"],
         b=["B0-prep", "B2-architecture", "B1-baseline"],
         plain="The architect writes each team's software requirements and the interface contract between teams; a "
               "reviewer checks it; the untouched code is built once to prove the starting point is green."),
    dict(id="build", title="Build and unit-test each team", lv=["SWE.3", "SWE.4", "SWE.6"],
         who=["test-writer", "builder", "code-reviewer"], b=["B5-crews"],
         plain="Per team: a test writer writes the tests first (they must fail), a builder writes code until they pass, "
               "and a code reviewer must approve."),
    dict(id="integrate", title="Integrate the ECU software", lv=["SWE.5"], who=["test-analyst"], b=["B11-integration"],
         plain="The teams' code is built together into the ECU image and run as a whole."),
    dict(id="system", title="Test the ECUs together", lv=["SYS.4"], who=["system-validator", "test-analyst"],
         b=["B13-system"],
         plain="The ECUs run together on an isolated test bench (Zenoh, SOME/IP, CAN) for the system tests."),
    dict(id="runtime", title="Run it in the simulator", lv=["SYS.5"], who=["system-validator"], b=["B14-runtime"],
         plain="The live X-Verse is the virtual ECU bench (v1.5): the feature runs with CARLA, and each team's ECU tests run "
               "on the real stack (sniffers allowed). A failing ECU test goes back to that team's crew."),
    dict(id="accept", title="Evidence and your acceptance (H2)", lv=["ACC"], who=[], human=True,
         b=["B15-docs", "B16-harvest", "B17-audit", "B18-guard", "H2"],
         plain="Scripts collect the evidence, audit the trace from your need down to every test, and prove the deployed "
               "X-Verse was not touched. Then you accept or return the result."),
]
FACTORY_TODO = [
    ("Next increment", "Moving to the next increment is a script command (`phaseb.py widen`), not yet a `/nivi` step."),
    ("Cybersecurity", "The cybersecurity analysis (TARA) is future work; it is not run in the PoC."),
    ("Static analysis for S-CORE", "Static analysis runs for CMake C++ only, so Bazel code (S-CORE) skips it."),
    ("Auditor export", "The ASPICE auditor's Excel and ReqIF export (Polarion, DOORS, DNG) is designed, not built."),
    ("Self-learning", "The journal records every attempt, but no retrospective agent learns from it yet."),
    ("Other PCs", "Portable: install.sh on any machine; machine paths only in config.local.yaml (v0.20, v0.22)."),
]
GLOSSARY = [
    ("Request (REQ)", "One thing you asked for: a new feature, a change, or a problem."),
    ("Use case (UC)", "The specification document of a feature; the single source for everything after it."),
    ("ECU", "One computer in the car (here a real or virtual one), e.g. score-adas, the gateway, the cluster."),
    ("Team package", "The work of one team on one ECU: its requirements, its code folder, its tests."),
    ("Increment S0 / S1 / S2", "One V-model per feature: the specification (SYS.1-SYS.3, H1) is done once; the "
     "software is built and verified in three increments of the same V. S0 App = the app's logic alone, in test "
     "containers. S1 ECU = the app running inside its ECU with its platform teams. S2 Full simulation = every ECU "
     "together in X-Verse with CARLA; S2 is the release."),
    ("SYS / SWE", "The ASPICE levels: SYS = system (vehicle) level, SWE = software level. The V-model tab shows them."),
    ("STK / SYS / SWR", "Needs (STK) from the interview, system requirements (SYS-nn) in the UC, software requirements "
     "(SWR-nn) per team."),
    ("TRS", "A team's requirements document: its SWRs, derived from the SYS the team owns."),
    ("Signal", "A value that travels between ECUs, e.g. the brake request; listed in the UC with its Zenoh key and IDs."),
    ("H1 / H2", "The two moments where you decide: H1 approves the spec, H2 accepts the result."),
    ("Thin system level", "Since v0.7 the spec only says what each ECU does at its boundary (about 3-8 requirements "
     "per ECU); how it does it is in the team requirements."),
    ("Fast lane", "A change inside one team that does not change the spec skips steps 2-4 and goes straight to "
     "the team's tests and code; you still accept it at H2."),
    ("Tests fail first (red)", "Tests are written before the code and must fail; that proves they test something."),
    ("Test bench", "B13: an isolated copy of the ECUs in Docker for the system tests. B14: the live X-Verse itself is the "
     "virtual ECU bench, where each team tests its ECU with the simulation."),
    ("Golden guard", "A check that the deployed X-Verse (your autoverse folder, branches, images) is untouched."),
    ("Trace", "The links from each need to its requirements, code and test results, in both directions."),
    ("Agent / session", "One AI worker with one role and a fresh memory; the Agents tab shows what each one does."),
    ("Tokens", "What the AI reads and writes; they cost your subscription quota."),
]


def flow_of(ws, st):
    """company | increments for a feature: what packages.yaml says, else increments when the run was widened or still
    at S0 / S1 (features from before v0.8), else the factory default."""
    try:
        pky = yaml.safe_load((ws / "10-teams/packages.yaml").read_text()) or {}
    except Exception:  # noqa: BLE001
        pky = {}
    if pky.get("flow"):
        return pky["flow"]
    if st.get("stages") or pky.get("stage") in ("S0", "S1"):
        return "increments"
    try:
        return (yaml.safe_load((HOMES[0] / "config.yaml").read_text()) or {}).get("flow", "company")
    except Exception:  # noqa: BLE001
        return "company"


def stamp(t):
    try:
        return time.strftime("%d %b %H:%M", time.localtime(time.mktime(time.strptime(str(t)[:19], "%Y-%m-%dT%H:%M:%S"))
                                                             - time.timezone))
    except (ValueError, OverflowError):
        return str(t)[:16]


def _epoch(t):
    try:
        return dt.datetime.fromisoformat(str(t).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def step_tasks(evl, alive, repos=(), live=None, ws=None):
    """v0.23.5: task breakdown of the current Phase B step from events.log (scripts and agents), for the Now box.
    Each task: name, status (done | red | running | waiting | todo), detail, secs (duration or running time)."""
    start = max((i for i, ln in enumerate(evl) if re.match(r"\S+ == \S+", ln)), default=None)
    if start is None:
        return []
    step = evl[start].split()[-1]
    cur, t0, tasks, sess = _epoch(evl[start].split()[0]), None, [], {}
    t0 = cur
    for ln in evl[start + 1:]:
        ts, _, rest = ln.partition(" ")
        t = _epoch(ts)
        if rest.startswith("FACTORY ") or rest.startswith("CONDUCTOR "):
            continue
        m = re.match(r"B1 baseline (\S+) @ (\S+): (\w+)", rest)
        if m:
            tasks.append({"name": f"baseline {m.group(1)}", "repo": m.group(1), "status": "done" if m.group(3) == "green" else "red",
                          "detail": f"@ {m.group(2)[:8]} {m.group(3).lower()}", "secs": round(t - t0) if t and t0 else None})
            t0 = t
            continue
        m = re.match(r"LLM (\d+) (\S+) \((\S+)\)\s*(.*?) attempt (\d+)$", rest)
        if m:
            sess[m.group(1)] = len(tasks)
            tasks.append({"n": m.group(1), "sess": "sess:" + m.group(1), "repo": "sess:" + m.group(1)} | {"name": f"{ROLE_NAME.get(m.group(2), m.group(2))}" + (f" · {m.group(4)}" if m.group(4) else ""),
                          "status": "running", "detail": f"{m.group(3)}, attempt {m.group(5)}", "t": t, "secs": None})
            if "/" in (m.group(4) or ""):  # v0.23.7: a crew task: its harness container log can be opened
                for x in tasks[:-1]:
                    if x.get("repo") == "crew:" + m.group(4):
                        x["repo"] = x["sess"]
                tasks[-1]["repo"] = "crew:" + m.group(4)
            t0 = t
            continue
        m = re.match(r"LLM (\d+) \S+ -> (\S+) \[([^\]]*)\]:?\s*(.*)", rest)
        if m and m.group(1) in sess:
            x = tasks[sess.pop(m.group(1))]
            ok = m.group(2).upper() in ("DONE", "GO", "PASS", "GREEN", "APPROVE", "APPROVED", "ACCEPT", "CONTINUE")  # continue: turn cap, resumed
            x.update(status="done" if ok else "red", detail=f"{m.group(2)} · {m.group(3)}" + (f" · {m.group(4)[:140]}" if m.group(4) else ""),
                     secs=round(t - x["t"]) if t and x.get("t") else None)
            t0 = t
            continue
        m = re.match(r"TEAM QUESTION crew:(\S+): (.*)", rest)
        if m:
            tasks.append({"name": f"needs you: {m.group(1)}", "repo": evkey(ts, rest), "status": "waiting",
                          "detail": "question on the Overview (Questions from the teams): " + m.group(2)[:160], "secs": None})
            t0 = t
            continue
        m = re.match(r"TEAM DECISION crew:(\S+) -> (.*)", rest)
        if m:
            for x in tasks:
                if x["status"] == "waiting" and x["name"] == f"needs you: {m.group(1)}":
                    x.update(status="done", detail=f"you answered: {m.group(2)[:160]}")
            t0 = t
            continue
        m = re.match(r"HUMAN NODE (\S+): (.*)", rest)
        if m:
            tasks.append({"name": f"needs you: {m.group(1)}", "repo": evkey(ts, rest), "status": "waiting", "detail": m.group(2)[:200], "secs": None})
            t0 = t
            continue
        if rest and not rest.startswith("=="):
            bad = re.search(r"\b[1-9]\d* errors?\b|\bFAIL\b|attempt failed|tests defective|\bERROR\b", rest)  # a scripted check that failed
            tasks.append({"name": rest[:90], "repo": evkey(ts, rest), "status": "red" if bad else "done", "detail": rest[90:250], "secs": round(t - t0) if t and t0 else None})
            t0 = t
    now = time.time()
    if step == "B1-baseline":
        seen = {x["name"][9:] for x in tasks if x["name"].startswith("baseline ")}
        todo = [r for r in repos if r not in seen]
        if alive and todo and not any(x["status"] == "waiting" for x in tasks):
            tasks.append({"name": f"baseline {todo[0]}", "repo": todo[0], "status": "running", "detail": "docker build + unit tests, unchanged repo",
                          "secs": round(now - t0) if t0 else None})
            todo = todo[1:]
        tasks += [{"name": f"baseline {r}", "repo": "info:todo", "status": "todo", "detail": "", "secs": None} for r in todo]
    for x in tasks:
        if x["status"] == "running" and x.get("t") and x.get("n") and live is not None and x["n"] not in live:
            x.update(status="red", secs=None, detail=x["detail"] + " · ended without a result (session process stopped)")
        if x["status"] == "running" and x.get("t"):
            x["secs"] = round(now - x["t"]) if alive else None
            if not alive:
                x["status"] = "red"
                x["detail"] += " · stopped"
        x.pop("t", None)
        x.pop("n", None)
    if ws is not None and alive and step and step != "B1-baseline":
        # v0.23.9: Phase B's own scripted work has no event line while it runs; show it so the board never looks idle
        busy = {x.get("repo") for x in tasks if x["status"] == "running"}
        ac = agent_checks(ws)
        for x in tasks:
            tg = x.get("repo", "")[5:] if x.get("repo", "").startswith("crew:") else ""
            tg = "dev-" + re.sub(r"[^a-z0-9]+", "-", tg.lower()).strip("-") if tg else ""
            if x["status"] == "running" and tg in ac:
                x["detail"] += f" · running the tests now (harness check, {round(ac[tg] / 60)} min; no tokens while it waits)"
        for h in phaseb_scripts(ws):
            pk = h.get("pkg") or next((k for k in pkg_keys(ws) if "dev-" + re.sub(r"[^a-z0-9]+", "-", k.lower()).strip("-") == h["tag"]), h["tag"])
            if "crew:" + pk in busy:
                continue
            for x in tasks:
                if x.get("repo") == "crew:" + pk:
                    x["repo"] = x.get("sess") or "info:older"
            what = {"quality": "static code analysis of the package (Phase B, no agent; one result line when it ends)",
                    "sa": "static code analysis of the package (Phase B, no agent; one result line when it ends)"}.get(
                h["kind"], "Phase B re-runs the build and every test of the package in a clean container, no agent")
            if h.get("wait"):     # v0.23.23: queued behind another heavy run (one at a time on the machine)
                what = (f"waiting for the heavy test slot: {h['wait'].get('held_by') or 'another heavy run'} runs now; "
                        "heavy runs take turns so timing-sensitive tests are not starved of CPU")
            tasks.append({"name": f"Harness {h['kind']} (factory, Docker) · {pk}" + (" · waiting for the heavy test slot" if h.get("wait") else ""),
                          "repo": "crew:" + pk, "status": "waiting" if h.get("wait") else "running",
                          "detail": what,
                          "secs": h["secs"]})
        hb = heartbeat_of(ws)        # v0.23.19: what each team does now, written by Phase B itself every 15 s
        for t_ in (hb or {}).get("teams") or []:
            pk = t_.get("pkg")
            if not pk or any(x["status"] == "running" and pk in x["name"] for x in tasks):
                continue
            w = t_.get("what") or ""
            if re.search(r" session \d{3} ", w) and not any(f" {n} " in w for n in (live or ())):
                w = "Phase B scripted work (git, checks, hand-over)"    # the session ended; Phase B continues
            tasks.append({"name": f"{pk}: {w[:110]}", "repo": "crew:" + pk, "status": "running",
                          "detail": "reported by Phase B's heartbeat", "secs": t_.get("secs")})
        if not any(x["status"] in ("running", "waiting") for x in tasks):
            tasks.append({"name": "Phase B scripted work", "repo": "info:scripted", "status": "running",
                          "detail": "commits, test checks and the next hand-over between agents (no agent session)", "secs": None})
    for x in tasks:
        x.pop("sess", None)
    return tasks


def evkey(ts, rest):
    """v0.23.14: key of a scripted task row = its events.log line (timestamp + short hash)."""
    return f"ev:{ts}:{hashlib.md5(rest.encode()).hexdigest()[:8]}"


INFO = {"todo": "Not started yet: Phase B runs it after the tasks above.",
        "older": "An earlier run of this package: the factory's own harness run (Docker) shown below replaces it; "
                 "see Activity for its result line.",
        "conductor": "Phase B is paused on purpose: the conductor runs scripted work (measurements, fixes, a release switch) "
                     "and restarts Phase B itself when it is done. Its steps and progress are logged as CONDUCTOR lines in Activity.",
        "scripted": "Phase B is doing its own scripted work between two agent sessions: commits, test checks and the "
                    "hand-over to the next agent. It writes one line to Activity when it finishes; nothing to show until then."}


def session_log(ws, num, n):
    """v0.23.14: readable tail of one Phase B agent session (its stream transcript), for a task row."""
    base = Path(ws) / ".phaseb" / "logs"
    st = sorted(base.glob(f"{num}-*.stream.jsonl"))
    out = {"repo": f"agent session {num}", "source": None, "lines": [], "current": None, "note": ""}
    if not st:
        oj = sorted(base.glob(f"{num}-*.out.json"))
        out["note"] = "No transcript was kept for this session." if not oj else "Only the final answer was kept:"
        if oj:
            try:
                out["lines"] = (json.loads(oj[0].read_text()).get("result") or "").splitlines()[-n:]
            except ValueError:
                pass
        return out
    p = st[0]
    out["repo"] = f"agent session {p.name.split('.')[0]}"
    items = render(p).get("items") or []
    L = []
    for it in items:
        k, t = it.get("k"), (it.get("t") or "").rstrip()
        if not t:
            continue
        if k == "run":
            L.append("$ " + t.splitlines()[0][:220])
        elif k in ("out", "err"):
            tl = t.splitlines()
            L += [("  ! " if k == "err" else "  ") + x[:220] for x in tl[:4]] + ([f"  … ({len(tl) - 4} more lines)"] if len(tl) > 4 else [])
        elif k == "end":
            L.append("── " + t)
        elif k == "user":
            L.append("» " + t.splitlines()[0][:220])
        else:
            L += ["› " + x[:400] if i == 0 else "  " + x[:400] for i, x in enumerate(t.splitlines()) if x.strip()]
    alive = num in live_llm(Path(ws))
    out["source"] = ("live transcript · the agent is working now" if alive else
                     f"transcript · {time.strftime('%H:%M', time.localtime(p.stat().st_mtime))}")
    out["lines"] = L[-n:] or ["(no output)"]
    if not L:
        out["note"] = "Starting… the agent has not written its first line yet." if alive else "This session ended before its first message."
    return out


def event_log(rid, ws, key, n):
    """v0.23.14: content behind a scripted task row: the file the step wrote (testlint report, harness log, review),
    else the full event line."""
    ts, h = key[3:-9], key[-8:]
    line = next((ln for ln in reversed((Path(ws) / ".phaseb" / "events.log").read_text(errors="replace").splitlines())
                 if ln.startswith(ts + " ") and hashlib.md5(ln.partition(" ")[2].encode()).hexdigest()[:8] == h), None)
    if not line:
        return {"error": "This event is no longer in the event log."}
    rest = line.partition(" ")[2]
    kind = rest.split()[0]
    m = re.search(r"\s(\S+/\S+?):", rest)
    pkg = m.group(1) if m else None
    out = {"repo": kind, "source": "event", "lines": [line], "current": None, "note": ""}
    if pkg and kind == "TL":
        st = re.search(r"testlint \((\w+)\)", rest)
        f = Path(ws) / "10-teams" / pkg / "evidence" / f"testlint-{st.group(1) if st else 'review'}.txt"
        if f.exists():
            out.update(repo=f"testlint · {pkg}", source=f"{f.name} · {time.strftime('%H:%M', time.localtime(f.stat().st_mtime))}",
                       lines=[line, ""] + f.read_text(errors="replace").splitlines()[-n:])
            out["note"] = "The report file keeps the latest testlint run of this stage; an earlier row shows the same file."
    elif pkg and kind in ("C3", "C4", "C2c", "C7"):
        x = task_log(rid, "crew:" + pkg, n)
        if x.get("lines"):
            x["lines"] = [line, ""] + x["lines"]
            x["note"] = "Phase B's own harness run of this package (latest log)." + (" " + x["note"] if x.get("note") and "No harness" not in x["note"] else "")
            return x
    elif pkg and kind == "C4b":
        rv = sorted((Path(ws) / "10-teams" / pkg / "reviews").glob("*"), key=lambda q: q.stat().st_mtime)
        if rv:
            out.update(repo=f"code review · {pkg}", source=f"{rv[-1].name}",
                       lines=[line, ""] + rv[-1].read_text(errors="replace").splitlines()[-n:])
            out["note"] = "The review that sent the work back (latest review file of this package)."
    if out["lines"] == [line]:
        out["note"] = "Phase B step without a separate log: the line above is everything it recorded."
    return out


def conductor_job(d):
    """v0.24.2: a conductor job working while Phase B is paused (.phaseb/conductor.json {pid, what, steps, next,
    since}); shown only while its process is alive, so a paused factory with work going on never looks stopped."""
    f = Path(d) / "conductor.json"
    try:
        j = json.loads(f.read_text())
        if conductor_job_mod.keeper_alive(j["pid"], j.get("start")):     # P-005 review: never a reused pid
            j["secs"] = round(time.time() - float(j.get("since") or f.stat().st_mtime))
            return j
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def conductor_tasks(d):
    j = conductor_job(d)
    if not j:
        return []
    return [{"name": f"Conductor: {j.get('what', 'working')}", "repo": "info:conductor", "status": "running",
             "detail": "Phase B is paused on purpose while the conductor works (scripts, no agent, no tokens). Steps: "
                       + " → ".join(j.get("steps") or []) + (f". Then: {j['next']}" if j.get("next") else ""),
             "secs": j.get("secs")}]


def heartbeat_of(ws):
    """v0.23.19: .phaseb/heartbeat.json (Phase B watchdog) with its age in seconds, or None."""
    f = Path(ws) / ".phaseb" / "heartbeat.json"
    try:
        hb = json.loads(f.read_text())
        hb["age"] = round(time.time() - f.stat().st_mtime)
        return hb
    except (OSError, ValueError):
        return None


def pkg_keys(ws):
    try:
        return [p["key"] for p in (yaml.safe_load((Path(ws) / "10-teams/packages.yaml").read_text()) or {}).get("packages") or [] if p.get("key")]
    except Exception:  # noqa: BLE001
        return []


def phaseb_scripts(ws):
    """v0.23.9: the scripted work Phase B runs itself right now (no agent): harness checks / builds of a crew in
    Docker, read from the process table. [{pkg_tag, kind, secs}]"""
    tag, out = f"{ws}/", []
    try:
        ps = subprocess.run(["ps", "-eo", "pid=,etimes=,args="], capture_output=True, text=True, timeout=5).stdout
    except Exception:  # noqa: BLE001
        return out
    for ln in ps.splitlines():
        if "harness.py" not in ln or tag not in ln or ln.split(None, 2)[2].startswith(("/bin/sh", "sh ")) or "claude" in ln \
                or "/tmp/nivi-check-" in ln:          # an agent's own check, not Phase B's
            continue
        m = re.search(r"--tag (\S+)", ln)
        k = re.search(r"harness\.py (\w+)", ln)
        hp = re.search(re.escape(f"{ws}/10-teams/") + r"(\S+?)/harness\.yaml", ln)   # v0.23.18b: quality / sa runs have no --tag
        w = heavy_wait(ln.split()[0])
        out.append({"tag": m.group(1) if m else "", "pkg": hp.group(1) if hp else None,
                    "kind": k.group(1) if k else "check", "secs": int(ln.split()[1]), "wait": w})
    return out


def heavy_wait(pid):
    """v0.23.23: a harness run waiting for the host-wide heavy test slot: {held_by, since} or None."""
    f = Path.home() / ".cache" / "nivi" / "heavy-wait" / f"{pid}.json"
    try:
        if Path(f"/proc/{pid}").exists():
            return json.loads(f.read_text())
    except (OSError, ValueError):
        pass
    return None


def agent_checks(ws):
    """v0.23.11: harness checks an agent runs itself (out to /tmp/nivi-check-*): {tag: seconds running}."""
    out = {}
    try:
        ps = subprocess.run(["ps", "-eo", "etimes=,args="], capture_output=True, text=True, timeout=5).stdout
    except Exception:  # noqa: BLE001
        return out
    for ln in ps.splitlines():
        if "harness.py check" in ln and f"{ws}/" in ln and "/.phaseb/crews/" not in ln and not ln.split(None, 1)[1].startswith(("/bin/", "sh ")):
            m = re.search(r"--tag (\S+)", ln)
            if m:
                out[m.group(1)] = max(out.get(m.group(1), 0), int(ln.split()[0]))
    return out


def live_llm(ws):
    """v0.23.8: numbers (NNN) of the Phase B LLM sessions whose claude process is alive now. A session is shown
    as running only then: a session that died without its result line is 'ended without a result', not running."""
    tag, out = f"{ws}/.phaseb/logs/", set()
    for c in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            a = c.read_bytes()
        except OSError:
            continue
        if tag.encode() in a and b"claude" in a:
            m = re.search(re.escape(tag).encode() + rb"(\d{3})-", a)
            if m:
                out.add(m.group(1).decode())
    return out


def task_log(rid, repo, n=200):
    """v0.23.6: log lines of one scripted task (B1 baseline of a repo), read-only: the live test container
    (docker logs + the pytest test it is on) while it runs, else the saved harness logs."""
    r = next((x for x in runs() if x["id"] == rid), None)
    if r and (repo or "").startswith("info:"):
        return {"repo": "", "source": None, "lines": [], "current": None, "note": INFO.get(repo[5:], "")}
    if r and re.fullmatch(r"sess:\d{3}", repo or ""):
        return session_log(r["ws"], repo[5:], n)
    if r and re.fullmatch(r"ev:[\w:+.-]{10,40}:[0-9a-f]{8}", repo or ""):
        return event_log(rid, r["ws"], repo, n)
    if not r or not re.fullmatch(r"(crew:)?[\w./-]{1,120}", repo or "") or ".." in repo:
        return {"error": "unknown run or repo"}
    crew = repo.startswith("crew:")
    if crew:  # v0.23.7: a crew's harness checks run in crews/dev-<pkg>/{build,red}-N (mounted as /out)
        d = Path(r["ws"]) / ".phaseb" / "crews" / ("dev-" + re.sub(r"[^a-z0-9]+", "-", repo[5:].lower()).strip("-"))
    else:
        d = Path(r["ws"]) / ".phaseb" / "baseline" / repo.replace("/", "-")
    out = {"repo": repo[5:] if crew else repo, "source": None, "lines": [], "current": None, "note": ""}
    try:
        ps_ = subprocess.run(["docker", "ps", "--format", "{{.ID}}\t{{.Image}}"], capture_output=True, text=True, timeout=5).stdout
        ids, own = [ln.split("\t")[0] for ln in ps_.splitlines()], []
        if crew:   # v0.23.11: an agent's own `harness.py check` writes to /tmp/nivi-check-*: match the crew's image tag
            ctag = ":" + d.name
            own = [ln.split("\t")[0] for ln in ps_.splitlines() if ln.split("\t")[-1].endswith(ctag)]
            ids = own + [i for i in ids if i not in own]
        for cid in ids:
            mts = subprocess.run(["docker", "inspect", "-f", "{{range .Mounts}}{{.Source}}\n{{end}}", cid],
                                 capture_output=True, text=True, timeout=5).stdout.split()
            agent_run = crew and any(m.startswith("/tmp/nivi-check-") for m in mts) and cid in own
            if str(d) in mts or any(m.startswith(str(d) + "/") for m in mts) or agent_run:
                lg = subprocess.run(["docker", "logs", "--tail", str(n), cid], capture_output=True, text=True, timeout=10)
                out.update(source=f"live container {cid[:12]}" + (" · the agent's own test run (it waits for the result, "
                           "so no tokens are spent meanwhile)" if agent_run else ""), lines=(lg.stdout + lg.stderr).splitlines()[-n:])
                cur = subprocess.run(["docker", "exec", cid, "sh", "-c", "ls -t /tmp/pytest-of-*/*/ 2>/dev/null | sed -n 2p"],
                                     capture_output=True, text=True, timeout=5).stdout.strip()
                out["current"] = cur or None
                if not out["lines"]:
                    out["note"] = "The tests print their summary at the end (pytest -q output is buffered); the line above shows the test running now."
                return out
    except Exception:  # noqa: BLE001
        pass
    logs = sorted(d.glob("*/*.log" if crew else "*.log"), key=lambda x: x.stat().st_mtime) if d.exists() else []
    if logs:
        lf = logs[-1]
        out.update(source=f"{lf.parent.name + '/' if crew else ''}{lf.name} · {time.strftime('%H:%M', time.localtime(lf.stat().st_mtime))}",
                   lines=lf.read_text(errors="replace").splitlines()[-n:])
        if crew:
            out["note"] = "No harness container is running for this crew now (the agent is reading or writing code); shown: its last harness log."
        elif subprocess.run(["pgrep", "-f", f"harness.py build .*--clone .*/{repo}$"], capture_output=True).returncode == 0:
            out["note"] = "The image is being built now; Docker build output is saved when the build ends. Shown: the previous log."
    else:
        out["note"] = "No log yet. If the image is being built, its output is saved when the build ends."
    return out


def package_stages(ws, cur_stage, history):
    """[(package, delivery stage)]. A package belongs to the stage that `phaseb.py widen` added it in (history), the
    first stage if it was in stage from the start; a package not in stage yet goes to the stage the architect noted
    ('# S2' next to in_stage: false), else S1 if it shares an ECU with the S0 slice, else S2."""
    f = ws / "10-teams/packages.yaml"
    if not f.exists():
        return []
    try:
        pk = (yaml.safe_load(f.read_text()) or {}).get("packages") or []
    except Exception:  # noqa: BLE001
        return []
    marks = re.findall(r"in_stage:\s*(true|false)[^\n#]*(?:#\s*(S\d))?", f.read_text())
    added = {k: h["to"] for h in history or [] for k in h.get("added") or []}
    first = (history or [{}])[0].get("from") or cur_stage
    slice_ecus = {p.get("ecu") for p in pk if p.get("in_stage") and p["key"] not in added}
    out = []
    for i, p in enumerate(pk):
        if p.get("in_stage"):
            s = added.get(p["key"], first)
        elif cur_stage == "S2":
            s = "out"          # not in stage at the last increment: deferred by a PO scope decision
        elif i < len(marks) and marks[i][1]:
            s = marks[i][1]
        else:
            s = "S1" if cur_stage == "S0" and p.get("ecu") in slice_ecus else "S2"
        out.append((p, s))
    return out


def latest_verdict(ws, pat):
    fs = sorted(ws.glob(pat), key=lambda x: int((re.findall(r"\d+", x.stem) or [0])[-1]))
    return (cached(fs[-1], verdict), len(fs)) if fs else (None, 0)


def phase_a_index(step, in_b=False):
    """Index of a request step in PHASE_A. v0.23.3: a step the board does not list (a newer factory step such as
    A6s-spec-sim) maps to the last listed step with the same A<n> number instead of 'before step 1'."""
    if step in PHASE_A:
        return PHASE_A.index(step)
    if in_b:
        return len(PHASE_A)
    m = re.match(r"(A\d+)", step or "")
    hits = [i for i, s in enumerate(PHASE_A) if m and re.match(m.group(1) + r"\D", s)]
    return hits[-1] if hits else -1


def current_error(st, ws):
    """v0.26.1: the run's error only while it is the newest thing that happened: a later run start ('FACTORY exec' /
    '== <step>' in events.log) means it was fixed and the run went on (the board kept showing a fixed crash)."""
    e = st.get("error")
    if not e:
        return None
    try:
        lines = (Path(ws) / ".phaseb" / "events.log").read_text(errors="replace").splitlines()[-400:]
    except OSError:
        return e
    at = str(e.get("at", ""))
    for ln in reversed(lines):
        ts = ln.split(" ", 1)[0]
        if ts <= at:
            break
        if " FACTORY exec " in ln or " == " in ln:
            return None
    return e


def overview(r, st, running, current, events, vm):
    ws = Path(r["ws"])
    rs = yaml.safe_load(Path(r["reqfile"]).read_text()) or {}
    cur = rs.get("step") or ""
    eff = "A3-sys2" if cur.startswith("CR-") else cur
    in_b = bool(st) or rs.get("state") in ("building", "verifying", "H2", "baselined", "done", "closed")
    ci = phase_a_index(eff, in_b)
    steps = st.get("steps") or {}
    pend = None if running else (st.get("pending") or {}).get("step")
    active_step = None
    for ln in events:
        m = re.match(r"\S+ == (\S+)", ln)
        if m:
            active_step = m.group(1)
    appr = rs.get("approvals") or []
    hist = rs.get("history") or []
    uc = next(iter(sorted(ws.glob("UC-*.md"))), None)
    ucc = (cached(uc, uc_counts) or {}) if uc else {}
    kinds = ucc.get("kinds", {})
    lv = vm["levels"]
    cfg_stage, flow = "S0", None
    try:
        pky = yaml.safe_load((ws / "10-teams/packages.yaml").read_text()) or {}
        cfg_stage, flow = pky.get("stage") or cfg_stage, pky.get("flow")
    except Exception:  # noqa: BLE001
        pass
    flow = flow or flow_of(ws, st)
    pst = package_stages(ws, cfg_stage, st.get("stages"))
    pk_state = st.get("packages") or {}
    sys_res = {}
    for ln in events:
        m = re.match(r"\S+ B13 (SYS-T-\d+): (PASS|FAIL)", ln)
        if m:
            sys_res[m.group(1)] = m.group(2)
    rows_rt = (st.get("runtime") or {}).get("rows") or ((st.get("runs") or {}).get("system") or [{}])[-1].get("not_run_runtime") or []
    # v0.28.4 (REQ-002 board audit): the live verdicts of B14 (driven scenarios + live system rows) count too; before,
    # the board said "1 of 8 passed, 7 not run" after a live run with 3 PASS and 2 FAIL
    rt_ = st.get("runtime") or {}
    for k, v in {**(rt_.get("scenarios") or {}), **(rt_.get("system_rows") or {})}.items():
        if str(v).upper() in ("PASS", "FAIL"):
            sys_res[k] = str(v).upper()
    not_run = [t for t in rows_rt if t not in sys_res]
    sys_total = len(set(sys_res) | set(rows_rt))
    sys_pass = sum(1 for v in sys_res.values() if v == "PASS")
    n_swr = sum((cached(t, uc_counts) or {}).get("kinds", {}).get("SWR", 0) for t in ws.glob("10-teams/**/TRS-*.md"))
    n_tests = sum(cached(t, tests_count) or 0 for t in ws.glob("10-teams/*/*/tests.yaml"))
    in_stage = [p for p, s in pst if p.get("in_stage")]
    built = [p for p in in_stage if (pk_state.get(p["key"]) or {}).get("phase") == "done"]

    def span(stg):
        names = set(stg.get("a", []) + stg.get("b", []))
        ts = [h["at"] for h in hist if h.get("step") in names or (stg["id"] == "spec" and str(h.get("step", "")).startswith("CR-"))]
        return f"{stamp(min(ts))} → {stamp(max(ts))}" if ts else ""

    def result(sid, status):
        if sid == "understand":
            return lv["SYS.1"]["metric"]
        if sid == "spec":
            return (f"{kinds.get('SYS', 0)} system requirements · {kinds.get('SIG', 0)} signals · UC v{ucc.get('version')}"
                    if uc else "")
        if sid == "review":
            a5, n5 = latest_verdict(ws, "04-readiness/review-A5-r*.md")
            a7, n7 = latest_verdict(ws, "04-readiness/review-A7-r*.md")
            out = []
            if n5:
                out.append(f"system review {a5 or '?'} after {n5} round(s)")
            if n7:
                out.append(f"readiness review {a7 or '?'} after {n7} round(s)")
            if pst:
                out.append(f"plan: {len(pst)} team packages")
            return " · ".join(out)
        if sid == "h1":
            h = [a for a in appr if a.get("gate") == "H1"]
            return f"approved v{h[-1].get('version')} by {h[-1].get('by')} on {stamp(h[-1].get('at'))}" if h else ""
        if sid == "design":
            v, n = latest_verdict(ws, "10-teams/reviews/review-B3-r*.md")
            return (f"{n_swr} software requirements · {len(pst)} team packages, {len(in_stage)} in this delivery"
                    + (f" · architecture review {v} (round {n})" if n else ""))
        if sid == "build":
            if not in_stage:
                return ""
            rv = [cached(Path(x["last_review"]), verdict) for x in pk_state.values() if x.get("last_review")
                  and Path(x["last_review"]).exists()]
            return (f"{len(built)} of {len(in_stage)} team package(s) of this delivery green · {n_tests} tests written"
                    + (f" · code review {rv[-1]}" if rv and rv[-1] else ""))
        if sid == "integrate":
            rr = (st.get("runs") or {}).get("integration") or []
            ok = [i for i, x in enumerate(rr) if x.get("pass")]
            return (f"PASS on run {ok[-1] + 1} of {len(rr)}" if ok else f"{len(rr)} run(s), none passed yet") if rr else ""
        if sid == "system":
            return (f"{sys_pass} of {sys_total} system tests passed (bench + live)"
                    + (f" · {sum(1 for v in sys_res.values() if v == 'FAIL')} FAIL" if 'FAIL' in sys_res.values() else "")) if sys_res else ""
        if sid == "runtime":
            rt = st.get("runtime") or {}
            if rt.get("status"):
                sc_ = rt.get("scenarios") or {}
                sr_ = rt.get("system_rows") or {}
                return (f"live: {sum(1 for v in sc_.values() if v == 'PASS')}/{len(sc_)} scenarios PASS"
                        + (f" · system rows {', '.join(k + ' ' + str(v) for k, v in sorted(sr_.items()))}" if sr_ else "")
                        + f" · B14 {rt['status']}" + (" · demo written, not run" if st.get("demo") else ""))
            return ""
        if sid == "accept":
            h = [a for a in appr if a.get("gate") == "H2"]
            gl = [ln for ln in events if "GOLDEN GUARD PASS" in ln or "GOLDEN GUARD FAIL" in ln]
            g = bool(gl) and "GOLDEN GUARD PASS" in gl[-1]      # v0.28.4: the latest guard result, not any old PASS
            return " · ".join(x for x in [
                f"{len(st.get('trace_gaps') or [])} trace gaps" if "trace_gaps" in st else "",
                "golden guard PASS" if g else ("golden guard FAIL" if gl else ""),
                f"accepted by {h[-1].get('by')} on {stamp(h[-1].get('at'))}" if h else ""] if x)
        return ""

    stages = []
    for i, S in enumerate(STAGES, 1):
        if "a" in S:
            idx = [PHASE_A.index(s) for s in S["a"]]
            status = "done" if ci > max(idx) else "active" if eff in S["a"] else "todo"
            if S["id"] == "h1" and status == "active":
                status = "waiting"
        else:
            sv = [steps.get(s) for s in S["b"]]
            status = ("done" if all(v == "done" for v in sv) else "waiting" if pend in S["b"] else
                      "active" if (running and active_step in S["b"]) or any(v == "done" for v in sv) else "todo")
        if S["id"] == "runtime" and status == "done" and str((st.get("runtime") or {}).get("status", "")).startswith("not run"):
            status = "skipped"
        if S["id"] == "build" and status == "done" and len(built) < len(in_stage):
            status = "partial"     # v0.28.4: deferred packages (not in this delivery) are listed under Missing, not here
        files = []
        for l in S["lv"]:
            files += [f for f in lv[l]["files"] if f not in files]
        res = result(S["id"], status)
        if status == "todo" and res and S["id"] not in ("build",):
            res = "last increment: " + res
        stages.append({"n": i, "id": S["id"], "title": S["title"], "plain": S["plain"], "human": S.get("human", False),
                       "who": [ROLE_NAME.get(w, w) for w in S["who"]], "roles": S["who"], "levels": S["lv"],
                       "status": status, "result": res, "when": span(S), "files": files[:20]})

    deliveries = []
    order = ["S0", "S1", "S2"]
    ci_stage = order.index(cfg_stage) if cfg_stage in order else 0
    for code in order:
        ps = [p for p, s in pst if s == code]
        if not ps:
            continue
        name, what = DELIVERY[code]
        when = "done" if order.index(code) < ci_stage else "current" if code == cfg_stage else "next"
        deliveries.append({"code": code, "name": name, "what": what, "current": code == cfg_stage, "when": when, "packages": [
            {"ecu": p.get("ecu"), "team": p.get("team"), "sys": len(p.get("sys") or []), "repo": p.get("repo"),
             "state": ("built" if (pk_state.get(p["key"]) or {}).get("phase") == "done" else
                       CREW_NAME.get((pk_state.get(p["key"]) or {}).get("phase"), "queued") if p.get("in_stage")
                       else "not started")} for p in ps]})

    # development stage ladder: S0 app -> S1 ECU -> S2 full simulation (cumulative: each stage contains the one before)
    ladder, acc = [], []
    h2s = [a for a in appr if a.get("gate") == "H2"]
    left = {h.get("from"): h.get("at") for h in st.get("stages") or []}
    slice_pk = [p for p, s_ in pst if s_ == "S0"]
    core_ecu = (slice_pk[0].get("ecu") if slice_pk else None) or (pst[0][0].get("ecu") if pst else "the ECU")
    rt_rows = (st.get("runtime") or {}).get("rows") or not_run
    for code in order:
        ps_ = [p for p, s_ in pst if s_ == code]
        acc += ps_
        if not ps_ and code != "S2":
            continue
        dd = next((d for d in deliveries if d["code"] == code), None)
        when = dd["when"] if dd else ("next" if order.index(code) > ci_stage else "current")
        done_n = sum(1 for p in acc if (pk_state.get(p["key"]) or {}).get("phase") == "done")
        ecus = sorted({p.get("ecu") for p in acc})
        teams = [f"{p.get('team')}" for p in ps_]
        if code == "S0":
            built = f"The app on {core_ecu} only: {', '.join(teams)} — the decision logic, nothing else"
            tested = "The app's logic against a stub middleware, plus recorded inputs played back into it"
            where = "Factory test containers only"
        elif code == "S1":
            built = (f"Everything inside {core_ecu}: the app plus {', '.join(teams)}, so the app really runs in the ECU")
            tested = f"{core_ecu} as a whole, with the feature's network messages sent straight into it"
            where = f"The {core_ecu} container on an isolated test network"
        else:
            built = f"Every ECU the feature touches: {', '.join(ecus)}"
            tested = (f"End to end in X-Verse: CARLA scenario → sensors → decision → actuation → driver display"
                      + (f" ({len(rt_rows)} runtime tests)" if rt_rows else ""))
            where = "The full X-Verse stack with CARLA (the deployed stack stopped)"
        acc_at, unaccepted = None, False
        if when == "done":
            # accepted only by an H2 approval given while this increment was the current one
            i_ = order.index(code)
            t_in = left.get(order[i_ - 1], "") if i_ else ""
            t_out = left.get(code) or "9999"
            mine = [a for a in h2s if str(t_in) < str(a.get("at")) <= str(t_out)]
            acc_at = stamp(mine[-1]["at"]) if mine else None
            unaccepted = not mine
        elif when == "current" and (rs.get("step") == "H2-approved" or rs.get("state") == "baselined") and h2s:
            when, acc_at = "done", stamp(h2s[-1]["at"])
        ladder.append({"code": code, "short": LADDER[code][0], "title": LADDER[code][1], "when": when,
                       "built": built, "tested": tested, "where": where, "accepted": acc_at, "unaccepted": unaccepted,
                       "progress": [done_n, len(acc)] if ps_ else None, "ecus": ecus})
    cur_l = next((x for x in ladder if x["when"] == "current"), None) or (ladder[-1] if ladder else None)
    # one V-model: steps 1-4 (SYS.1-SYS.3, H1) run once; steps 5-10 are filled once per increment of the same V
    # (increments flow) or once for all ECUs in parallel (company flow)
    company = None
    if flow == "company":
        so = st.get("ecu_signoff") or {}
        ecus = {}
        for p, s_ in pst:
            if s_ == "out":
                continue
            e = ecus.setdefault(p.get("ecu"), {"ecu": p.get("ecu"), "teams": [], "done": 0, "total": 0})
            ph = (pk_state.get(p["key"]) or {}).get("phase")
            e["teams"].append({"team": p.get("team"), "phase": CREW_NAME.get(ph, "queued") if ph != "done" else "built"})
            e["total"] += 1
            e["done"] += ph == "done"
        for e in ecus.values():
            sg = so.get(e["ecu"]) or {}
            e["status"] = ("signed" if sg.get("pass") else "red" if sg and not sg.get("pass") else
                           "built" if e["done"] == e["total"] else "building" if any(t["phase"] != "queued" for t in e["teams"])
                           else "todo")
            e["signoff"] = stamp(sg["at"]) if sg.get("at") else None
        sysv = [x for x in stages if x["id"] in ("integrate", "system", "runtime")]
        company = {"ecus": sorted(ecus.values(), key=lambda e: e["ecu"]),
                   "spec": "done" if all(x["status"] == "done" for x in stages if "once" in x or x["n"] <= 4) else "current",
                   "system": ("done" if all(x["status"] in ("done", "skipped") for x in sysv) else
                              "current" if any(x["status"] not in ("todo",) for x in sysv) else "next"),
                   "h2": next((x["status"] for x in stages if x["id"] == "accept"), "todo")}
    for S, stg in zip(STAGES, stages):
        if "a" in S:
            stg["once"] = True
            continue
        if flow == "company":
            continue
        stg["per"] = [{"code": x["code"], "status": "done" if x["when"] == "done" else
                       stg["status"] if x["when"] == "current" else "todo"} for x in ladder]

    missing = []
    if st.get("pending") and not running:
        missing.append({"sev": "you", "title": "Waiting for your answer", "text": st["pending"].get("question", ""),
                        "how": f"/nivi resume {r['req']}"})
    for d in deliveries:
        if d["when"] == "next":
            n = sum(p["sys"] for p in d["packages"])
            ecus = sorted({p["ecu"] for p in d["packages"]})
            missing.append({"sev": "scope", "title": f"{d['name']} ({d['code']}) not built yet",
                            "text": f"{len(d['packages'])} team packages, {n} system requirements, on {', '.join(ecus)}. "
                                    f"{d['what'][0].upper() + d['what'][1:]}."})
        elif d["when"] == "current":
            todo = [p for p in d["packages"] if p["state"] != "built"]
            if todo:
                missing.append({"sev": "progress", "title": f"{d['name']} ({d['code']}) in progress",
                                "text": f"{len(todo)} team package(s) still to build: "
                                        + ", ".join(f"{p['team']} on {p['ecu']} ({p['state']})" for p in todo) + "."})
    if not_run:
        missing.append({"sev": "test", "title": f"{len(not_run)} of {sys_total} system tests not run",
                        "text": "They need the X-Verse runtime with CARLA and the ECUs of the later increments. "
                                + (f"Decision: {(st.get('runtime') or {}).get('status')}." if (st.get('runtime') or {}).get('status') else "")})
    if st.get("demo") and str((st.get("runtime") or {}).get("status", "")).startswith("not run"):
        missing.append({"sev": "test", "title": "Simulator demo never executed",
                        "text": "The demo script was written but blocked by the golden rule (it reused deployed names). "
                                "There is no proof yet that the feature runs in CARLA."})
    gaps = st.get("trace_gaps") or []
    out_pk = [p for p, s_ in pst if s_ == "out"]
    if out_pk:
        missing.append({"sev": "scope", "title": f"{len(out_pk)} team package(s) deferred, in no increment",
                        "text": ", ".join(f"{p.get('team')} on {p.get('ecu')} ({len(p.get('sys') or [])} req.)" for p in out_pk)
                                + ". Their requirements are in the UC but will not be built in this release."})
    for x in ladder:
        if x.get("unaccepted"):
            missing.append({"sev": "you", "title": f"Increment {x['code']} ({x['short']}) was never accepted at H2",
                            "text": "The run was widened to the next increment while this one was returned or open at H2. "
                                    "Its evidence is in the trace, but there is no acceptance record for it."})
    if gaps:
        nr = sum(1 for g in gaps if "no SWE-level result" in g)
        missing.append({"sev": "trace", "title": f"{len(gaps)} trace gaps",
                        "text": (f"{nr} unit-test results are not linked test by test: the team's tests passed as a whole, "
                                 "but the report does not record each test's result. " if nr else "")
                                + "Details: 90-traceability/trace-v2.md", "file": "90-traceability/trace-v2.md"})
    if current_error(st, r["ws"]):
        missing.append({"sev": "you", "title": "The run stopped on an error", "text": str(st["error"].get("message", ""))[:300],
                        "how": f"/nivi resume {r['req']}"})

    tok = st.get("tokens") or {}
    kpi = [("system requirements", kinds.get("SYS", 0)), ("signals", kinds.get("SIG", 0)),
           ("software requirements", n_swr), ("team packages built", f"{len([p for p in pk_state.values() if p.get('phase') == 'done'])} / {len(pst)}"),
           ("tests written", n_tests), ("system tests passed", f"{sys_pass} / {sys_total}" if sys_total else "–"),
           ("agent sessions", st.get("visits", 0)),
           ("tokens used", f"{tok.get('context', 0) / 1e6:.1f} M" + (f" of {st['token_budget'] / 1e6:.1f} M" if st.get("token_budget") else ""))]

    act = next((s for s in stages if s["status"] in ("active", "waiting")), None)
    nxt = next((s for s in stages if s["status"] == "todo"), None)
    if rs.get("step") == "H2-approved" or rs.get("state") == "baselined":
        cd = next((d for d in deliveries if d["current"]), None)
        later = [d for d in deliveries if d["when"] == "next"]
        h2 = [a for a in appr if a.get("gate") == "H2"]
        head = {"kind": "done", "title": f"Finished: {cd['name'] if cd else 'the increment'} was accepted by you"
                + (f" on {stamp(h2[-1]['at'])}" if h2 else ""),
                "text": (f"{len(built)} of {len(pst)} team packages are built. " if pst else "")
                + (f"Still to build: {', '.join(d['name'] for d in later)} (see 'Still missing')." if later else "")}
    elif st.get("pending") and not running:
        head = {"kind": "you", "title": "Waiting for you", "text": st["pending"].get("question", ""),
                "how": f"Answer in Claude: /nivi resume {r['req']}", "options": st["pending"].get("options") or []}
    elif running and current:
        head = {"kind": "work", "title": f"Working on step {act['n'] if act else '?'} of {len(stages)}: "
                f"{act['title'] if act else ''}",
                "text": f"{ROLE_NAME.get(current['role'], current['role'])} is working"
                        + (f" on {current['package']}" if current.get("package") else "") + f" since {stamp(current['since'])}."}
    elif running:
        last = next((ln for ln in reversed(events) if not re.match(r"\S+ (==|LLM |CONDUCTOR )", ln)), "")
        ws_ = Path(r["ws"])
        rt = next((t for t in reversed(step_tasks(events, running, (), live_llm(ws_), ws_)) if t["status"] == "running"
                   and t["name"] != "Phase B scripted work"), None)       # v0.23.10: name what runs now
        mins = f" for {round(rt['secs'] / 60)} min" if rt and rt.get("secs") else ""
        head = {"kind": "work", "title": f"Working: {LABEL.get(active_step, active_step or 'Phase B')} (scripted step, no agent)",
                "text": (f"Now: {rt['name']}{mins}. {rt['detail']}. Its live log: click the row in the Now box (Teams or "
                         "Agents tab)." if rt else "Builds and tests run in Docker; no agent is needed for this step.")
                        + (f" Last finished: {last.split(' ', 1)[-1][:140]} ({stamp(last.split()[0])})" if last else "")}
    elif act and act["n"] <= 4:
        head = {"kind": "work" if act["status"] == "active" else "you",
                "title": f"Step {act['n']} of {len(stages)}: {act['title']}",
                "text": "This part runs in your Claude chat with /nivi; the conductor asks you when it needs you."}
    elif st.get("error"):
        # v0.28.4 (REQ-002 board audit): a run stopped on an error said "Paused · Nothing is running"
        er = st["error"] if isinstance(st["error"], dict) else {"message": str(st["error"])}
        cj = conductor_job(Path(r["ws"]) / ".phaseb")
        head = {"kind": "you", "title": "Stopped on an error" + (f" at step {nxt['n']}: {nxt['title']}" if nxt else ""),
                "text": str(er.get("message", "")).splitlines()[0][:300]
                        + (f" · The conductor is on it: {cj.get('what')}" if cj else ""),
                "how": f"Continue in Claude: /nivi resume {r['req']}"}
    else:
        head = {"kind": "idle", "title": "Paused" + (f" before step {nxt['n']}: {nxt['title']}" if nxt else ""),
                "text": "Nothing is running.", "how": f"Continue in Claude: /nivi resume {r['req']}"}
    head["req"] = f"{r['req']} · {rs.get('title') or r.get('feature')}"
    cd = next((d for d in deliveries if d["current"]), None)
    if cd:
        head["delivery"] = (f"{cd['name']} — {cd['what']} · increment {order.index(cd['code']) + 1} of 3 of the one "
                            "V-model (the spec is done once, the software is built in increments)")
    return {"head": head, "stages": stages, "deliveries": deliveries, "missing": missing, "kpi": kpi,
            "factory_todo": FACTORY_TODO, "glossary": GLOSSARY, "ladder": ladder if flow != "company" else [],
            "flow": flow, "company": company, "deliv": deliv_of(Path(r["ws"])),
            "stage_now": {"code": cur_l["code"], "short": cur_l["short"], "when": cur_l["when"]} if cur_l else None}


# ───────────────────────────── modes: delivery flow and autonomy (the only thing the board writes)

FLOWS, AUTONOMY = ("company", "increments"), ("human", "autonomous")
PORT = [8765]


def cfg_defaults():
    try:
        c = yaml.safe_load((HOMES[0] / "config.yaml").read_text()) or {}
    except Exception:  # noqa: BLE001
        c = {}
    return {"flow": c.get("flow", "company"), "autonomy": c.get("autonomy", "human")}


def settings(rid):
    r = next((x for x in runs() if x["id"] == rid), None)
    d = cfg_defaults()
    if not r:
        return {"defaults": d}
    f = Path(r["home"]) / "requests" / r["req"] / "settings.yaml"
    own = (yaml.safe_load(f.read_text()) or {}) if f.exists() else {}
    ws = Path(r["ws"])
    stp = ws / ".phaseb" / "state.yaml"
    st = (yaml.safe_load(stp.read_text()) or {}) if stp.exists() else {}
    locked = (ws / "10-teams/packages.yaml").exists()
    return {"defaults": d, "request": own, "req": r["req"], "flow_locked": locked,
            "effective": {"flow": flow_of(ws, st) if locked else own.get("flow") or d["flow"],
                          "autonomy": own.get("autonomy") or d["autonomy"]},
            "auto_decisions": (st.get("auto_decisions") or [])[-30:], "ecus": own.get("ecus") or {},
            "set_by": own.get("set_by")}


def save_settings(body):
    try:
        d = json.loads(body)
    except ValueError:
        return 400, "bad json"
    flow, aut, scope = d.get("flow"), d.get("autonomy"), d.get("scope")
    if flow not in FLOWS or aut not in AUTONOMY:
        return 400, "flow must be company|increments, autonomy human|autonomous"
    if scope == "default":
        f = HOMES[0] / "config.yaml"
        t = f.read_text()
        t = re.sub(r"(?m)^flow:\s*\S+", f"flow: {flow}", t, count=1)
        t = re.sub(r"(?m)^autonomy:\s*\S+", f"autonomy: {aut}", t, count=1)
        f.write_text(t)
        return 200, f"factory defaults: flow {flow}, autonomy {aut} (new requests)"
    r = next((x for x in runs() if x["id"] == scope), None)
    if not r:
        return 404, "unknown request"
    st = settings(scope)
    if st["flow_locked"] and flow != st["effective"]["flow"]:
        return 409, ("the flow is fixed once the software design (step 5) has started; only the autonomy can change. "
                     "For more scope later use `phaseb.py widen`.")
    f = Path(r["home"]) / "requests" / r["req"] / "settings.yaml"
    old = (yaml.safe_load(f.read_text()) or {}) if f.exists() else {}     # keep the interview's ECU inventory
    old.update({"flow": flow, "autonomy": aut, "set_by": "board", "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    f.write_text(yaml.safe_dump(old, sort_keys=False))
    return 200, f"{r['req']}: flow {flow}, autonomy {aut} (Phase B reads it at its next human node or start)"


# ───────────────────────────── kanban: every requirement of the feature, per team, per increment

KCOLS = [("out", "Deferred", "not in any increment (PO scope decision)"), ("backlog", "Backlog", "planned for a later increment"), ("todo", "To do", "in this increment, crew not started"),
         ("tests", "Tests first", "test writer: tests written, must fail"), ("code", "Coding", "builder: making the tests pass"),
         ("review", "Code review", "independent reviewer"), ("done", "Done", "green and approved")]
PHASE_COL = {None: "todo", "branch": "todo", "tests": "tests", "red": "tests", "build": "code", "review": "review",
             "done": "done"}


def deliv_of(ws):
    """The delivery bundle (delivery.py, v0.9): what the PO deploys to X-Verse with one command."""
    m = ws / "50-delivery" / "manifest.yaml"
    d = cached(m, lambda f: yaml.safe_load(f.read_text())) if m.exists() else None
    if not d:
        return None
    teams = {}
    for repo, x in (d.get("repos") or {}).items():
        for e in x.get("patches") or []:
            teams.setdefault(e["owner"], []).append(e["file"])
    return {"dir": str(ws / "50-delivery"), "built": d.get("built_at"), "h2": bool(d.get("h2")),
            "verified": all(x.get("verified") for x in (d.get("repos") or {}).values()),
            "repos": {k: len(v.get("patches") or []) for k, v in (d.get("repos") or {}).items()}, "teams": teams,
            "readme": str(ws / "50-delivery" / "README.md")}


def kanban(rid):
    r = next((x for x in runs() if x["id"] == rid), None)
    if not r:
        return {"error": "unknown run"}
    ws = Path(r["ws"])
    stp = ws / ".phaseb" / "state.yaml"
    st = (yaml.safe_load(stp.read_text()) or {}) if stp.exists() else {}
    try:
        cur = (yaml.safe_load((ws / "10-teams/packages.yaml").read_text()) or {}).get("stage") or "S0"
    except Exception:  # noqa: BLE001
        return {"lanes": [], "cols": KCOLS, "current": None}
    order = ["S0", "S1", "S2"]
    pst = package_stages(ws, cur, st.get("stages"))
    flow = flow_of(ws, st)
    uc = next(iter(sorted(ws.glob("UC-*.md"))), None)
    ucd = cached(uc, uc_tools.parse) if uc else None
    sys_title = {b["id"]: b["title"] for b in (ucd or {}).get("blocks", []) if b["kind"] == "SYS"}
    # system-level evidence per SYS: the latest bench result of every SYS-T that covers it
    res = {}
    for ln in ((ws / ".phaseb" / "events.log").read_text().splitlines() if (ws / ".phaseb" / "events.log").exists() else []):
        m = re.match(r"\S+ B13 (SYS-T-\d+): (PASS|FAIL)", ln)
        if m:
            res[m.group(1)] = m.group(2)
    sys_ev = {}
    stf = ws / "30-system-verification/system-tests/tests.yaml"
    for t in (cached(stf, lambda f: yaml.safe_load(f.read_text())) or []) if stf.exists() else []:
        if isinstance(t, dict):
            for sid in t.get("sys") or []:
                v = res.get(t.get("test")) or ("runtime" if t.get("needs_runtime") else None)
                if v:
                    sys_ev.setdefault(sid, []).append(f"{t['test']} {v}")
    pk_state = st.get("packages") or {}
    # who is working right now: the newest crew session that started and has not ended, while the run is alive
    lock = ws / ".phaseb" / "run.lock"
    alive = nivi_paths.lock_alive(lock)   # audit 2026-11-14 #16: the shared check
    open_s = {}
    for ln in ((ws / ".phaseb" / "events.log").read_text().splitlines()[-400:] if alive else []):
        m = re.match(r"\S+ LLM (\d+) (\S+) \((\w+)\) (\S+/\S+) attempt", ln)
        if m:
            open_s[m.group(1)] = (m.group(4), m.group(2), m.group(3))
        m = re.match(r"\S+ LLM (\d+) \S+ -> ", ln)
        if m:
            open_s.pop(m.group(1), None)
    lv = live_llm(ws) if alive else set()
    open_s = {k: v for k, v in open_s.items() if k in lv}
    now_on = {k: f"{ROLE_NAME.get(role, role)} ({model})" for k, role, model in open_s.values()}
    activity = None
    if alive:
        evl = (ws / ".phaseb" / "events.log").read_text().splitlines()[-400:]
        step, sess = None, None
        for ln in evl:
            m = re.match(r"\S+ == (\S+)", ln)
            if m:
                step = m.group(1)
            m = re.match(r"(\S+) LLM (\d+) (\S+) \((\w[\w.-]*)\)\s*(.*?) attempt (\d+)$", ln)
            if m:
                sess = {"n": m.group(2), "role": m.group(3), "model": m.group(4), "pkg": m.group(5).strip(), "since": m.group(1)}
            elif sess and re.match(rf"\S+ LLM {sess['n']} \S+( ->|:)", ln):
                sess = None
        last = next((ln for ln in reversed(evl) if not re.match(r"\S+ (==|LLM )", ln)), "")
        who = (f"{ROLE_NAME.get(sess['role'], sess['role'])} ({sess['model']})" + (f" on {sess['pkg']}" if sess["pkg"] else "")
               + f" since {stamp(sess['since'])}") if sess else "scripts (Docker builds / tests, no agent)"
        pre = step in ("B0-prep", "B2-architecture", "B1-baseline")
        activity = {"step": LABEL.get(step, step), "who": who,
                    "last": last.split(" ", 1)[-1][:180] if last else "",
                    "note": ("Team tickets stay in 'To do' until the crews start (step B5). Before that the factory "
                             "freezes the SW architecture (B2/B3 review) and checks that every repo builds green "
                             "unchanged (B1 baseline).") if pre else ""}
    evall = (ws / ".phaseb" / "events.log").read_text().splitlines()[-600:] if (ws / ".phaseb" / "events.log").exists() else []
    tasks = step_tasks(evall, alive, sorted({p.get("repo") for p, _ in pst if p.get("repo") and p.get("in_stage", True)}), live_llm(ws), ws)
    if activity is not None:
        activity["tasks"] = tasks
    elif tasks:
        stp = next((ln.split()[-1] for ln in reversed(evall) if re.match(r"\S+ == \S+", ln)), "")
        activity = {"step": LABEL.get(stp, stp), "who": "paused" if not any(t["status"] == "waiting" for t in tasks)
                    else "waiting for you", "last": "", "note": "", "tasks": tasks}
    try:
        swr_res = results.per_swr(ws)       # script only: JUnit of integration runs and crew builds
    except Exception:  # noqa: BLE001
        swr_res = {}
    lanes = []
    for p, code in pst:
        ps = pk_state.get(p["key"]) or {}
        later = order.index(code) > order.index(cur) if code in order and cur in order else False
        col = "out" if code == "out" else "backlog" if later else PHASE_COL.get(ps.get("phase"), "todo")
        trs = ws / p["trs"] if p.get("trs") else None
        doc = cached(trs, uc_tools.parse) if trs and trs.exists() else None
        swr = [b for b in (doc or {}).get("blocks", []) if b["kind"] == "SWR"]
        cards = []
        if swr:
            for b in swr:
                par = [x.strip() for x in re.findall(r"SYS-\d+", b["attrs"].get("Parent", ""))]
                ev = sorted({e for x in par for e in sys_ev.get(x, [])})
                cards.append({"id": b["id"], "kind": "SWR", "title": b["title"], "parent": par,
                              "test": uc_tools.strip_ticks(b["attrs"].get("Verification", "")).split("·")[0].strip()[:40],
                              "status": uc_tools.strip_ticks(b["attrs"].get("Status", "")), "sys_ev": ev, "line": b["line"],
                              "res": (swr_res.get(b["id"]) or {}).get("verdict"),
                              "res_tests": [x.replace(":unknown", ":not run") for x in (swr_res.get(b["id"]) or {}).get("tests", [])],
                              "res_target": (swr_res.get(b["id"]) or {}).get("target", False)})
        else:   # no team requirements yet: the allocated system requirements stand in for them
            for sid in p.get("sys") or []:
                cards.append({"id": sid, "kind": "SYS", "title": sys_title.get(sid, ""), "parent": [], "test": "",
                              "status": "SWRs not written yet", "sys_ev": sys_ev.get(sid, []), "line": None})
        lanes.append({"key": p["key"], "ecu": p.get("ecu"), "team": p.get("team"), "repo": p.get("repo"),
                      "inc": ("out" if code == "out" else "company") if flow == "company" else code, "col": col,
                      "phase": ps.get("phase") or ("deferred" if code == "out" else "planned" if later else "not started"), "trs": p.get("trs"),
                      "review": ps.get("review_round"), "cards": cards, "now": now_on.get(p["key"])})
    return {"lanes": lanes, "cols": KCOLS, "current": "company" if flow == "company" else cur, "flow": flow,
            "activity": activity}


# ───────────────────────────── block architecture: ECUs, teams, signal links, where the factory works now

def arch(rid):
    k = kanban(rid)
    if k.get("error"):
        return k
    r = next(x for x in runs() if x["id"] == rid)
    ws = Path(r["ws"])
    evp = ws / ".phaseb" / "events.log"
    ev = evp.read_text().splitlines()[-1500:] if evp.exists() else []
    lock = ws / ".phaseb" / "run.lock"
    alive = nivi_paths.lock_alive(lock)   # audit 2026-11-14 #16: the shared check
    step, base = None, {}
    for ln in ev:
        m = re.match(r"\S+ == (\S+)", ln)
        if m:
            step = m.group(1)
            if step == "B1-baseline":
                base = {}
        m = re.match(r"\S+ B1 baseline (\S+) @ \S+: (\w+)", ln)
        if m:
            base[m.group(1)] = "green" if m.group(2) == "green" else "red"
    ecus = {}
    for l in k["lanes"]:
        e = ecus.setdefault(l["ecu"], {"ecu": l["ecu"], "teams": [], "repos": []})
        e["teams"].append({x: l.get(x) for x in ("key", "team", "col", "phase", "now", "inc", "review")} | {"n": len(l["cards"])})
        if l.get("repo") and l["repo"] not in e["repos"] and l["col"] != "out":
            e["repos"].append(l["repo"])
    repos = sorted({x for e in ecus.values() for x in e["repos"]})
    building = None
    if alive and step == "B1-baseline":
        building = next((x for x in repos if x not in base), None)
    for e in ecus.values():
        e["baseline"] = {x: ("building" if x == building else base.get(x, "")) for x in e["repos"]}
    try:
        ic = yaml.safe_load((ws / "10-teams/interface-contract.yaml").read_text()) or {}
    except Exception:  # noqa: BLE001
        ic = {}
    links = {}
    for sg in ic.get("signals") or []:
        chain = [sg.get("producer")] + list(sg.get("via") or [])
        for c in sg.get("consumers") or []:
            path = [x.split("/")[0].split(" ")[0] for x in chain + [c] if isinstance(x, str)]
            for a, b in zip(path, path[1:]):
                if a != b and a in ecus and b in ecus:
                    links.setdefault((a, b), {"from": a, "to": b, "sigs": [], "names": []})
                    if sg.get("id") not in links[(a, b)]["sigs"]:
                        links[(a, b)]["sigs"].append(sg.get("id"))
                        links[(a, b)]["names"].append(f"{sg.get('id')} {sg.get('name', '')}")
    cat = ecu_catalog()
    for e in ecus.values():
        e["stack"] = cat.get(e["ecu"], {}).get("stack", "")
        e["role"] = cat.get(e["ecu"], {}).get("role", "")
    return {"ecus": list(ecus.values()), "links": list(links.values()), "activity": k.get("activity"),
            "other": [v for x, v in cat.items() if x not in ecus],
            "step": step, "running": alive, "flow": k.get("flow")}


def ecu_catalog():
    """v0.18: every X-Verse ECU the factory knows (config.yaml liverun.ecu_runtime: stack, role, containers)."""
    try:
        c = yaml.safe_load((HOMES[0] / "config.yaml").read_text()) or {}
    except Exception:  # noqa: BLE001
        c = {}
    rt = (c.get("liverun") or {}).get("ecu_runtime") or {}
    return {k: {"ecu": k, "stack": (v or {}).get("stack", ""), "role": (v or {}).get("role", ""),
                "runs": (v or {}).get("containers") or (v or {}).get("processes") or []} for k, v in rt.items()}


FLOW_NODES = [("plan", "Plan", "SW architect writes the team's requirements (TRS); B3 reviews"),
              ("tests", "Write tests", "test writer: unit + integration + ECU bench tests, before any code"),
              ("red", "Tests fail first", "script: the new tests must fail on the old code"),
              ("code", "Write code", "builder: Sonnet x3, then Opus x3, until the tests pass"),
              ("sa", "Static analysis", "script: linters / analysers on the change"),
              ("review", "Code review", "independent reviewer: APPROVE or REJECT"),
              ("integ", "ECU integration", "B11: every team of the ECU built and tested together"),
              ("bench", "ECU on X-Verse", "B14: the team's ECU tests on the live X-Verse (+ sniffer)"),
              ("done", "Done", "signed off; waits for H2")]
FLOW_LOOPS = [("red", "tests", "not red"), ("code", "tests", "tests defective"), ("review", "code", "REJECT: code"),
              ("review", "tests", "REJECT: tests"), ("bench", "tests", "ECU bench FAIL")]
PHASE_NODE = {None: "plan", "branch": "plan", "tests": "tests", "red": "red", "build": "code", "review": "review",
              "done": "integ"}


RET_PATH = re.compile(r"(/home/\S+?\.(?:md|json|xml|diff|log|yaml))")


def returns_of(ev, key, ws):
    """v0.19.12 (PO): every time a team's package went back, with when, from where to where, why, and the file
    that holds the full reason (review, feedback, failure analysis, problem report). From events.log only."""
    short = key.split("/")[-1] if not key.endswith("/NA") else key.split("/")[-2]
    out, llm, last = [], {}, {}
    revdir = None
    for ln in ev:
        t = ln.split(" ", 1)[0]
        m = re.match(r"\S+ LLM (\d+) (\S+) \(\w[\w.-]*\)\s*(.*?) attempt \d+$", ln)
        if m:
            if m.group(3).strip() == key:
                llm[m.group(1)] = m.group(2)
            continue
        m = re.match(r"\S+ LLM (\d+) (\S+) -> (\w+)(?: \[[^\]]*\])?:?\s*(.*)$", ln)
        if m and m.group(1) in llm:
            role, verdict, why = llm.pop(m.group(1)), m.group(3), m.group(4)
            last[role] = why
            if role == "code-reviewer" and verdict == "REJECT":
                out.append({"at": t, "from": "review", "to": "code", "who": "code reviewer",
                            "why": why, "file": revdir})
            elif role == "builder" and verdict == "blocked":
                out.append({"at": t, "from": "code", "to": "code", "who": "builder (blocked)", "why": why})
            continue
        if key not in ln and not ("CONDUCTOR" in ln and short in ln):
            continue
        body = ln.split(" ", 1)[1] if " " in ln else ln
        f = RET_PATH.search(body)
        f = f.group(1) if f else None
        if " C4b " in f" {body}" and "back to the test writer" in body:
            out.append({"at": t, "from": "code", "to": "tests", "who": "builder / reviewer",
                        "why": "the frozen tests are defective: " + (last.get("code-reviewer") or last.get("builder") or ""),
                        "file": f})
        elif re.match(r"C4 .*attempt failed", body):
            why = body.split("-> next tier", 1)[1] if "-> next tier" in body else body
            out.append({"at": t, "from": "code", "to": "code", "who": "factory check",
                        "why": "attempt failed, next tier " + why.strip(), "file": f})
        elif re.match(r"C3 (red check|freeze gate)", body) and "red as expected" not in body:
            out.append({"at": t, "from": "red", "to": "tests", "who": "red check", "why": body, "file": f})
        elif "ECU bench ->" in body:
            out.append({"at": t, "from": "bench", "to": "tests", "who": "ECU bench on X-Verse" +
                        (" (dry run)" if body.startswith("DRYRUN") else ""), "why": body, "file": f})
        elif "failure routed back to" in body:
            out.append({"at": t, "from": "integ", "to": "code", "who": "integration", "why": body, "file": f})
        elif body.startswith("REOPEN "):
            pr = body.rsplit(": ", 1)[-1]
            out.append({"at": t, "from": "done", "to": "tests" if "back to tests" in body else "code",
                        "who": "reopened (problem / change)", "why": body, "file": pr if pr.startswith("/") else f})
        elif body.startswith("CONDUCTOR"):
            out.append({"at": t, "from": "", "to": "", "who": "conductor note", "why": body[len("CONDUCTOR "):],
                        "file": f})
        elif body.startswith("HUMAN NODE"):
            out.append({"at": t, "from": "", "to": "", "who": "asked the PO", "why": body.split(": ", 1)[-1],
                        "file": f})
    rv = [(q.stat().st_mtime, str(q)) for q in (Path(ws) / "10-teams").glob(f"*/{short}/reviews/code-review-*.md")]
    for x in out:                                # the review file of a REJECT: the newest review written by then
        if x["who"] == "code reviewer" and not x.get("file") and rv:
            try:
                te = dt.datetime.fromisoformat(x["at"]).timestamp() + 120
            except ValueError:
                continue
            hit = [q for m_, q in sorted(rv) if m_ <= te]
            x["file"] = hit[-1] if hit else None
    return out[-60:]


def teamflow(rid, ecu):
    """v0.18: per team of one ECU, its crew flow (plan -> tests -> red -> code -> SA -> review -> integration ->
    ECU bench -> done) with status per node, run counts and the loop-back counts, from state.yaml + events.log."""
    r = next((x for x in runs() if x["id"] == rid), None)
    if not r:
        return {"error": "unknown run"}
    d = Path(r["ws"]) / ".phaseb"
    st = (yaml.safe_load((d / "state.yaml").read_text()) if (d / "state.yaml").exists() else {}) or {}
    ev = (d / "events.log").read_text().splitlines() if (d / "events.log").exists() else []
    lock = d / "run.lock"
    running = nivi_paths.lock_alive(lock)   # audit 2026-11-14 #16: the shared check
    steps = st.get("steps") or {}
    cat = ecu_catalog().get(ecu, {})
    teams = []
    for key, ps in (st.get("packages") or {}).items():
        if key.split("/")[0] != ecu:
            continue
        runs_n = {n: 0 for n, _, _ in FLOW_NODES}
        loops = {f"{a}>{b}": 0 for a, b, _ in FLOW_LOOPS}
        open_llm, seq, cur = {}, [], None
        for ln in ev:
            m = re.match(r"\S+ LLM (\d+) (\S+) \(\w[\w.-]*\)\s*(.*?) attempt \d+$", ln)
            if m:
                if m.group(3).strip() == key:
                    open_llm[m.group(1)] = m.group(2)
                    cur = m.group(2)
                else:
                    cur = None if cur and False else cur
                continue
            m = re.match(r"\S+ LLM (\d+) (\S+) -> (\w+)", ln)
            if m and m.group(1) in open_llm:
                seq.append((open_llm.pop(m.group(1)), m.group(3)))
                continue
            if f" {key}" not in ln and f" {key}:" not in ln:
                continue
            if re.match(r"\S+ C3 red check", ln):
                seq.append(("red", "red" if "red as expected" in ln else "notred"))
            elif re.match(r"\S+ C3 freeze gate", ln):
                seq.append(("red", "notred"))
            elif re.match(r"\S+ C4b ", ln) and "back to the test writer" in ln:
                seq.append(("c4b", "tests"))
            elif re.match(r"\S+ B14 ECU bench -> ", ln):
                seq.append(("bench", "fail"))
        role_node = {"test-writer": "tests", "builder": "code", "config-crew": "code", "code-reviewer": "review"}
        prev = None
        for who, out in seq:
            n = role_node.get(who, who if who in ("red", "bench") else None)
            if who == "c4b":
                loops["code>tests"] += 1
                prev = "tests"
                continue
            if n:
                runs_n[n] += 1
            if prev == "review" and n in ("code", "tests") and last_out == "REJECT":
                loops[f"review>{n}"] += 1
            if prev == "code" and n == "tests" and last_out == "blocked":
                loops["code>tests"] += 1
            if n == "red" and out == "notred":
                loops["red>tests"] += 1
            if n == "bench":
                loops["bench>tests"] += 1
            prev, last_out = n, out
        phase = ps.get("phase")
        at = PHASE_NODE.get(phase, "plan")
        if phase == "done":
            at = "done" if steps.get("B14-runtime") == "done" else "bench" if steps.get("B11-integration") == "done" else "integ"
        order = [n for n, _, _ in FLOW_NODES]
        live = None
        if running:
            for ln in ev[::-1]:
                m = re.match(r"\S+ LLM (\d+) (\S+) \((\w[\w.-]*)\)\s*(.*?) attempt (\d+)$", ln)
                if m:
                    if m.group(4).strip() == key and m.group(1) in live_llm(d.parent) and not any(re.match(rf"\S+ LLM {m.group(1)} \S+ ->", x) for x in ev[-400:]):
                        live = {"role": m.group(2), "tier": m.group(3), "attempt": m.group(5), "since": ln.split()[0]}
                    break
        nodes = []
        for i, (n, label, plain) in enumerate(FLOW_NODES):
            stt = "done" if i < order.index(at) else ("active" if live else "next") if n == at else "todo"
            if n == "sa" and ps.get("sa_report") and order.index(at) <= order.index("sa"):
                stt = "redo" if stt == "todo" else stt
            if stt == "todo" and runs_n.get(n):
                stt = "redo"                       # ran before, will run again after a reopen
            nodes.append({"id": n, "label": label, "plain": plain, "status": stt, "runs": runs_n.get(n, 0)})
        teams.append({"key": key, "team": key.split("/")[-2] if key.endswith("/NA") else key.split("/")[-1],
                      "phase": phase, "at": at, "tier": ps.get("tier"),
                      "cr": ps.get("cr"), "feedback": ps.get("feedback"), "live": live, "nodes": nodes,
                      "returns": returns_of(ev, key, r["ws"]),
                      "loops": [{"from": a, "to": b, "label": lab, "n": loops[f"{a}>{b}"]} for a, b, lab in FLOW_LOOPS]})
    return {"ecu": ecu, "stack": cat.get("stack", ""), "role": cat.get("role", ""), "runs": cat.get("runs", []),
            "teams": teams, "running": running}


MACRO = [("request", "Your request", "PO"), ("spec", "Specification", "Phase A: interview, UC, reviews"),
         ("H1", "H1", "you approve the spec"), ("arch", "SW architecture", "B2 + B3 review"),
         ("teams", "ECU teams", "B5: one crew per team, in parallel"), ("integ", "ECU integration", "B11"),
         ("system", "System bench", "B13: ECUs together, isolated"),
         ("live", "X-Verse live", "B14: live run with CARLA + ECU bench"),
         ("evidence", "Evidence", "B15-B18: docs, trace, golden guard"), ("H2", "H2", "you accept the release"),
         ("deploy", "Deploy", "patch into the X-Verse workspace, with undo")]


def factory(rid):
    """v0.18: one global picture of a request in the factory (macro flow + teams per ECU + what needs the PO)."""
    r = next((x for x in runs() if x["id"] == rid), None)
    if not r:
        return {"error": "unknown run"}
    ws = Path(r["ws"])
    d = ws / ".phaseb"
    st = (yaml.safe_load((d / "state.yaml").read_text()) if (d / "state.yaml").exists() else {}) or {}
    lock = d / "run.lock"
    running = nivi_paths.lock_alive(lock)   # audit 2026-11-14 #16: the shared check
    steps = st.get("steps") or {}
    pend = None if running else st.get("pending")
    try:
        req = yaml.safe_load(Path(r["reqfile"]).read_text()) or {}
    except Exception:  # noqa: BLE001
        req = {}
    gates = {a.get("gate") for a in req.get("approvals") or []}
    pa_done = "H1" in gates or bool(steps)
    def sb(*ids):
        v = [steps.get(i) for i in ids]
        if all(x == "done" for x in v):
            return "done"
        if pend and pend.get("step") in ids:
            return "waiting"
        if any(x == "done" for x in v) or (running and any(i == st.get("current_step") for i in ids)):
            return "active"
        return "todo"
    stat = {"request": "done", "spec": "done" if pa_done else "active",
            "H1": "done" if "H1" in gates else "waiting" if r.get("state") == "H1" else "todo",
            "arch": sb("B0-prep", "B2-architecture"), "teams": sb("B1-baseline", "B5-crews"),
            "integ": sb("B11-integration"), "system": sb("B13-system"), "live": sb("B14-runtime"),
            "evidence": sb("B15-docs", "B16-harvest", "B17-audit", "B18-guard"), "H2": sb("H2")}
    applied = HOMES[0] / "patches" / r.get("feature", "") / "APPLIED"
    had = applied.exists() and bool(applied.read_text().strip())
    stat["deploy"] = ("done" if stat["H2"] == "done" else "redo") if had else "todo"   # redo: an earlier release is applied
    # the first not-done Phase B macro step is where the factory is now
    if running:
        for k in ("arch", "teams", "integ", "system", "live", "evidence", "H2"):
            if stat[k] != "done":
                stat[k] = "active"
                break
    if stat["H2"] == "done" and r.get("state") not in ("baselined",) and any(v != "done" for v in steps.values()):
        stat["H2"] = "redo"
    ecus = {}
    pkgs = dict(st.get("packages") or {})
    # v0.23.4: before B5 starts a package, phaseb state has none: show the B2 packages (10-teams/packages.yaml) as todo
    try:
        for p in (yaml.safe_load((ws / "10-teams/packages.yaml").read_text()) or {}).get("packages") or []:
            if p.get("in_stage", True) and p.get("key"):
                pkgs.setdefault(p["key"], {"phase": "todo"})
    except Exception:  # noqa: BLE001
        pass
    for key, ps in pkgs.items():
        e = ecus.setdefault(key.split("/")[0], [])
        e.append({"team": key.split("/")[-2] if key.endswith("/NA") else key.split("/")[-1],
                  "phase": ps.get("phase") or "todo", "cr": ps.get("cr")})
    cat = ecu_catalog()
    loops = st.get("loops") or {}
    events = (d / "events.log").read_text().splitlines()[-400:] if (d / "events.log").exists() else []
    # v0.23.5: only a session that started and has not ended yet is "now"
    open_ln = {}
    for ln in events:
        m = re.match(r"\S+ LLM (\d+) \S+ \(", ln)
        if m:
            open_ln[m.group(1)] = ln
        m = re.match(r"\S+ LLM (\d+) \S+ -> ", ln)
        if m:
            open_ln.pop(m.group(1), None)
    live_n = live_llm(ws)
    open_ln = {k: v for k, v in open_ln.items() if k in live_n}
    now = list(open_ln.values())[-1] if running and open_ln else None
    try:
        rps = sorted({p.get("repo") for p in (yaml.safe_load((ws / "10-teams/packages.yaml").read_text()) or {}).get("packages") or []
                      if p.get("repo") and p.get("in_stage", True)})
    except Exception:  # noqa: BLE001
        rps = []
    step_t = step_tasks(events, running, rps, live_n, ws)
    probs = sorted(p.name for p in (ws / "problems").glob("PR-*.md")) if (ws / "problems").exists() else []
    crs = sorted(p.name for p in (ws / "changes").glob("CR-*.md")) if (ws / "changes").exists() else []
    tok = st.get("tokens") or {}
    return {"req": r["req"], "feature": r.get("feature"), "title": r.get("title"), "state": r.get("state"),
            "running": running, "macro": [{"id": k, "label": l, "plain": p, "status": stat[k]} for k, l, p in MACRO],
            "ecus": [{"ecu": k, "stack": cat.get(k, {}).get("stack", ""), "teams": v} for k, v in ecus.items()],
            "other_ecus": [v for k, v in cat.items() if k not in ecus],
            "loops": {"arch": (loops.get("arch") or {}).get("round", 0) if isinstance(loops.get("arch"), dict) else 0,
                      "ecu_bench": loops.get("ecu-bench", 0), "integration": loops.get("integration", 0),
                      "system": loops.get("system", 0), "problems": len(probs), "changes": len(crs)},
            "pending": pend, "error": current_error(st, ws),
            "now": (lambda m: f"{m.group(2)} ({m.group(3)}) on {m.group(4).rstrip('/').split('/')[-1] if not m.group(4).endswith('/NA') else m.group(4).split('/')[-2]} since {m.group(1)}, attempt {m.group(5)}")(
                re.match(r"\S+T(\d\d:\d\d)\S* LLM \d+ (\S+) \((\S+)\)\s*(\S*) attempt (\d+)", now)) if now and re.match(r"\S+T(\d\d:\d\d)\S* LLM \d+ (\S+) \((\S+)\)\s*(\S*) attempt (\d+)", now) else now,
            "visits": st.get("visits", 0), "tokens": tok, "budget": st.get("token_budget"), "tasks": step_t}


def tokens(rid):
    """v0.23 token meter (scripts/tokenmeter.py, read-only): spent per phase, rate now, Phase B forecast."""
    r = next((x for x in runs() if x["id"] == rid), None)
    if not r:
        return {"error": "unknown run"}
    hit = CACHE.get(("tokens", rid))
    if hit and time.time() - hit[0] < 15:
        return hit[1]
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("tokenmeter", Path(__file__).resolve().parent / "tokenmeter.py")
        tm = CACHE.get("tokenmeter-mod")
        if not tm:
            tm = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(tm)
            CACHE["tokenmeter-mod"] = tm          # keeps its incremental per-file offsets between refreshes
        st = yaml.safe_load(Path(r["reqfile"]).read_text()) or {}
        sf = Path(r["reqfile"]).with_name("settings.yaml")
        if sf.exists():
            st.setdefault("budget_m", (yaml.safe_load(sf.read_text()) or {}).get("budget_m"))
        pa = CACHE.get(("phase-a", rid))
        pa = pa[1] if pa and time.time() - pa[0] < 60 else phase_a_sessions(r)
        files = [PROJECTS / s_["key"][2:] for s_ in pa]
        out = tm.meter(st, files, Path(r["reqfile"]).parent.parent)
    except Exception as e:  # noqa: BLE001
        out = {"error": f"token meter: {e}"}
    CACHE[("tokens", rid)] = (time.time(), out)
    return out


# ───────────────────────────── agent shells

def first_prompt(p):
    with open(p, errors="replace") as f:
        for ln in f:
            try:
                j = json.loads(ln)
            except ValueError:
                continue
            if j.get("type") == "user":
                c = j.get("message", {}).get("content")
                return c if isinstance(c, str) else " ".join(x.get("text", "") for x in c if isinstance(x, dict))
    return ""


def phase_a_sessions(r):
    ws = Path(r["ws"])
    keys = [str(ws), ws.name, r["req"] + " "]
    out, parents = [], {}
    for meta in PROJECTS.glob("*/*/subagents/*.meta.json"):
        m = cached(meta, lambda p: json.loads(p.read_text()))
        if not m or not str(m.get("agentType", "")).startswith("nivi-"):
            continue
        tj = meta.with_name(meta.name.replace(".meta.json", ".jsonl"))
        if not tj.exists():
            continue
        fp = cached(tj, first_prompt) or ""
        if not any(k in fp for k in keys):
            continue
        age = time.time() - tj.stat().st_mtime
        out.append({"key": "A:" + str(tj.relative_to(PROJECTS)), "phase": "A", "role": m["agentType"], "model": "",
                    "label": m.get("description", ""), "status": "done" if m.get("finished") else
                    "running" if age < 120 else "stopped", "started": tj.stat().st_ctime, "updated": tj.stat().st_mtime})
        sess = tj.parent.parent
        parents[sess.with_suffix(".jsonl")] = True
    for pj in parents:
        if pj.exists():
            age = time.time() - pj.stat().st_mtime
            out.append({"key": "A:" + str(pj.relative_to(PROJECTS)), "phase": "A", "role": "conductor", "model": "",
                        "label": "/nivi conductor (your Claude session)", "status": "running" if age < 120 else "idle",
                        "started": pj.stat().st_ctime, "updated": pj.stat().st_mtime})
    return out


def phase_b_sessions(d, ev, running):
    logs = d / "logs"
    if not logs.exists():
        return []
    start, result = {}, {}
    for ln in ev:
        m = re.match(r"(\S+) LLM (\d+) (\S+) \((\w[\w.-]*)\)\s*(.*?) attempt (\d+)$", ln)
        if m:
            start[m.group(2)] = {"at": m.group(1), "tier": m.group(4), "package": m.group(5).strip(), "attempt": m.group(6)}
        m = re.match(r"\S+ LLM (\d+) (\S+) -> (\S+)(?: \[(.*?)\])?: (.*)$", ln)
        if m:
            result[m.group(1)] = {"status": m.group(3), "use": m.group(4) or "", "summary": m.group(5)}
        m = re.match(r"\S+ LLM (\d+) \S+: subscription usage limit", ln)
        if m:
            result[m.group(1)] = {"status": "usage-limit", "use": "", "summary": "subscription usage limit"}
    out, alive_n = [], live_llm(logs.parent.parent)
    for sf in sorted(logs.glob("*.system.md")):
        n, role = sf.name[:3], sf.name[4:-len(".system.md")]
        s = start.get(n, {})
        res = result.get(n)
        stream = logs / f"{n}-{role}.stream.jsonl"
        dead = not res and n in start and n not in alive_n
        status = res["status"] if res else ("lost" if dead else "running" if running and not (logs / f"{n}-{role}.out.json").exists()
                                            else "stopped")
        if dead:
            res = {"status": status, "use": "", "summary": "Ended without a result: the session process stopped before "
                   "its first output (no NIVI-RESULT line). Phase B reports it when the step ends."}
        out.append({"key": f"B:{n}-{role}", "phase": "B", "role": role, "model": s.get("tier", ""),
                    "label": (s.get("package") or "") + (f" · attempt {s['attempt']}" if s.get("attempt") else ""),
                    "status": status, "use": (res or {}).get("use", ""), "summary": (res or {}).get("summary", ""),
                    "started": sf.stat().st_mtime, "updated": (stream if stream.exists() else sf).stat().st_mtime,
                    "live": stream.exists()})
    return out


def tool_line(name, i):
    i = i or {}
    if name == "Bash":
        return "$ " + str(i.get("command", ""))[:400]
    if name == "Read":
        rng = f" [{i.get('offset', 1)}+{i['limit']}]" if i.get("limit") else ""
        return f"read {i.get('file_path', '')}{rng}"
    if name in ("Edit", "MultiEdit"):
        return f"edit {i.get('file_path', '')}"
    if name == "Write":
        return f"write {i.get('file_path', '')} ({len(str(i.get('content', ''))) // 1024} KB)"
    if name == "Grep":
        return f"grep {i.get('pattern', '')!r} {i.get('path', '') or ''}"
    if name == "Glob":
        return f"glob {i.get('pattern', '')}"
    if name in ("Agent", "Task"):
        return f"agent {i.get('subagent_type', '')}: {i.get('description', '')}"
    return f"{name} {json.dumps(i)[:200]}"


def result_text(c):
    if isinstance(c, list):
        c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
    c = str(c or "")
    lines = c.splitlines()
    return "\n".join(lines[:6])[:600] + (f"\n… ({len(lines) - 6} more lines)" if len(lines) > 6 else "")


def render(path, tail=3_000_000):
    """A transcript (stream-json or Claude Code session jsonl) as shell lines."""
    sz = path.stat().st_size
    with open(path, "rb") as f:
        if sz > tail:
            f.seek(sz - tail)
            f.readline()
        raw = f.read().decode(errors="replace")
    items, turns, ctx, model = [], 0, 0, ""
    for ln in raw.splitlines():
        try:
            j = json.loads(ln)
        except ValueError:
            continue
        t = j.get("type")
        msg = j.get("message") or {}
        if t == "assistant":
            turns += 1
            model = msg.get("model", model)
            u = msg.get("usage") or {}
            ctx = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0) or ctx
            for c in msg.get("content") or []:
                if c.get("type") == "text" and c.get("text", "").strip():
                    items.append({"k": "say", "t": c["text"].strip()[:1200]})
                elif c.get("type") == "tool_use":
                    items.append({"k": "run", "t": tool_line(c.get("name"), c.get("input"))})
        elif t == "user":
            c = msg.get("content")
            if isinstance(c, str):
                if not c.startswith("<") and c.strip():
                    items.append({"k": "user", "t": c.strip()[:800]})
                continue
            for x in c or []:
                if x.get("type") == "tool_result":
                    items.append({"k": "err" if x.get("is_error") else "out", "t": result_text(x.get("content"))})
                elif x.get("type") == "text" and not x.get("text", "").startswith("<") and x.get("text", "").strip():
                    items.append({"k": "user", "t": x["text"].strip()[:800]})
        elif t == "result":
            items.append({"k": "end", "t": f"session end: {j.get('subtype')} · {j.get('num_turns')} turns"})
    return {"items": items[-400:], "count": len(items), "turns": turns, "ctx": ctx, "model": model}


def shell(rid, key):
    r = next((x for x in runs() if x["id"] == rid), None)
    if not r:
        return {"error": "unknown run"}
    if key.startswith("B:"):
        base = Path(r["ws"]) / ".phaseb" / "logs"
        p = base / f"{key[2:]}.stream.jsonl"
        if not p.exists():
            o = base / f"{key[2:]}.out.json"
            txt = ""
            if o.exists():
                try:
                    txt = (json.loads(o.read_text()).get("result") or "")[-3000:]
                except ValueError:
                    txt = o.read_text()[-3000:]
            return {"items": [{"k": "m", "t": "This session ran before live shells existed (factory < 0.5): only its "
                               "final answer was kept."}] + ([{"k": "say", "t": txt}] if txt else []), "count": 1}
    else:
        p = (PROJECTS / key[2:]).resolve()
        if not str(p).startswith(str(PROJECTS.resolve())) or p.suffix != ".jsonl" or not p.exists():
            return {"error": "no transcript"}
    out = render(p)
    if not out.get("items"):     # v0.23.8: never an empty shell
        alive = key.startswith("B:") and key[2:5] in live_llm(Path(r["ws"]))
        out["items"] = [{"k": "m", "t": "Starting… the agent has not written its first line yet." if alive else
                         "No output: this session ended before its first message (the process stopped without a "
                         "result). Phase B reports it when the step ends; see Activity for the event log."}]
    return out


def read_file(rid, rel):
    r = next((x for x in runs() if x["id"] == rid), None)
    if not r:
        return 404, "unknown run"
    ws = Path(r["ws"]).resolve()
    root = ws.parents[1] if len(ws.parents) > 1 else ws     # ~/xverse-tryout/<feature>: specs + clones
    p = (ws / rel).resolve()
    if not str(p).startswith(str(root) + "/") or not p.is_file():
        return 403, "outside the request's try-out folder"
    b = p.read_bytes()[:400_000]
    return 200, b.decode(errors="replace") + ("\n\n… (truncated at 400 KB)" if p.stat().st_size > 400_000 else "")


# ───────────────────────────── run detail

_DLOCK = {}


def detail(rid):
    """v0.18: one computation per request id at a time, shared by every poll for 3 s (several open tabs used to
    queue 4 s computations on the GIL and every poll took 20-45 s)."""
    import threading
    lk = _DLOCK.setdefault(rid, threading.Lock())
    with lk:
        hit = CACHE.get(("detail", rid))
        if hit and time.time() - hit[0] < 3:
            return hit[1]
        v = _detail(rid)
        CACHE[("detail", rid)] = (time.time(), v)
        return v


def _detail(rid):
    r = next((x for x in runs() if x["id"] == rid), None)
    if not r:
        return {"error": "unknown run"}
    ws = Path(r["ws"])
    d = ws / ".phaseb"
    st = yaml.safe_load((d / "state.yaml").read_text()) if (d / "state.yaml").exists() else {}
    st = st or {}
    ev = (d / "events.log").read_text().splitlines() if (d / "events.log").exists() else []
    lock = d / "run.lock"
    running = nivi_paths.lock_alive(lock)   # audit 2026-11-14 #16: the shared check
    current, active_step = None, None
    for ln in ev:
        m = re.match(r"\S+ LLM (\d+) (\S+) \((\w[\w.-]*)\)\s*(.*?) attempt (\d+)$", ln)
        if m:
            current = {"n": m.group(1), "role": m.group(2), "tier": m.group(3), "package": m.group(4).strip(),
                       "attempt": m.group(5), "since": ln.split()[0]}
        elif current and re.match(rf"\S+ LLM {current['n']} {re.escape(current['role'])}( ->|:)", ln):
            current = None
        m = re.match(r"\S+ == (\S+)", ln)
        if m:
            active_step = m.group(1)
    steps = []
    for s in STEPS:
        v = (st.get("steps") or {}).get(s)
        pend = not running and (st.get("pending") or {}).get("step") == s   # a running process has moved past it
        status = "done" if v == "done" else "waiting" if pend else "active" if (running and s == active_step) else "todo"
        if status == "todo" and not running and st.get("error") and s == active_step:
            status = "error"           # v0.28.4: the step the run stopped on (was shown as todo)
        steps.append({"id": s, "label": LABEL[s], "status": status})
    pk = []
    for k, p in (st.get("packages") or {}).items():
        pk.append({"key": k, "phase": p.get("phase"), "tier": p.get("tier"), "attempt": p.get("attempt"),
                   "review": p.get("review_round"), "tests_round": p.get("tests_round")})
    tok = {}
    for f in sorted((d / "logs").glob("*.out.json")) if (d / "logs").exists() else []:
        try:
            j = json.loads(f.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        u = j.get("usage") or {}
        c = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
        role = f.name[4:-len(".out.json")]
        t = tok.setdefault(role, {"sessions": 0, "turns": 0, "context": 0})
        t["sessions"] += 1
        t["turns"] += j.get("num_turns", 0) or 0
        t["context"] += c
    hit = CACHE.get(("phase-a", rid))         # globbing every Claude transcript is the board's main CPU cost
    if hit and time.time() - hit[0] < 15:
        pa = hit[1]
    else:
        pa = phase_a_sessions(r)
        CACHE[("phase-a", rid)] = (time.time(), pa)
    sessions = pa + phase_b_sessions(d, ev, running)
    for s in sessions:
        s["name"] = ROLE_NAME.get(s["role"], s["role"])
    sessions.sort(key=lambda s: s["started"])
    vm = vmodel(r, st, running, active_step)
    sc = CACHE.get(("stepcost", rid))          # v0.19.11: cost and value per step (scripts/stepcost.py, no LLM)
    if sc and time.time() - sc[0] < 30:
        stepcost = sc[1]
    else:
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("stepcost", Path(__file__).resolve().parent / "stepcost.py")
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            stepcost = m.collect(d.parent)
        except Exception:  # noqa: BLE001
            stepcost = []
        CACHE[("stepcost", rid)] = (time.time(), stepcost)
    return {"stepcost": stepcost, "run": r, "running": running, "current": current, "steps": steps, "packages": pk, "crew": CREW,
            "crew_name": CREW_NAME, "pending": None if running else st.get("pending"), "error": current_error(st, ws), "visits": st.get("visits", 0),
            "runs": st.get("runs", {}), "demo": st.get("demo"), "tokens": tok, "events": ev[-60:],
            "vmodel": vm, "sessions": sessions, "overview": overview(r, st, running, current, ev, vm),
            "conductor": None if running else conductor_job(d),
            "tasks": step_tasks(ev, running, (), live_llm(d.parent), d.parent) if running else conductor_tasks(d),
            "team_questions": team_questions(d, st, running),
            "heartbeat": heartbeat_of(d.parent) if running else None}


def team_questions(d, st, running):
    """v0.23.14: team (crew) questions Phase B posted for the PO, open ones first; answers sent from the board but not
    yet picked up by Phase B are marked 'sent'."""
    sent = {}
    for f in (d / "inbox").glob("*.json") if (d / "inbox").exists() else []:
        try:
            a = json.loads(f.read_text())
            sent[a.get("node")] = a.get("choice")
        except (ValueError, OSError):
            pass
    out = []
    for q in (st.get("team_questions") or {}).values():
        x = {k: q.get(k) for k in ("node", "pkg", "question", "options", "context", "at", "decided", "by", "decided_at",
                                   "advice", "label", "instruction", "effects")}
        x["sent"] = sent.get(q.get("node"))
        x["live"] = running
        out.append(x)
    return sorted(out, key=lambda x: (bool(x["decided"]), x.get("at") or ""))


def save_answer(body):
    """v0.23.14: the PO answers a team question on the board: validated against the open question, then handed to
    Phase B through `.phaseb/inbox/` (Phase B owns state.yaml; it records the decision and resumes that team)."""
    try:
        a = json.loads(body)
    except ValueError:
        return 400, "bad json"
    r = next((x for x in runs() if x["id"] == a.get("id")), None)
    if not r:
        return 404, "unknown request"
    d = Path(r["ws"]) / ".phaseb"
    try:
        st = yaml.safe_load((d / "state.yaml").read_text()) or {}
    except (OSError, yaml.YAMLError):
        return 409, "state not readable"
    q = (st.get("team_questions") or {}).get(a.get("node"))
    if not q or q.get("decided"):
        return 409, "this question is not open any more"
    if a.get("choice") not in q.get("options", []):
        return 400, "not one of the options"
    ins = str(a.get("instruction") or "").strip()
    if len(ins) > 3000:
        return 400, "the instruction is too long (max 3000 characters)"
    (d / "inbox").mkdir(exist_ok=True)
    (d / "inbox" / f"{int(time.time() * 1000)}.json").write_text(json.dumps(
        {"node": a["node"], "choice": a["choice"], "instruction": ins, "label": str(a.get("label") or "")[:80] or None,
         "by": "PO (board)", "at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}))
    return 200, f"{q.get('pkg')}: '{a.get('label') or a['choice']}' sent; Phase B picks it up within 10 s"


PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>NIVI Factory</title>
<script>try{const t=localStorage.getItem('nivi-theme');if(t==='light'||t==='dark')document.documentElement.dataset.theme=t}catch(_){}</script>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&display=swap">
<script src="https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/dompurify@3.1.6/dist/purify.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js"></script>
<style>
/* ── design tokens (light) ─────────────────────────────────────────────── */
:root{color-scheme:light;
 --bg:#f6f8fa;--surface:#ffffff;--surface-2:#f6f8fa;--surface-3:#eff2f5;--hover:#eef1f4;--border:#d1d9e0;--border-muted:#e4e8ec;
 --fg:#1f2328;--fg-muted:#59636e;--fg-subtle:#636c76;--accent:#0969da;--accent-bg:#ddf4ff;--accent-bd:#54aeff66;--tab-sel:#fd8c73;
 --ok:#1a7f37;--ok-bg:#dafbe1;--ok-bd:#4ac26b80;--ok-emph:#1f883d;
 --run:#0969da;--run-bg:#ddf4ff;--run-bd:#54aeff80;--run-emph:#0969da;
 --warn:#9a6700;--warn-bg:#fff8c5;--warn-bd:#d4a72c80;--warn-emph:#bf8700;
 --bad:#d1242f;--bad-bg:#ffebe9;--bad-bd:#ff818280;--bad-emph:#cf222e;
 --todo:#59636e;--todo-bg:#eff2f5;--todo-bd:#d1d9e0;--todo-emph:#818b98;
 --teal:#0f6e75;--teal-bg:#d4f5f3;--purple:#8250df;--purple-bg:#fbefff;--orange:#bc4c00;--orange-bg:#fff1e5;
 --term-bg:#0d1117;--term-hd:#161b22;--term-fg:#e6edf3;--term-mute:#8b949e;--term-run:#79c0ff;--term-err:#ff7b72;--term-user:#e3b341;--term-ok:#56d364;
 --code-bg:#eff2f5;--shadow-sm:0 1px 0 rgba(31,35,40,.04);--shadow-md:0 1px 3px rgba(31,35,40,.08),0 8px 24px rgba(66,74,83,.10);--overlay:rgba(31,35,40,.45);
 --wire:#818b98;--focus:#0969da;--prog-bg:rgba(212,167,44,.07);
 --sans:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",Helvetica,Arial,sans-serif;--mono:"JetBrains Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
/* ── dark tokens ── */
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){color-scheme:dark;
 --bg:#0d1117;--surface:#151b23;--surface-2:#1b222c;--surface-3:#212830;--hover:#212830;--border:#3d444d;--border-muted:#2a313c;
 --fg:#f0f6fc;--fg-muted:#9198a1;--fg-subtle:#8e97a1;--accent:#4493f8;--accent-bg:#1f6feb26;--accent-bd:#4493f866;--tab-sel:#f78166;
 --ok:#3fb950;--ok-bg:#2ea04326;--ok-bd:#2ea04366;--ok-emph:#238636;
 --run:#4493f8;--run-bg:#388bfd26;--run-bd:#388bfd66;--run-emph:#1f6feb;
 --warn:#d29922;--warn-bg:#bb800926;--warn-bd:#bb800966;--warn-emph:#9e6a03;
 --bad:#f85149;--bad-bg:#f8514926;--bad-bd:#f8514966;--bad-emph:#da3633;
 --todo:#9198a1;--todo-bg:#6e768126;--todo-bd:#3d444d;--todo-emph:#656c76;
 --teal:#39c5cf;--teal-bg:#39c5cf1f;--purple:#ab7df8;--purple-bg:#ab7df826;--orange:#f0883e;--orange-bg:#db6d2826;
 --term-bg:#010409;--term-hd:#0d1117;--code-bg:#2a313c;--shadow-sm:0 0 transparent;--shadow-md:0 8px 24px rgba(1,4,9,.6);--overlay:rgba(1,4,9,.7);--wire:#767f8a;--focus:#4493f8;--prog-bg:rgba(187,128,9,.08)}}
:root[data-theme="dark"]{color-scheme:dark;
 --bg:#0d1117;--surface:#151b23;--surface-2:#1b222c;--surface-3:#212830;--hover:#212830;--border:#3d444d;--border-muted:#2a313c;
 --fg:#f0f6fc;--fg-muted:#9198a1;--fg-subtle:#8e97a1;--accent:#4493f8;--accent-bg:#1f6feb26;--accent-bd:#4493f866;--tab-sel:#f78166;
 --ok:#3fb950;--ok-bg:#2ea04326;--ok-bd:#2ea04366;--ok-emph:#238636;
 --run:#4493f8;--run-bg:#388bfd26;--run-bd:#388bfd66;--run-emph:#1f6feb;
 --warn:#d29922;--warn-bg:#bb800926;--warn-bd:#bb800966;--warn-emph:#9e6a03;
 --bad:#f85149;--bad-bg:#f8514926;--bad-bd:#f8514966;--bad-emph:#da3633;
 --todo:#9198a1;--todo-bg:#6e768126;--todo-bd:#3d444d;--todo-emph:#656c76;
 --teal:#39c5cf;--teal-bg:#39c5cf1f;--purple:#ab7df8;--purple-bg:#ab7df826;--orange:#f0883e;--orange-bg:#db6d2826;
 --term-bg:#010409;--term-hd:#0d1117;--code-bg:#2a313c;--shadow-sm:0 0 transparent;--shadow-md:0 8px 24px rgba(1,4,9,.6);--overlay:rgba(1,4,9,.7);--wire:#767f8a;--focus:#4493f8;--prog-bg:rgba(187,128,9,.08)}
/* ── base ── */
*{box-sizing:border-box}[hidden]{display:none!important}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 var(--sans);font-feature-settings:"cv11","ss01";-webkit-font-smoothing:antialiased}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
code,kbd,.mono{font-family:var(--mono);font-size:12.5px}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px;border-radius:4px}
button{font:inherit;color:inherit}
.ic{width:16px;height:16px;flex:none;vertical-align:text-bottom;fill:currentColor}
.m{color:var(--fg-muted)}.g{color:var(--ok)}.r{color:var(--bad)}.y{color:var(--warn)}.b{color:var(--run)}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
select,input[type=search]{background:var(--surface);color:var(--fg);border:1px solid var(--border);border-radius:6px;padding:5px 10px;font:inherit;font-size:13px;max-width:100%;min-height:32px}
select:hover,input[type=search]:hover{border-color:var(--fg-subtle)}
table{width:100%;border-collapse:collapse;font-size:13px}td,th{padding:7px 10px;border-bottom:1px solid var(--border-muted);text-align:left;vertical-align:top}
th{color:var(--fg-muted);font-weight:500;font-size:12px;background:var(--surface-2)}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
tr:last-child td{border-bottom:0}
.bar{height:4px;background:var(--accent);border-radius:2px;margin-top:5px;opacity:.85}
/* ── buttons, pills, counters ── */
.btn{display:inline-flex;align-items:center;gap:6px;background:var(--surface-2);color:var(--fg);border:1px solid var(--border);border-radius:6px;padding:4px 12px;font-size:13px;font-weight:500;cursor:pointer;min-height:30px;margin-right:6px;line-height:1.2}
.btn:hover{background:var(--hover);border-color:var(--fg-subtle)}.btn.pri{background:var(--ok-emph);border-color:transparent;color:#fff}.btn.pri:hover{filter:brightness(1.07)}
.btn.g{background:var(--surface)}.btn.icon{padding:0;width:32px;height:32px;justify-content:center;margin:0}
.pill{display:inline-flex;align-items:center;gap:4px;font-size:12px;font-weight:500;line-height:18px;padding:0 8px;border-radius:999px;border:1px solid var(--todo-bd);background:var(--todo-bg);color:var(--todo);white-space:nowrap}
.pill .ic{width:12px;height:12px}
.pill.done,.pill.ok{color:var(--ok);background:var(--ok-bg);border-color:var(--ok-bd)}
.pill.active,.pill.current,.pill.run{color:var(--run);background:var(--run-bg);border-color:var(--run-bd)}
.pill.waiting,.pill.warn{color:var(--warn);background:var(--warn-bg);border-color:var(--warn-bd)}
.pill.error,.pill.bad{color:var(--bad);background:var(--bad-bg);border-color:var(--bad-bd)}
.pill.partial{color:var(--teal);background:var(--teal-bg);border-color:var(--teal)}
.pill.skipped{color:var(--warn);background:transparent;border-style:dashed;border-color:var(--warn-bd)}
.cnt{display:inline-block;min-width:20px;padding:0 6px;font-size:12px;font-weight:500;line-height:18px;border-radius:999px;background:var(--surface-3);color:var(--fg);text-align:center}
.cnt.run{background:var(--run-emph);color:#fff}
.empty{display:block;color:var(--fg-muted);font-size:13px;padding:18px 16px;border:1px dashed var(--border);border-radius:8px;text-align:center;background:var(--surface-2)}
span.empty{display:block}
/* ── top bar ── */
.top{position:sticky;top:0;z-index:20;background:var(--surface);border-bottom:1px solid var(--border)}
.topi{display:flex;align-items:center;gap:12px;padding:10px 24px;max-width:1680px;margin:0 auto;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:10px;font-weight:600;font-size:15px;white-space:nowrap}.brand svg{width:26px;height:26px}
.slash{color:var(--border);font-size:20px;font-weight:300}
#sel{min-width:220px;max-width:520px;font-weight:500}
.sp{flex:1}
.live{display:inline-flex;align-items:center;gap:8px;font-size:12.5px;color:var(--fg-muted);white-space:nowrap}
.ldot{width:8px;height:8px;border-radius:50%;background:var(--todo-emph);flex:none}
.live.on .ldot{background:var(--ok);box-shadow:0 0 0 0 var(--ok);animation:ping 1.6s infinite}.live.on b{color:var(--ok)}
.live.wait .ldot{background:var(--warn)}.live.wait b{color:var(--warn)}.live.err .ldot{background:var(--bad)}.live.err b{color:var(--bad)}
.live b{font-weight:600;color:var(--fg)}
@keyframes ping{0%{box-shadow:0 0 0 0 var(--ok-bd)}70%{box-shadow:0 0 0 7px transparent}100%{box-shadow:0 0 0 0 transparent}}
@keyframes pulse{0%,100%{box-shadow:0 0 0 0 var(--run-bd)}50%{box-shadow:0 0 0 5px transparent}}
@keyframes apulse{0%,100%{box-shadow:0 0 0 2px var(--run-bd)}50%{box-shadow:0 0 0 5px transparent}}
/* ── layout ── */
.wrap{max-width:1680px;margin:0 auto;padding:20px 24px 48px;display:grid;gap:20px}
.rh{display:grid;grid-template-columns:minmax(0,1fr) minmax(320px,480px);gap:20px;align-items:start}
.crumb{font-size:13px;color:var(--fg-muted);display:flex;gap:6px;align-items:center;flex-wrap:wrap}.crumb b{color:var(--fg);font-weight:600}
.rtitle{font-size:22px;line-height:1.3;font-weight:600;margin:4px 0 10px;letter-spacing:-.01em}
.meta{display:flex;gap:8px;flex-wrap:wrap;align-items:center;font-size:12.5px;color:var(--fg-muted)}
.meta .mi2{display:inline-flex;align-items:center;gap:5px}
.callout{border:1px solid var(--border);border-radius:8px;background:var(--surface);padding:12px 14px;display:grid;gap:6px;box-shadow:var(--shadow-sm)}
.callout .ct{display:flex;gap:8px;align-items:center;font-weight:600;font-size:13.5px}
.callout .cx{font-size:13px;color:var(--fg-muted)}.callout .cx b{color:var(--fg)}
.callout.you{border-color:var(--warn-bd);background:var(--warn-bg)}.callout.you .ct{color:var(--warn)}
.callout.work{border-color:var(--run-bd)}.callout.work .ct{color:var(--run)}
.callout.done{border-color:var(--ok-bd)}.callout.done .ct{color:var(--ok)}
.callout.error{border-color:var(--bad-bd);background:var(--bad-bg)}.callout.error .ct{color:var(--bad)}
.callout .cx.err{white-space:pre-wrap;font-family:var(--mono);font-size:12px;max-height:120px;overflow:auto}
.opts{display:flex;gap:6px;flex-wrap:wrap}.opts code{background:var(--surface);border:1px solid var(--border);border-radius:6px;padding:1px 7px}
.cmd{display:flex;align-items:stretch;border:1px solid var(--border);border-radius:6px;background:var(--surface);overflow:hidden}
.cmd code{flex:1;padding:6px 10px;white-space:nowrap;overflow:auto;font-size:13px;color:var(--fg)}
.cmd button{border:0;border-left:1px solid var(--border);background:var(--surface-2);padding:0 10px;cursor:pointer;display:flex;align-items:center;gap:5px;font-size:12px;color:var(--fg-muted)}
.cmd button:hover{color:var(--fg);background:var(--hover)}.cmd button.ok{color:var(--ok)}
/* ── stepper ── */
.stepw{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:14px 16px 12px;overflow-x:auto;box-shadow:var(--shadow-sm)}
.sgrp{display:grid;grid-template-columns:4fr 6fr;gap:12px;min-width:960px;margin-bottom:10px;font-size:11.5px;color:var(--fg-muted);font-weight:500}
.sgrp span{border-bottom:1px solid var(--border-muted);padding-bottom:4px}
.stepper{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(10,minmax(0,1fr));min-width:960px}
.stepper li{position:relative;padding:0 6px;text-align:center;cursor:pointer;border-radius:8px}
.stepper li:hover .sl{color:var(--accent)}
.stepper li::before{content:"";position:absolute;top:13px;left:calc(-50% + 18px);right:calc(50% + 18px);height:2px;background:var(--border)}
.stepper li:first-child::before{display:none}.stepper li.done::before,.stepper li.partial::before,.stepper li.active::before,.stepper li.waiting::before{background:var(--ok-emph)}
.stepper .sc2{width:28px;height:28px;margin:0 auto 6px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:600;border:2px solid var(--border);background:var(--surface);color:var(--fg-muted);position:relative;z-index:1}
.stepper li.done .sc2{background:var(--ok-emph);border-color:var(--ok-emph);color:#fff}
.stepper li.active .sc2{border-color:var(--run);color:var(--run);background:var(--run-bg);animation:pulse 1.6s infinite}
.stepper li.waiting .sc2{border-color:var(--warn);color:var(--warn);background:var(--warn-bg)}
.stepper li.partial .sc2{border-color:var(--teal);color:var(--teal);background:var(--teal-bg)}
.stepper li.skipped .sc2{border-style:dashed;border-color:var(--warn-bd);color:var(--warn)}
.stepper li.sel .sc2{outline:2px solid var(--accent);outline-offset:2px}
.stepper .sl{font-size:12.5px;font-weight:500;line-height:1.3;color:var(--fg);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.stepper li.todo .sl{color:var(--fg-muted)}.stepper .ss{font-size:11.5px;color:var(--fg-muted);margin-top:2px}
.stepper li.active .ss{color:var(--run)}.stepper li.waiting .ss{color:var(--warn)}.stepper li.done .ss{color:var(--ok)}
/* ── KPIs ── */
.kpis{display:grid;gap:12px;grid-template-columns:repeat(5,minmax(0,1fr))}
.kpi{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:10px 14px;min-width:0;box-shadow:var(--shadow-sm)}
.kpi .kl2{font-size:12.5px;color:var(--fg-muted);display:flex;gap:6px;align-items:center}
.kpi b{display:block;font-size:20px;font-weight:600;font-variant-numeric:tabular-nums;letter-spacing:-.01em;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kpi b small{font-size:13px;font-weight:500;color:var(--fg-muted)}
.kpi .ks{font-size:12px;color:var(--fg-muted);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kpi .pb{height:6px;border-radius:3px;background:var(--surface-3);overflow:hidden;margin-top:8px}.kpi .pb i{display:block;height:100%;background:var(--ok-emph)}.kpi .pb i.over{background:var(--bad-emph)}.kpi .pb i.hi{background:var(--warn-emph)}
.kpi.tok{border-color:var(--accent-bd)}
/* ── tabs ── */
.tabs{display:flex;gap:2px;border-bottom:1px solid var(--border);overflow-x:auto;overflow-y:hidden;scrollbar-width:none;position:sticky;top:53px;z-index:15;background:var(--bg)}
.tabs button{display:inline-flex;align-items:center;gap:7px;background:none;border:0;border-bottom:2px solid transparent;padding:10px 12px 9px;font-size:14px;color:var(--fg-muted);cursor:pointer;white-space:nowrap;border-radius:6px 6px 0 0;margin-bottom:-1px}
.tabs button:hover{color:var(--fg);background:var(--hover)}
.tabs button[aria-selected="true"]{color:var(--fg);font-weight:600;border-bottom-color:var(--tab-sel)}
.tabs .tsep{flex:1;min-width:8px}
.tab{display:none;gap:20px}.tab.on{display:grid}
/* ── panels ── */
.panel{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:16px;min-width:0;box-shadow:var(--shadow-sm)}
.panel>h2,.panel .ph h2{font-size:15px;font-weight:600;margin:0 0 4px;letter-spacing:-.005em;color:var(--fg)}
.ph{display:flex;gap:12px;align-items:baseline;flex-wrap:wrap;margin-bottom:4px}.ph h2{margin:0!important}.ph .sp{flex:1}
.hint{color:var(--fg-muted);font-size:13px;margin:0 0 12px}
details.about{margin:0 0 12px;font-size:13px;color:var(--fg-muted)}details.about>summary{cursor:pointer;color:var(--fg-muted);width:max-content;list-style:none;display:inline-flex;align-items:center;gap:6px;font-size:12.5px}
details.about>summary::-webkit-details-marker{display:none}details.about>summary:hover{color:var(--accent)}
details.about>summary::before{content:"";width:6px;height:6px;border-right:1.5px solid currentColor;border-bottom:1.5px solid currentColor;transform:rotate(-45deg);transition:transform .15s;margin-right:2px}
details.about[open]>summary::before{transform:rotate(45deg)}details.about p{margin:8px 0 0;max-width:110ch}
.cols{display:grid;gap:20px;grid-template-columns:minmax(0,3fr) minmax(0,2fr);align-items:start}
.cols2{display:grid;gap:20px;grid-template-columns:minmax(0,1fr) minmax(0,1fr);align-items:start}
.stack{display:grid;gap:20px;min-width:0;align-content:start}
.pbn{display:block;margin-top:6px;font-size:11px;line-height:1.35;color:var(--fg-muted);font-weight:400;white-space:normal}.vchips{display:flex;flex-wrap:wrap;gap:4px;margin-top:6px}.vchip{font:600 10.5px/1 ui-monospace,SFMono-Regular,Menlo,monospace;padding:3px 6px;border-radius:999px;background:var(--accent-bg);color:var(--accent);border:1px solid var(--accent-bd)}.vchip.none{background:var(--surface-3);color:var(--fg-subtle);border-color:var(--border);font-family:inherit;font-weight:500}#pipe .step.pbv{cursor:pointer}#pipe .step.vhl{outline:2px solid var(--accent);outline-offset:1px}#vm.vdim .lv:not(.vhl){opacity:.35}#vm .lv{transition:opacity .15s,box-shadow .15s}#vm .lv.vhl{box-shadow:0 0 0 2px var(--accent)}.pbref{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:8px;font-size:11.5px}.pbs{padding:2px 8px;border-radius:999px;border:1px solid var(--border);background:var(--surface);color:var(--fg-muted)}.pbs.done{border-color:var(--ok-bd);color:var(--ok)}.pbs.active{border-color:var(--run-bd);background:var(--run-bg);color:var(--run);font-weight:600}.pbs.waiting{border-color:var(--warn-bd);background:var(--warn-bg);color:var(--warn)}
.sk-x{cursor:pointer}.sk-x:hover{background:var(--hover)}.sk-x.run:hover{background:var(--run-bg)}.sk-x:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}.sk-cv{display:inline-block;width:14px;color:var(--fg-subtle);font-family:inherit}.sk-log{border-top:1px solid var(--border);background:var(--surface-2);padding:8px 12px 10px}.sk-lh{font-size:12px;color:var(--fg-muted);margin-bottom:6px;line-height:1.5}.sk-lh code{font-size:11.5px;background:var(--surface-3);padding:1px 5px;border-radius:4px}.sk-pre{margin:0;max-height:320px;overflow:auto;background:#0d1117;color:#d1d9e0;border-radius:6px;padding:10px 12px;font:11.5px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre-wrap;word-break:break-all}.sk-err{color:#ff7b72;font-weight:600}
.sk{margin-top:10px;width:100%;flex-basis:100%;box-sizing:border-box;background:var(--surface);border:1px solid var(--border);border-radius:8px;overflow:hidden;color:var(--fg)}.sk-h{display:flex;align-items:center;gap:10px;padding:8px 12px;border-bottom:1px solid var(--border);font-size:12px;font-weight:600}.sk-h .sk-c{color:var(--fg-subtle);font-weight:500}.sk-bar{flex:1;max-width:220px;height:6px;border-radius:3px;background:var(--border);overflow:hidden;margin-left:auto}.sk-bar i{display:block;height:100%;background:var(--ok-emph,var(--ok))}.sk-r{display:grid;grid-template-columns:22px minmax(180px,260px) minmax(0,1fr) 120px;gap:10px;align-items:center;padding:7px 12px;font-size:12.5px;line-height:1.35}.sk-r+.sk-r{border-top:1px solid var(--border)}.sk-i{width:18px;height:18px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-size:10.5px;font-weight:700;color:#fff;background:var(--fg-subtle)}.sk-n{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.sk-d{color:var(--fg-subtle);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.sk-t{text-align:right;font-variant-numeric:tabular-nums;color:var(--fg-subtle);white-space:nowrap}.sk-r.ok .sk-i{background:var(--ok-emph,var(--ok))}.sk-r.bad .sk-i{background:var(--bad-emph,var(--bad))}.sk-r.bad .sk-n{color:var(--bad)}.sk-r.warn{background:var(--warn-bg)}.sk-r.warn .sk-i{background:var(--warn-emph,var(--warn))}.sk-r.run{background:var(--run-bg)}.sk-r.run .sk-n{font-weight:600}.sk-r.run .sk-t{color:var(--fg);font-weight:600}.sk-r.run .sk-i{background:transparent;border:2px solid var(--ok-emph,var(--ok));border-top-color:transparent;animation:skspin 1s linear infinite}.sk-r.mute .sk-i{background:transparent;border:1.5px dashed var(--fg-subtle)}.sk-r.mute .sk-n,.sk-r.mute .sk-d{color:var(--fg-subtle)}@keyframes skspin{to{transform:rotate(360deg)}}@media (max-width:760px){.sk-r{grid-template-columns:22px minmax(0,1fr) auto}.sk-d{grid-column:2/4;grid-row:2}}
.now{display:flex;gap:10px;align-items:flex-start;margin-top:12px;padding:10px 12px;border-radius:8px;background:var(--run-bg);border:1px solid var(--run-bd);font-size:13px}
.dot{width:8px;height:8px;border-radius:50%;background:var(--run);animation:pulse 1.6s infinite;flex:none;margin-top:6px}
.wait{border:1px solid var(--warn-bd);background:var(--warn-bg);border-radius:8px;padding:12px;margin-top:12px;font-size:13px}.wait b{color:var(--warn)}.wait code{background:var(--surface);padding:1px 6px;border-radius:4px}
.err{border:1px solid var(--bad-bd);background:var(--bad-bg);border-radius:8px;padding:12px;margin-top:12px;white-space:pre-wrap;font-size:13px}
.runs{max-height:360px;overflow:auto}.runs span.pill{margin:2px 6px 2px 0;font-family:var(--mono);font-size:11.5px}.rsum{display:flex;gap:8px;margin-bottom:10px;font-size:13px;color:var(--fg-muted)}
/* build pipeline (Phase B steps) */
.pipe{display:flex;flex-wrap:wrap;gap:6px}.step{flex:1 1 120px;min-width:110px;border-radius:8px;padding:8px 10px;background:var(--surface-2);border:1px solid var(--border);font-size:12.5px;font-weight:500;border-left:3px solid var(--todo-emph)}
.step small{display:block;color:var(--fg-muted);font-size:11px;font-family:var(--mono);font-weight:400}
.step.done{border-left-color:var(--ok-emph)}.step.active{border-left-color:var(--run);background:var(--run-bg);animation:pulse 1.6s infinite}.step.waiting{border-left-color:var(--warn);background:var(--warn-bg)}
.pkg{padding:10px 0;border-bottom:1px solid var(--border-muted)}.pkg:last-child{border:0}.pkg .k{font-size:12px;color:var(--fg-muted);margin-bottom:6px;word-break:break-all;font-family:var(--mono)}
.crew{display:flex;gap:4px;flex-wrap:wrap}.crew span{flex:1 1 70px;text-align:center;padding:4px;border-radius:6px;background:var(--surface-3);color:var(--fg-muted);font-size:12px}
.crew span.done{background:var(--ok-bg);color:var(--ok)}.crew span.active{background:var(--run-emph);color:#fff;animation:pulse 1.6s infinite}
/* ── V-model ── */
.vm{display:grid;grid-template-columns:minmax(0,1fr) 36px minmax(0,1fr);gap:8px 0;align-items:stretch}
.vm .lv{border-radius:8px;padding:10px 12px;background:var(--surface-2);border:1px solid var(--border);border-left:4px solid var(--todo-emph);cursor:pointer;min-width:0}
.vm .lv:hover{border-color:var(--fg-subtle)}.vm .lv.sel{outline:2px solid var(--accent);outline-offset:1px}
.vm .lv.done{border-left-color:var(--ok-emph)}.vm .lv.active{border-left-color:var(--run);animation:pulse 1.6s infinite}.vm .lv.waiting{border-left-color:var(--warn)}.vm .lv.partial{border-left-color:var(--teal)}
.lv .h{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}.lv .c{font:600 12px var(--mono);color:var(--accent)}.lv .nm{font-weight:600}
.lv .st{margin-left:auto}
.lv .p{font-size:12.5px;color:var(--fg-muted);margin-top:3px}.lv .mt{font-size:12.5px;margin-top:4px}
.vm .link{display:flex;align-items:center;justify-content:center;color:var(--fg-subtle)}
.vm .lv.l{margin-right:calc(var(--i)*4%)}.vm .lv.rr{margin-left:calc(var(--i)*4%)}
.vtitle{display:grid;grid-template-columns:1fr 36px 1fr;font-size:12px;color:var(--fg-muted);font-weight:500;margin-bottom:8px}.vtitle span:last-child{text-align:right}
.lvd{margin-top:14px;border-top:1px solid var(--border-muted);padding-top:12px}
.files{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.files a,.flink{font:12px var(--mono);color:var(--fg);background:var(--surface-2);border:1px solid var(--border);border-radius:6px;padding:3px 8px;text-decoration:none;word-break:break-all}
.files a:hover,.flink:hover{border-color:var(--accent);color:var(--accent);text-decoration:none}
.vd{font:600 10.5px var(--sans);padding:0 6px;border-radius:999px;margin-left:6px;border:1px solid}.vd.GO,.vd.APPROVE{background:var(--ok-bg);color:var(--ok);border-color:var(--ok-bd)}.vd.RETURN,.vd.REJECT{background:var(--bad-bg);color:var(--bad);border-color:var(--bad-bd)}
/* ── agent shells ── */
.chips{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px}
.chips button{background:var(--surface);color:var(--fg);border:1px solid var(--border);border-radius:999px;padding:3px 12px;font-size:12.5px;cursor:pointer;min-height:28px}
.chips button:hover{background:var(--hover)}.chips button.on{background:var(--accent-bg);border-color:var(--accent-bd);color:var(--accent);font-weight:500}
.shells{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(min(100%,460px),1fr))}
.sh{background:var(--term-bg);border:1px solid var(--border);border-radius:8px;overflow:hidden;display:flex;flex-direction:column;min-width:0}
.sh.running{border-color:var(--run);box-shadow:0 0 0 1px var(--run-bd)}
.sh .hd{display:flex;gap:8px;align-items:center;padding:8px 12px;background:var(--term-hd);border-bottom:1px solid #30363d;cursor:pointer;flex-wrap:wrap;color:var(--term-fg)}
.sh .hd:hover{background:#1c2128}
.sh .hd .ro{font:600 12.5px var(--mono)}.sh .hd .lb{font-size:11.5px;color:var(--term-mute);word-break:break-all}.sh .hd .us{margin-left:auto;font-size:11.5px;color:var(--term-mute)}
.sd{width:8px;height:8px;border-radius:50%;background:#6e7681;flex:none}.sh.running .sd{background:#58a6ff;animation:pulse 1.6s infinite}.sd.ok{background:#3fb950}.sd.bad{background:#f85149}.sd.wt{background:#d29922}
.sh .bd{font:12px/1.55 var(--mono);max-height:320px;overflow:auto;padding:10px 12px;white-space:pre-wrap;word-break:break-word;color:var(--term-fg)}
.sh .bd .run{color:var(--term-run)}.sh .bd .out{color:var(--term-mute)}.sh .bd .err{color:var(--term-err);border:0;background:none;padding:0;margin:0}.sh .bd .say{color:var(--term-fg)}.sh .bd .user{color:var(--term-user)}.sh .bd .end{color:var(--term-ok)}.sh .bd .m{color:var(--term-mute)}
.agi{margin:4px 0 8px;padding:10px 12px;border:1px solid var(--border);border-left:3px solid var(--accent,#1f6feb);border-radius:8px;font-size:13px}#agidle .sk{margin-bottom:12px}
.sh{position:relative}.sh .shnew{position:absolute;right:14px;bottom:12px;font:12px var(--sans,inherit);padding:3px 10px;border-radius:12px;border:1px solid var(--border);background:var(--accent,#1f6feb);color:#fff;cursor:pointer}
.sh .bd div{margin-bottom:3px}.sh .sm{padding:8px 12px;font-size:12.5px;color:var(--term-mute);border-top:1px solid #30363d}
.more{all:unset;cursor:pointer;color:var(--accent);font-size:13px;margin-top:12px;display:inline-block}.more:focus-visible{outline:2px solid var(--focus)}
/* ── file viewer ── */
.ov{position:fixed;inset:0;background:var(--overlay);display:none;align-items:center;justify-content:center;padding:24px;z-index:50}.ov.on{display:flex}
.ov .bx{background:var(--surface);border:1px solid var(--border);border-radius:12px;width:min(1100px,100%);max-height:100%;display:flex;flex-direction:column;box-shadow:var(--shadow-md);overflow:hidden}
.ov .tt{display:flex;gap:8px;align-items:center;padding:10px 14px;border-bottom:1px solid var(--border);font:12.5px var(--mono);word-break:break-all;background:var(--surface-2)}
.ov .tt #ovt{flex:1}
.seg2{display:inline-flex;border:1px solid var(--border);border-radius:6px;overflow:hidden}.seg2 button{background:var(--surface);border:0;padding:3px 12px;font:500 12.5px var(--sans);cursor:pointer;color:var(--fg-muted)}.seg2 button+button{border-left:1px solid var(--border)}
.seg2 button.on{background:var(--accent-bg);color:var(--accent)}
.ov pre{margin:0;padding:16px;overflow:auto;font:12.5px/1.55 var(--mono);white-space:pre-wrap;word-break:break-word}
.md{padding:20px 28px;overflow:auto;line-height:1.65;font-size:14px}.md h1,.md h2,.md h3,.md h4{line-height:1.3;margin:1.3em 0 .5em;font-weight:600}
.md h1,.md h2{border-bottom:1px solid var(--border-muted);padding-bottom:.3em}.md h1{font-size:1.6em}.md h2{font-size:1.3em}.md h3{font-size:1.1em}.md h4{font-size:1em}
.md code{background:var(--code-bg);padding:1px 5px;border-radius:4px}
.md pre{background:var(--surface-2);border:1px solid var(--border);border-radius:8px;padding:12px;overflow:auto;white-space:pre}.md pre code{background:none;padding:0}
.md table{border-collapse:collapse;width:auto;max-width:100%;display:block;overflow:auto;margin:10px 0;font-size:13px}.md th,.md td{border:1px solid var(--border);padding:6px 10px;vertical-align:top}.md th{background:var(--surface-2);color:var(--fg);font-weight:600}
.md tr:nth-child(even) td{background:var(--surface-2)}.md blockquote{margin:0;padding:4px 14px;border-left:4px solid var(--border);color:var(--fg-muted)}
.md ul,.md ol{padding-left:24px}.md hr{border:0;border-top:1px solid var(--border)}.md img{max-width:100%}
.md .mermaid{background:var(--surface-2);border:1px solid var(--border-muted);border-radius:8px;padding:12px;overflow:auto;text-align:center}.md .fm{color:var(--fg-muted);font-size:12px}
/* ── modes ── */
.mbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:6px}
.mh{font-size:14px;font-weight:600;margin:20px 0 10px}.mg{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr))}
.mc{display:block;border:1px solid var(--border);border-radius:10px;padding:14px 16px;background:var(--surface);cursor:pointer;font-size:13px}.mc:hover{border-color:var(--fg-subtle)}
.mc.on{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset;background:var(--accent-bg)}.mc.dis{opacity:.55;cursor:not-allowed}.mc input{margin-right:6px;accent-color:var(--accent)}.mc b{font-size:14px}
.mc p{margin:6px 0;color:var(--fg-muted)}.mc p b{font-size:inherit;color:var(--fg)}.mc ul{margin:4px 0 0;padding-left:18px;color:var(--fg-muted)}.mc li{margin:2px 0}
.mc code{background:var(--code-bg);padding:1px 5px;border-radius:4px}
/* ── architecture ── */
.apipe{display:flex;gap:4px;flex-wrap:wrap;margin:6px 0 10px;align-items:center}.apipe span{padding:2px 9px;border-radius:999px;font-size:12px;border:1px solid var(--border);color:var(--fg-muted)}
.apipe .done{color:var(--ok);border-color:var(--ok-bd);background:var(--ok-bg)}.apipe .active{color:#fff;background:var(--run-emph);border-color:var(--run-emph);animation:apulse 1.6s infinite}.apipe .waiting{color:var(--warn);border-color:var(--warn-bd);background:var(--warn-bg)}
.apipe .sep{border:0;padding:0;color:var(--fg-subtle)}
.awrap{overflow:auto;padding:4px}.arch{position:relative}.arch svg{position:absolute;left:0;top:0;pointer-events:none}.arch svg path.l{pointer-events:stroke}
.ab{position:absolute;width:250px;border:1px solid var(--border);border-radius:10px;background:var(--surface);padding:10px 12px;box-sizing:border-box;cursor:pointer;box-shadow:var(--shadow-sm)}
.ab h3{margin:0 0 2px;font-size:14px;font-weight:600}.ab .rp{font-size:11px;color:var(--fg-muted);margin-bottom:6px}.ab .rp i{font-style:normal;margin-left:4px}
.at{border-radius:6px;padding:5px 8px;margin:4px 0;font-size:12px;border:1px solid var(--border-muted);background:var(--surface-2)}.at b{display:block;font-weight:600}.at .m{font-size:11px}
.at.todo{border-left:4px solid var(--todo-emph)}.at.tests{border-left:4px solid var(--warn)}.at.code{border-left:4px solid var(--orange)}.at.review{border-left:4px solid var(--purple)}.at.done{border-left:4px solid var(--ok-emph)}.at.out{border-style:dashed;opacity:.6}.at.backlog{opacity:.75;border-left:4px solid var(--border)}
.at.nowt{border-color:var(--run);box-shadow:0 0 0 2px var(--run);animation:apulse 1.6s infinite}.at .wk{color:var(--run);font-weight:600;font-size:11px}
.ab.busy{box-shadow:0 0 0 2px var(--run-bd)}.ab.hub{background:var(--surface-2)}.ab.hub h3:after{content:'  · gateway: every message passes here';font-weight:400;font-size:11px;color:var(--fg-muted)}.ab.hub .tm{display:flex;gap:8px;flex-wrap:wrap}.ab.hub .at{flex:1 1 200px}
.arch path.l{fill:none;stroke-width:1.8;opacity:.9}.arch path.l.flow{stroke-dasharray:6 5;animation:aflow 1s linear infinite}
.arch path.hit{fill:none;stroke:transparent;stroke-width:12;pointer-events:stroke}.arch g.lk rect{fill:var(--surface);stroke-width:1;pointer-events:all}
.arch g.lk{transition:opacity .15s}.arch.foc g.lk{opacity:.12}.arch.foc g.lk.hl{opacity:1}.arch.foc g.lk.hl path.l{stroke-width:3;opacity:1}.arch.foc .ab{opacity:.55}.arch.foc .ab.hl{opacity:1}
@keyframes aflow{to{stroke-dashoffset:-11}}.arch text{font:600 11px var(--mono)}
.ab.asel{outline:2px solid var(--accent);outline-offset:1px}.ab .stk{font-size:11px;color:var(--fg-muted);margin:-2px 0 4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ab .rp{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.oth{margin-top:12px;font-size:13px;color:var(--fg-muted)}.oth summary{cursor:pointer}.oth .oe{display:inline-block;border:1px dashed var(--border);border-radius:8px;padding:4px 9px;margin:6px 6px 0 0}.oth .oe b{color:var(--fg);font:600 12px var(--mono)}
/* ── kanban ── */
.kbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:10px}.kbar .chips{margin:0}
.ksum{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;font-size:12.5px}.ksum>span{background:var(--surface-2);border:1px solid var(--border);border-radius:999px;padding:1px 10px;color:var(--fg-muted)}.ksum b{color:var(--fg)}
.kwrap{overflow-x:auto;border:1px solid var(--border);border-radius:10px}.kb{display:grid;grid-template-columns:200px repeat(var(--nc),minmax(180px,1fr));min-width:calc(200px + var(--nc)*180px)}
.kb .kh{position:sticky;top:0;background:var(--surface-2);padding:9px 10px;border-bottom:1px solid var(--border);font-size:12.5px;font-weight:600;z-index:1}.kb .kh small{display:block;font-weight:400;color:var(--fg-muted);font-size:11px}
.kb .kl{padding:10px;border-bottom:1px solid var(--border-muted);border-right:1px solid var(--border-muted);background:var(--surface);font-size:12.5px}.kb .kl b{display:block;font-size:13.5px}.kb .kl .m{font-size:11.5px}
.kb .kl .ic2{display:inline-block;font:600 11px var(--mono);padding:0 6px;border-radius:6px;background:var(--surface-3);margin-top:4px}
.kb .kg{background:var(--warn-bg);color:var(--warn);border:1px solid var(--warn-bd);border-bottom:0;border-radius:8px 8px 0 0;padding:5px 10px;font-size:12px;font-weight:600;text-align:center}
.kb .kh.kp{box-shadow:inset 0 2px 0 var(--warn)}.kb .kc.kp{background:var(--prog-bg)}
.kb .kl.now{box-shadow:inset 3px 0 0 var(--ok)}.kb .kn{display:block;color:var(--ok);font-size:11.5px;font-weight:600;margin-bottom:3px}
.kb .kc{padding:8px;border-bottom:1px solid var(--border-muted);display:flex;flex-direction:column;gap:6px;min-height:44px}.kb .kc.on{background:var(--surface-2)}.kb .kc.on.kp{background:var(--prog-bg)}
.kd{background:var(--surface);border:1px solid var(--border);border-left:3px solid var(--todo-emph);border-radius:6px;padding:7px 9px;cursor:pointer;font-size:12px;box-shadow:var(--shadow-sm)}.kd:hover{border-color:var(--accent)}
.kd.done{border-left-color:var(--ok-emph)}.kd.code,.kd.tests,.kd.review{border-left-color:var(--run)}.kd.backlog,.kd.out{opacity:.8}.kd.out{border-left-color:var(--purple)}
.kd .i{font:600 11.5px var(--mono);color:var(--accent)}.kd .t{color:var(--fg);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;margin:2px 0}.kd .u{color:var(--fg-muted);font-size:11px}
.kd .ev{display:flex;gap:4px;flex-wrap:wrap;margin-top:4px}.kd .ev span{font-size:10.5px;padding:0 5px;border-radius:5px;background:var(--surface-3);color:var(--fg-muted)}.kd .ev .PASS{color:var(--ok);background:var(--ok-bg)}.kd .ev .FAIL{color:var(--bad);background:var(--bad-bg)}
.kmore{all:unset;cursor:pointer;color:var(--accent);font-size:12px}
.kd .rs{float:right;font:600 10.5px var(--sans);padding:0 6px;border-radius:999px;border:1px solid}.kd .rs.pass{background:var(--ok-bg);color:var(--ok);border-color:var(--ok-bd)}.kd .rs.fail{background:var(--bad-bg);color:var(--bad);border-color:var(--bad-bd)}
.kd .rs.partial{background:var(--warn-bg);color:var(--warn);border-color:var(--warn-bd)}.kd .rs.unknown{background:var(--surface-3);color:var(--fg-muted);border-color:transparent}
/* ── development stage track ── */
.trk{display:flex;align-items:stretch;gap:0;margin-bottom:14px;overflow-x:auto}.trk .seg{flex:1 1 0;min-width:140px;padding:10px 14px;border:1px solid var(--border);background:var(--surface-2);position:relative}
.trk .seg:first-child{border-radius:8px 0 0 8px;flex:1.3 1 0}.trk .seg:last-child{border-radius:0 8px 8px 0}.trk .seg+.seg{border-left:0}
.trk .seg b{display:block;font-size:14px;font-weight:600}.trk .seg small{display:block;color:var(--fg-muted);font-size:11.5px;margin-top:2px}.trk .seg .s{font-size:12px;margin-top:5px;font-weight:500}
.trk .seg.done{background:var(--ok-bg);box-shadow:inset 0 3px 0 var(--ok-emph)}.trk .seg.done .s{color:var(--ok)}
.trk .seg.current{background:var(--run-bg);box-shadow:inset 0 3px 0 var(--run)}.trk .seg.current .s{color:var(--run)}
.trk .seg.next{background:var(--surface)}.trk .seg.next .s{color:var(--fg-muted)}.trk .seg .ar{position:absolute;right:-8px;top:50%;transform:translateY(-50%);z-index:2;color:var(--fg-subtle);font-size:12px}
.trk .grp{font-size:11px;color:var(--fg-muted);font-weight:500}
.inc{display:flex;gap:5px;flex-wrap:wrap;margin-top:6px}.inc span{font:600 11px var(--mono);padding:1px 7px;border-radius:999px;background:var(--surface-3);border:1px solid var(--border);color:var(--fg-muted)}
.inc span.done{background:var(--ok-bg);border-color:var(--ok-bd);color:var(--ok)}.inc span.active,.inc span.partial{background:var(--run-bg);border-color:var(--run-bd);color:var(--run)}.inc span.waiting{background:var(--warn-bg);border-color:var(--warn-bd);color:var(--warn)}.inc span.skipped{border-style:dashed;border-color:var(--warn-bd);color:var(--warn)}
.inc span.once{background:var(--surface-2);color:var(--fg-muted);font-family:var(--sans);font-weight:500}
.stc{display:grid;gap:12px;grid-template-columns:repeat(3,minmax(0,1fr))}
.sc{border:1px solid var(--border);border-radius:10px;padding:12px 14px;background:var(--surface);display:grid;gap:7px;align-content:start;position:relative}
.sc.done{border-color:var(--ok-bd)}.sc.current{border-color:var(--run);box-shadow:0 0 0 1px var(--run) inset}.sc.next{border-style:dashed}
.sc .hd{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.sc .cd{font:600 12px var(--mono);padding:1px 7px;border-radius:6px;background:var(--surface-3);color:var(--accent)}
.sc .nm{font-size:16px;font-weight:600}.sc .hd .pill{margin-left:auto}.sc .tt{font-size:12.5px;color:var(--fg-muted)}
.sc .rw{display:grid;grid-template-columns:84px 1fr;gap:6px;font-size:12.8px;color:var(--fg-muted)}.sc .rw b{color:var(--fg);font-weight:600}.sc .rw .rk{font-size:11.5px;font-weight:500;color:var(--fg-muted);padding-top:1px}
.sc .pb{height:6px;border-radius:3px;background:var(--surface-3);overflow:hidden}.sc .pb i{display:block;height:100%;background:var(--ok-emph)}.sc.current .pb i{background:var(--run)}
.sc .ft{font-size:12px;color:var(--fg-muted);margin:0}.sc.done .ok{color:var(--ok);font-size:12.5px}.sc.current .nw{color:var(--run);font-size:12.5px}
/* ── journey ── */
.jr{list-style:none;margin:0;padding:0;display:grid;gap:0}.jr li{display:grid;grid-template-columns:28px minmax(0,1fr);gap:12px;cursor:pointer;position:relative;padding-bottom:12px}
.jr li:not(:last-child)::before{content:"";position:absolute;left:13px;top:30px;bottom:2px;width:2px;background:var(--border)}.jr li.done:not(:last-child)::before{background:var(--ok-emph)}
.jr .num{width:28px;height:28px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-weight:600;font-size:12px;background:var(--surface);color:var(--fg-muted);border:2px solid var(--border);z-index:1;margin-top:6px}
.jr li.done .num{background:var(--ok-emph);color:#fff;border-color:var(--ok-emph)}.jr li.active .num{background:var(--run-bg);color:var(--run);border-color:var(--run);animation:pulse 1.6s infinite}
.jr li.waiting .num{background:var(--warn-bg);color:var(--warn);border-color:var(--warn)}.jr li.partial .num{background:var(--teal-bg);color:var(--teal);border-color:var(--teal)}.jr li.skipped .num{border-style:dashed;color:var(--warn);border-color:var(--warn-bd)}
.jr .bx{background:var(--surface);border:1px solid var(--border-muted);border-radius:8px;padding:10px 12px;min-width:0}.jr li:hover .bx{border-color:var(--border)}.jr li.sel .bx{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
.jr li.active .bx{border-color:var(--run-bd)}.jr li.waiting .bx{border-color:var(--warn-bd)}
.jr .t{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.jr .t b{font-size:14px;font-weight:600}.jr .t .w{margin-left:auto;font-size:12px;color:var(--fg-muted)}
.jr .pl{font-size:12.5px;color:var(--fg-muted);margin-top:3px}.jr .rs{font-size:13px;margin-top:5px;color:var(--fg)}.jr .rs.prev{color:var(--fg-muted);font-style:italic}
.who{display:flex;gap:5px;flex-wrap:wrap;margin-top:6px}.who span{font-size:11.5px;background:var(--surface-2);border:1px solid var(--border-muted);border-radius:999px;padding:0 8px;color:var(--fg-muted)}
.jr .xp{margin-top:10px;border-top:1px solid var(--border-muted);padding-top:10px}.jr .xp .files{margin:6px 0 10px}
.jr li.jg{display:block;cursor:default;list-style:none;font-size:12px;font-weight:600;color:var(--fg-muted);padding:4px 0 10px 40px}.jr li.jg::before{display:none}
/* deliveries, missing */
.dlv{border:1px solid var(--border);border-radius:8px;padding:10px 12px;margin-bottom:10px}.dlv.current{border-color:var(--run)}.dlv.done{border-color:var(--ok-bd)}
.dlv .h{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}.dlv .h b{font-size:14px}.dlv .h .c{font:11px var(--mono);color:var(--fg-muted)}.dlv .h .pill{margin-left:auto}
.dlv .wh{font-size:12.5px;color:var(--fg-muted);margin:2px 0 6px}.dlv table td{font-size:12.5px;padding:4px 6px}.dlv .s{white-space:nowrap}
.dlv .s.built{color:var(--ok)}.dlv .s.queued,.dlv .s.not{color:var(--fg-muted)}.dlv .s.act{color:var(--run)}
.mi{border:1px solid var(--border-muted);border-left:3px solid var(--border);background:var(--surface-2);border-radius:6px;padding:9px 12px;margin-bottom:8px}.mi b{display:block;font-size:13.5px;font-weight:600}.mi div{font-size:12.5px;color:var(--fg-muted);margin-top:2px}
.mi.ok{border-left-color:var(--ok-emph)}.mi.warn,.mi.you{border-left-color:var(--warn)}.mi.progress{border-left-color:var(--run)}.mi.scope{border-left-color:var(--purple)}.mi.test{border-left-color:var(--orange)}.mi.trace{border-left-color:var(--fg-subtle)}
.mi code{background:var(--code-bg);padding:1px 5px;border-radius:4px}.ft{font-size:12.5px;margin:0 0 8px}.ft b{color:var(--fg);font-weight:600}.ft span{color:var(--fg-muted)}
.gl{margin:0;display:grid;grid-template-columns:minmax(120px,max-content) 1fr;gap:8px 16px;font-size:13px}.gl dt{font-weight:600;color:var(--accent);font-family:var(--mono);font-size:12.5px}.gl dd{margin:0;color:var(--fg-muted)}
/* ── team questions (v0.23.14) ── */
.tqp{border-color:var(--warn-bd)}.tq{border:1px solid var(--border);border-radius:10px;padding:10px 14px;margin:8px 0;background:var(--surface)}
.tq.open{border-color:var(--warn);background:var(--warn-bg)}.tq h3{margin:0 0 4px;font-size:14px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.tq h3 .tg{font:600 11px var(--sans);padding:1px 8px;border-radius:999px;background:var(--surface-3);color:var(--fg-muted)}.tq.open h3 .tg{background:var(--warn);color:#fff}
.tq .qx{font-size:13px;white-space:pre-wrap;word-break:break-word}.tq .ctx{font-size:12px;color:var(--fg-muted);white-space:pre-wrap;margin-top:6px;max-height:160px;overflow:auto}
.tq .ob{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}.tq .ob button{font:inherit;font-size:13px;padding:6px 12px;border-radius:8px;border:1px solid var(--border);background:var(--surface);color:var(--fg);cursor:pointer}
.tq .ob button:hover{border-color:var(--accent)}.tq .ob button.rec{border-color:var(--accent);font-weight:600}.tq .ob button:disabled{opacity:.5;cursor:default}
.tq .dn{font-size:12.5px;color:var(--fg-muted);margin-top:6px}
.tq .adv{margin-top:10px;padding:8px 12px;border-radius:8px;background:var(--surface);border:1px solid var(--border-muted);font-size:13px}
.tq .adv .dg{white-space:pre-wrap}.tq .adv .cf{margin-top:6px;color:var(--warn);font-size:12.5px;white-space:pre-wrap}
.tq .sg{display:grid;gap:6px;margin-top:8px}.tq .sg button{text-align:left;font:inherit;font-size:13px;padding:7px 10px;border-radius:8px;border:1px solid var(--border);background:var(--surface);color:var(--fg);cursor:pointer}
.tq .sg button:hover{border-color:var(--accent)}.tq .sg button.rec{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}.tq .sg button small{display:block;color:var(--fg-muted);font-size:12px;margin-top:2px}
.tq .sg button:disabled{opacity:.5;cursor:default}.tq .own{margin-top:10px;font-size:12.5px}.tq .own textarea{width:100%;box-sizing:border-box;min-height:70px;font:inherit;font-size:13px;padding:6px 8px;border-radius:8px;border:1px solid var(--border);background:var(--surface);color:var(--fg)}
.tq .own .row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px}.tq .own select{font:inherit;font-size:12.5px;padding:4px 6px;border-radius:6px;border:1px solid var(--border);background:var(--surface);color:var(--fg)}
.tq .own button{font:inherit;font-size:13px;padding:5px 12px;border-radius:8px;border:1px solid var(--accent);background:var(--surface);color:var(--fg);cursor:pointer}
/* ── factory map ── */
.fxban{display:flex;gap:6px 20px;flex-wrap:wrap;font-size:12.5px;color:var(--fg-muted);margin:2px 0 12px}.fxban b{color:var(--fg);font-weight:600;font-variant-numeric:tabular-nums}
.fxban .k{display:contents}
.fxwrap{overflow:auto;padding:2px}.fx{position:relative}.fx svg{position:absolute;left:0;top:0;pointer-events:none}.fx svg text{font:600 11px var(--sans);fill:var(--warn)}
.fn{position:absolute;border:1px solid var(--border);background:var(--surface);border-radius:10px;padding:7px 12px;cursor:pointer;overflow:hidden;box-shadow:var(--shadow-sm)}.fn:hover{border-color:var(--accent)}
.fn b{font-size:13.5px;font-weight:600;display:flex;align-items:center;gap:7px}.fn b::before{content:"";width:8px;height:8px;border-radius:50%;flex:none;border:1.5px solid var(--todo-emph)}
.fn small{color:var(--fg-muted);font-size:11.5px;display:block;line-height:1.3;padding-left:15px}
.fn.done{border-color:var(--ok-bd)}.fn.done b::before{background:var(--ok-emph);border-color:var(--ok-emph)}
.fn.active{border-color:var(--run);animation:apulse 2s infinite}.fn.active b::before{background:var(--run);border-color:var(--run)}
.fn.waiting{border-color:var(--warn);background:var(--warn-bg)}.fn.waiting b::before{background:var(--warn);border-color:var(--warn)}
.fn.redo{border-style:dashed;border-color:var(--teal)}.fn.redo b::before{border-color:var(--teal);border-style:dashed}.fn.todo{opacity:.75}
.fn.gate{border-radius:24px}
.fcol{position:absolute;font:600 11.5px var(--sans);color:var(--fg-muted)}
.fe{display:flex;align-items:center;gap:4px;padding:3px 7px;border-radius:6px;margin-top:3px;background:var(--surface-2);border:1px solid var(--border-muted);cursor:pointer;flex-wrap:wrap}.fe:hover{border-color:var(--accent)}
.fe .en{font:600 12px var(--mono);flex:1 0 100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.fe .en i{font-style:normal;color:var(--fg-muted);font-weight:400;margin-left:6px;font-family:var(--sans)}
.tc{font-size:10.5px;font-style:normal;padding:0 6px;border-radius:999px;white-space:nowrap;background:var(--surface-3);color:var(--fg-muted);border:1px solid var(--border-muted)}
.tc.tests,.tc.red{background:var(--warn-bg);color:var(--warn);border-color:var(--warn-bd)}.tc.build{background:var(--orange-bg);color:var(--orange);border-color:transparent}.tc.review{background:var(--purple-bg);color:var(--purple);border-color:transparent}.tc.done{background:var(--ok-bg);color:var(--ok);border-color:var(--ok-bd)}
.tc.live{box-shadow:0 0 0 2px var(--run)}
.fxleg{display:flex;gap:10px 16px;flex-wrap:wrap;font-size:12px;color:var(--fg-muted);margin-top:10px;align-items:center}.fxleg span{display:inline-flex;gap:5px;align-items:center}
.lgd{width:8px;height:8px;border-radius:50%;display:inline-block}
.fxr{display:grid;grid-template-columns:minmax(160px,max-content) 1fr minmax(120px,max-content);gap:12px;align-items:center;padding:8px 10px;border-bottom:1px solid var(--border-muted);cursor:pointer;font-size:13px;border-radius:6px}.fxr:last-child{border-bottom:0}.fxr:hover{background:var(--hover)}.fxr.sel{background:var(--accent-bg)}
.fxr .mb{display:flex;gap:2px}.fxr .mb i{flex:1;height:8px;border-radius:2px;background:var(--surface-3)}.fxr .mb i.done{background:var(--ok-emph)}.fxr .mb i.active{background:var(--run)}.fxr .mb i.waiting{background:var(--warn)}.fxr .mb i.redo{background:var(--teal)}
/* ── team flows ── */
.tf{margin:4px 0 20px}.tf .th{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;margin-bottom:6px}.tf .th b{font:600 13.5px var(--mono)}.tf .th .m{font-size:12px}.tf .th .lv{font-size:12px;color:var(--run);font-weight:500}
.tfw{overflow:auto}.tfs{position:relative}.tfs svg{position:absolute;left:0;top:0;pointer-events:none}.tfs svg text{font:600 10.5px var(--sans)}
.tn{position:absolute;border:1px solid var(--border);background:var(--surface);border-radius:8px;padding:6px 8px;font-size:12px;line-height:1.25}.tn b{display:flex;gap:6px;align-items:center;font-size:12.5px;font-weight:600}.tn small{color:var(--fg-muted);font-size:10.5px}
.tn b::before{content:"";width:7px;height:7px;border-radius:50%;flex:none;border:1.5px solid var(--todo-emph)}
.tn.done{border-color:var(--ok-bd)}.tn.done b::before{background:var(--ok-emph);border-color:var(--ok-emph)}.tn.active{border-color:var(--run);animation:apulse 2s infinite}.tn.active b::before{background:var(--run);border-color:var(--run)}
.tn.next{border-color:var(--run-bd)}.tn.next b::before{border-color:var(--run)}
.tn.redo{border-style:dashed;border-color:var(--teal)}.tn.redo b::before{border-color:var(--teal);border-style:dashed}.tn.todo{opacity:.7}
.tfr{margin:6px 0 4px;font-size:12px}.tfr summary{cursor:pointer;color:var(--warn);font-weight:600}.tfr table{margin-top:6px}.tfr td,.tfr th{padding:4px 8px}.tfr td:nth-child(4){max-width:760px;word-break:break-word}.tfr tr.note td{color:var(--fg-muted)}
/* ── activity / files / costs ── */
.ev{font:12px/1.6 var(--mono);max-height:620px;overflow:auto;white-space:pre-wrap;word-break:break-word;border:1px solid var(--border-muted);border-radius:8px;background:var(--surface-2)}
.ev>div{padding:2px 12px;border-bottom:1px solid var(--border-muted)}.ev>div:last-child{border-bottom:0}.ev>div:hover{background:var(--hover)}.ev .ts{color:var(--fg-subtle);margin-right:10px}
.ev .g{color:var(--ok)}.ev .r{color:var(--bad)}.ev .y{color:var(--warn)}.ev .b{color:var(--run)}.ev .m{color:var(--fg-muted)}
.flt{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:12px}.flt .chips{margin:0}
.ftab td{vertical-align:middle}.ftab .grp td{background:var(--surface-2);font-weight:600;font-size:12.5px;color:var(--fg)}.ftab .grp td span{font-weight:400;color:var(--fg-muted)}
.tmk{display:flex;gap:8px 24px;flex-wrap:wrap;font-size:13px;color:var(--fg-muted)}.tmk b{color:var(--fg);font-weight:600;font-variant-numeric:tabular-nums}
.foot{font-size:12px;color:var(--fg-muted);text-align:center;padding:8px 0 0}
/* ── responsive ── */
@media (max-width:1100px){.kpis{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media (max-width:1200px){.stc{grid-template-columns:1fr 1fr}.cols{grid-template-columns:1fr}}
@media (max-width:1024px){.rh{grid-template-columns:1fr}.cols2{grid-template-columns:1fr}}
.kpis.k4{grid-template-columns:repeat(4,minmax(0,1fr))}
@media (max-width:860px){.kpis,.kpis.k4{grid-template-columns:repeat(2,minmax(0,1fr))}.topi{padding:10px 16px}.wrap{padding:16px 16px 40px;gap:16px}.stc{grid-template-columns:1fr}#sel{min-width:0;flex:1 1 100%;order:5}.tabs{top:0;position:relative}.rtitle{font-size:19px}.lupd{display:none}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style></head><body>
<header class="top"><div class="topi">
 <div class="brand"><svg viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="6" fill="var(--accent)"/><path d="M7.5 17V7l9 10V7" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>NIVI Factory</div>
 <span class="slash" aria-hidden="true">/</span>
 <label class="sr" for="sel">Request</label><select id="sel"></select>
 <span class="sp"></span>
 <span class="live" id="live" role="status" aria-live="polite"><span class="ldot"></span><b id="livet">Connecting…</b><span class="lupd" id="lupd"></span></span>
 <button class="btn icon" id="theme" type="button" aria-label="Toggle colour theme" title="Toggle light / dark"></button>
</div></header>
<div class="wrap">
 <section class="rh" aria-label="Request">
  <div><div class="crumb" id="crumb"></div><h1 class="rtitle" id="rtitle">Loading…</h1><div class="meta" id="meta"><span id="metai" style="display:contents"></span><span id="stagebadge" class="pill"></span></div></div>
  <div class="callout" id="callout" aria-live="polite"></div>
 </section>
 <nav class="stepw" aria-label="Macro stages"><div class="sgrp"><span>System side · once for the feature (SYS.1–SYS.3, H1)</span><span>Software and verification side (SWE.1–SWE.6, SYS.4, SYS.5, H2)</span></div><ol class="stepper" id="stepper"></ol></nav>
 <section class="kpis" id="kpi" aria-label="Key figures"></section>
 <nav class="tabs" id="tabs" role="tablist" aria-label="Views"></nav>
 <div class="tab" data-tab="ov" role="tabpanel" id="p-ov" aria-labelledby="t-ov">
  <section class="panel tqp" id="tqp" hidden><div class="ph"><h2>Questions from the teams</h2><span class="m" style="font-size:12.5px">a team waits for your answer; the other teams keep working</span></div><div id="tq"></div></section>
  <section class="panel"><div class="ph"><h2>Factory map</h2><span class="m" style="font-size:12.5px">where this request is in the factory</span></div>
   <div class="fxban" id="fxban"></div>
   <details class="about"><summary>How to read the map</summary><p>Left: the spec (the OEM's part, frozen at H1). Middle: the suppliers, one crew per team of every ECU, in parallel. Right: verification up to the live X-Verse, your acceptance and the deploy. Dashed arrows are the loops back. Click a box to open its view; click an ECU to see its teams' flows.</p></details>
   <div class="fxwrap"><div id="fx" class="fx"><span class="empty">The factory map appears once the request is loaded.</span></div></div><div class="fxleg" id="fxleg"></div></section>
  <div class="cols">
   <section class="panel"><div class="ph"><h2>The journey</h2><span class="m" style="font-size:12.5px">from your words to a tested feature</span></div><p class="hint">Click a step to see what it produced and to watch its agents. Steps with a person icon are where you decide.</p><ol class="jr" id="jr"></ol></section>
   <div class="stack">
    <section class="panel"><h2>Still missing for this feature</h2><div id="ms"></div></section>
    <section class="panel"><h2>Delivery to X-Verse</h2><div id="odl"></div></section>
    <section class="panel"><h2>All requests in the factory</h2><div id="fxall"><span class="empty">Loading the request list…</span></div></section>
    <section class="panel"><h2>Not built in the factory yet</h2><div id="ft"></div></section>
   </div>
  </div>
 </div>
 <div class="tab" data-tab="pipe" role="tabpanel" id="p-pipe" aria-labelledby="t-pipe">
  <section class="panel"><h2 id="stgh">Development stage · one V-model, built in increments</h2><details class="about"><summary>About the development stage</summary><p id="stghint"><b>There is one ASPICE V-model per feature.</b> Its system side (SYS.1–SYS.3: needs, system requirements, architecture) is done <b>once</b> and approved by you at H1. Its software and verification side (SWE.1–SWE.6, SYS.4, SYS.5) is filled in <b>three increments</b> of the same documents, the same trace and the same baseline: <b>S0 App</b> → <b>S1 ECU</b> → <b>S2 Full simulation</b>. Each increment only <i>adds</i> teams and ECUs; nothing restarts. S2 is the release.</p></details>
   <div class="trk" id="trk"></div><div class="stc" id="stc"></div></section>
  <section class="panel"><h2>V-model</h2><p class="hint">Where the request is, in ASPICE terms. Left: what is specified, top-down; right: how each level is verified, bottom-up. SYS.1–SYS.3 are done once; the other levels show one chip per increment. Click a level for its files.</p>
   <div class="vtitle"><span>Specification</span><span></span><span>Verification</span></div>
   <div class="vm" id="vm"></div><div id="lvd"></div></section>
  <div class="cols2">
   <section class="panel"><h2>Build pipeline · Phase B steps</h2><p class="hint">The scripted Phase B run (phaseb.py). It starts after H1.</p><div class="pipe" id="pipe"></div><div id="now"></div><div id="wait"></div><div id="err"></div></section>
   <section class="panel"><h2>Integration and system test runs</h2><div id="runs" class="runs"><span class="empty">No test run yet. Integration (step 7) and system runs (step 8) appear here with PASS / FAIL.</span></div></section>
  </div>
 </div>
 <div class="tab" data-tab="teams" role="tabpanel" id="p-teams" aria-labelledby="t-teams">
  <section class="panel"><div class="ph"><h2>Requirements board</h2><span class="m" style="font-size:12.5px">every requirement, per team, per increment</span></div>
   <details class="about"><summary>How to read the board</summary><p>One lane per ECU × team, one card per software requirement (SWR; the system requirements stand in while a team has none yet). A team's crew moves its requirements together: tests first → coding → code review → done. The badges show system-level evidence for the parent SYS (bench PASS / FAIL, or still needs CARLA). Each card also shows its own unit / integration test result (✓ pass, ✗ fail, ◐ some tests not run, ○ not run; * = the test file ran as one whole target). Hover a card for its tests; click it to open the team's requirements.</p></details>
   <div class="kbar"><div class="chips" id="kinc"></div><label class="sr" for="kteam">Team</label><select id="kteam"></select><label class="sr" for="kq">Search requirements</label><input id="kq" type="search" placeholder="Search ID or title"></div>
   <div class="ksum" id="ksum"></div><div class="kwrap"><div class="kb" id="kb"><span class="empty" style="grid-column:1/-1;margin:12px">Loading the board…</span></div></div></section>
  <div class="cols2">
   <section class="panel"><h2>Increment plan</h2><p class="hint">Which team packages each increment adds.</p><div id="dl"><span class="empty">No team packages yet. They are planned in step 5 (Design the software).</span></div></section>
   <section class="panel"><h2>Team crews</h2><p class="hint">Each package's crew: branch → tests → red → build → review → done.</p><div id="pkgs"><span class="empty">No package yet. Crews start in step 6, after the software design.</span></div></section>
  </div>
 </div>
 <div class="tab" data-tab="arch" role="tabpanel" id="p-arch" aria-labelledby="t-arch">
  <section class="panel"><div class="ph"><h2>Block architecture</h2><span class="m" style="font-size:12.5px">where the factory is working now</span></div>
   <details class="about"><summary>How to read the architecture</summary><p>One block per ECU, one box per team inside it, coloured by its Kanban column (grey to do · yellow tests first · orange coding · purple code review · green done · dashed deferred). A <b>pulsing blue</b> box is where an agent works right now. The gateway (X-COM) sits at the bottom: every message goes through it, so every ECU sits on top of it. Each wire is the set of contract signals on one hop, coloured by the ECU on top: <b>arrow down</b> = the ECU sends to the gateway, <b>arrow up</b> = it receives from it; the tag gives the signal IDs. Hover a wire for the signal names, or hover an ECU to show only its wires; they animate while integration and system tests run. The strip on top is the Phase B step the factory is in.</p></details>
   <div id="apipe" class="apipe"></div><div id="anow"></div><div class="awrap"><div id="arch" class="arch"><span class="empty">Loading the architecture…</span></div></div>
   <details class="oth" id="aoth"></details></section>
  <section class="panel" id="aflowp"><h2 id="aflowh">Team flows</h2><details class="about"><summary>How to read a team flow</summary><p>One row per team of the ECU: plan → tests → tests fail first → code → static analysis → code review → ECU integration → ECU tests on the live X-Verse → done. Arcs below a row are the loops back, with how often each one happened. Green done · blue now · dashed teal = ran before and runs again after a reopen · grey not yet.</p></details><div id="aflow"><span class="empty">Click an ECU block above to see the flow of each of its teams.</span></div></section>
 </div>
 <div class="tab" data-tab="agents" role="tabpanel" id="p-agents" aria-labelledby="t-agents">
  <section class="panel"><div class="ph"><h2>Agent sessions</h2><span class="m" style="font-size:12.5px">what each AI worker is doing</span></div><p class="hint">Each card is one agent session with one role and a fresh memory. Blue = running now. Click a card to open its shell: ▸ commands it runs, grey their output, white what it says.</p><div class="chips" id="chips"></div><div id="agidle"></div><div class="shells" id="shells"></div><div id="more"></div></section>
 </div>
 <div class="tab" data-tab="files" role="tabpanel" id="p-files" aria-labelledby="t-files">
  <section class="panel"><div class="ph"><h2>Work products</h2><span class="m" style="font-size:12.5px">every file the factory wrote for this request, by V-model level</span></div>
   <div class="flt"><label class="sr" for="fq">Filter files</label><input id="fq" type="search" placeholder="Filter by path"><span class="m" id="fcount" style="font-size:12.5px"></span></div>
   <div id="files"></div></section>
 </div>
 <div class="tab" data-tab="activity" role="tabpanel" id="p-activity" aria-labelledby="t-activity">
  <section class="panel"><div class="ph"><h2>Events</h2><span class="m" style="font-size:12.5px">the last 60 lines of the Phase B events log, newest at the bottom</span></div>
   <div class="flt"><div class="chips" id="evf"></div><label class="sr" for="evq">Search events</label><input id="evq" type="search" placeholder="Search events"></div>
   <div id="ev" class="ev"></div></section>
 </div>
 <div class="tab" data-tab="costs" role="tabpanel" id="p-costs" aria-labelledby="t-costs">
  <section class="panel"><h2>Token meter</h2><p class="hint">Context = new + cached (prompt-cache reads, cheaper). Phase A counts from the request's creation; Phase B from phaseb.py's agent sessions. Rates from the transcripts' timestamps.</p><div id="tmeter"><span class="empty">No token data yet.</span></div></section>
  <div class="cols">
   <section class="panel"><h2>Cost and value per step · Phase B</h2><p class="hint">Tokens, USD and time each step spent, and what it found (FAIL / RETURN / REJECT, routed back) or passed. Wall time excludes waits at human nodes.</p><div id="scost"></div></section>
   <section class="panel"><h2>Tokens per role · Phase B</h2><div id="tok"></div></section>
  </div>
 </div>
 <div class="tab" data-tab="settings" role="tabpanel" id="p-settings" aria-labelledby="t-settings">
  <section class="panel"><h2>Modes · how the factory works for this request</h2>
   <div class="mbar"><label>Apply to <select id="mscope" aria-label="Scope"></select></label><button class="btn pri" id="msave" type="button">Save</button><span id="mmsg" class="m"></span></div>
   <h3 class="mh">1 · Delivery flow: how the software side of the one V-model is cut</h3>
   <div class="mg">
    <label class="mc" data-k="flow" data-v="company"><input type="radio" name="flow" value="company"><b>Company <span class="pill done">recommended · fewest tokens</span></b>
     <p>Works like an OEM with its suppliers. The spec and the <b>interface contract</b> are frozen at H1 (the OEM's part). Then <b>every impacted ECU's teams build in parallel</b> against that contract (the suppliers). Each ECU signs off automatically when its integrated image is green. Then <b>one</b> system integration on the isolated bench, CARLA, and <b>one</b> H2.</p>
     <ul><li>Architecture, integration, system tests and H2 run <b>once</b>.</li><li>First end-to-end feedback comes late; the ECU benches catch most problems earlier.</li><li>Best for: features on stacks the factory already knows.</li></ul></label>
    <label class="mc" data-k="flow" data-v="increments"><input type="radio" name="flow" value="increments"><b>Increments S0 → S1 → S2 <span class="pill waiting">uses more tokens</span></b>
     <p><b>S0 App</b> (the logic alone) → <b>S1 ECU</b> (the app inside its ECU) → <b>S2 Full simulation</b> (every ECU in X-Verse with CARLA). Same V-model, three passes of its software side.</p>
     <ul><li><b>Token note:</b> every increment re-runs architecture review, integration, system tests and H2: about <b>3–5 M tokens per increment</b> on AEB-sized features.</li><li>Gives working end-to-end feedback earlier, and a pilot slice on a new stack.</li><li>Kept for when more tokens are available, or for a stack the factory has never built.</li></ul></label>
   </div>
   <h3 class="mh">2 · Autonomy: who answers the factory's questions</h3>
   <div class="mg">
    <label class="mc" data-k="autonomy" data-v="human"><input type="radio" name="autonomy" value="human"><b>Human in the loop <span class="pill done">default</span></b>
     <p>The factory stops at every decision (interview, H1, review escalations, failing tests, CARLA run, H2) and asks you. You answer with <code>/nivi resume REQ-nnn</code>.</p></label>
    <label class="mc" data-k="autonomy" data-v="autonomous"><input type="radio" name="autonomy" value="autonomous"><b>Fully autonomous</b>
     <p>The agents and a scripted policy take the PO decisions, logged below:</p>
     <ul><li><b>Spec side:</b> the conductor answers the interview from the knowledge base and records each answer as an assumption; it approves H1 only when both independent reviews say GO and every scripted check passes.</li>
     <li><b>Build side:</b> one extra round per stuck step (more test-writer rounds, more builder attempts, one more fix loop); never accepts unreviewed code; skips CARLA runs.</li>
     <li><b>H2</b> only on a fully green release candidate (integration and system tests green, no failing test).</li>
     <li><b>Always asks you:</b> usage limit and token budget (your quota), merge conflicts, environment faults, anything that would touch the deployed X-Verse.</li></ul></label>
   </div>
   <h3 class="mh">ECUs of this request (asked in interview round 1)</h3><div id="mecus" class="empty">not asked yet</div>
   <h3 class="mh">Automatic decisions taken for this request</h3><div id="mauto" class="empty">none</div>
  </section>
 </div>
 <div class="tab" data-tab="help" role="tabpanel" id="p-help" aria-labelledby="t-help">
  <div class="cols2">
   <section class="panel"><h2>How to read this board</h2><div class="md" style="padding:0">
    <p><b>Overview</b> answers what is happening now: the factory map, the 10-step journey, what is still missing and the delivery.</p>
    <p><b>Pipeline</b> shows the development stage, the V-model in ASPICE terms (SYS.1–SYS.5, SWE.1–SWE.6), the Phase B steps and the test runs.</p>
    <p><b>Teams</b> is the requirements board (Kanban), the increment plan and the team crews. <b>Architecture</b> shows the ECUs, their teams, the signal wires and each team's flow.</p>
    <p><b>Agents</b> shows every AI worker live, like a terminal per agent. <b>Files</b> lists every work product; <b>Activity</b> is the event log; <b>Costs</b> has the token meter, cost per step and tokens per role. <b>Settings</b> holds the Modes.</p>
    <h3>Status colours</h3><p><span class="pill done">done</span> <span class="pill active">in progress</span> <span class="pill waiting">waiting for you</span> <span class="pill partial">partly done</span> <span class="pill skipped">skipped</span> <span class="pill error">error</span> <span class="pill todo">to do</span></p>
    <h3>Commands (in Claude)</h3>
    <table><tr><td><code>/nivi "what you want"</code></td><td>start a new feature, a change, or report a problem</td></tr>
    <tr><td><code>/nivi status</code></td><td>where every request is</td></tr><tr><td><code>/nivi resume REQ-001</code></td><td>continue, or answer a question the factory asked</td></tr>
    <tr><td><code>/nivi approve REQ-001</code></td><td>the H1 or H2 decision</td></tr></table>
    <h3>Keyboard</h3><p>← / → move between tabs, Home / End jump to the first / last tab, Esc closes the file viewer.</p>
    <p class="m">The factory never touches the deployed X-Verse: all work happens in <code>~/xverse-tryout/&lt;feature&gt;</code> and nothing is pushed.</p></div></section>
   <section class="panel"><h2>Glossary</h2><dl class="gl" id="gl"></dl></section>
  </div>
 </div>
 <div class="foot">NIVI Factory live board · read-only view of the factory state · refreshes every 2.5 s</div>
</div>
<div class="ov" id="ov" role="dialog" aria-modal="true" aria-labelledby="ovt"><div class="bx"><div class="tt"><span id="ovt"></span><span class="seg2"><button id="ovm" type="button">Preview</button><button id="ovr" type="button">Raw</button></span><button class="btn g" id="ovc" type="button" style="margin:0">Close</button></div><pre id="ovp"></pre><div class="md" id="ovh" hidden></div></div></div>
<script>const $=id=>document.getElementById(id);let cur='';try{cur=localStorage.getItem('nivi-run')||''}catch(_){};let D=null,selLv=null,filt='all',showAll=false;
const open_=new Set(),cache={},stick={};let tab='ov',selSt=null,roleF=null,roleL='';
/* icons: inline SVG, 16 px grid */
const SG=d=>`<g fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">${d}</g>`;
const IC={check:'<path d="M13.78 4.22a.75.75 0 0 1 0 1.06l-7.25 7.25a.75.75 0 0 1-1.06 0L2.22 9.28a.75.75 0 1 1 1.06-1.06L6 10.94l6.72-6.72a.75.75 0 0 1 1.06 0Z"/>',
 dot:'<circle cx="8" cy="8" r="4"/>',ring:SG('<circle cx="8" cy="8" r="5.25"/>'),half:SG('<circle cx="8" cy="8" r="5.25"/>')+'<path d="M8 2.75a5.25 5.25 0 0 1 0 10.5Z"/>',
 dash:SG('<path d="M4 8h8"/>'),x:SG('<path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/>'),
 person:'<path d="M8 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm-5 6.25C3 11.4 5.24 9.75 8 9.75s5 1.65 5 4.5a.75.75 0 0 1-.75.75h-8.5A.75.75 0 0 1 3 14.25Z"/>',
 alert:SG('<path d="M8 1.75 14.5 13.5h-13Z"/><path d="M8 6.25v3.25"/>')+'<circle cx="8" cy="11.6" r=".8"/>',
 info:SG('<circle cx="8" cy="8" r="6.25"/><path d="M8 7.25v4"/>')+'<circle cx="8" cy="4.9" r=".85"/>',
 home:SG('<path d="M2.5 7.25 8 2.75l5.5 4.5v6a.75.75 0 0 1-.75.75H9.75V10.5h-3.5V14H3.25a.75.75 0 0 1-.75-.75Z"/>'),
 pipe:SG('<rect x="1.75" y="2.75" width="4.5" height="3.5" rx="1"/><rect x="9.75" y="9.75" width="4.5" height="3.5" rx="1"/><path d="M6.25 4.5H8a1 1 0 0 1 1 1v5a1 1 0 0 0 1 1"/>'),
 people:SG('<circle cx="6" cy="5.5" r="2.25"/><path d="M1.75 13.5c0-2.3 1.9-3.75 4.25-3.75s4.25 1.45 4.25 3.75"/><circle cx="11.5" cy="5.25" r="1.75"/><path d="M11.25 9.25c1.9 0 3 1.3 3 3.25"/>'),
 blocks:SG('<rect x="1.75" y="1.75" width="5" height="5" rx="1"/><rect x="9.25" y="1.75" width="5" height="5" rx="1"/><rect x="1.75" y="9.25" width="12.5" height="5" rx="1"/>'),
 term:SG('<rect x="1.75" y="2.75" width="12.5" height="10.5" rx="1.5"/><path d="m4.75 6.25 2 1.75-2 1.75M8.5 10.25h2.75"/>'),
 file:SG('<path d="M4 1.75h5l3 3v9.5H4Z"/><path d="M9 1.75v3h3"/>'),
 pulse:SG('<path d="M1.5 8.5h3l1.5-4.5 3 8 1.5-3.5h4"/>'),
 coin:SG('<path d="M2 13.75h12M4 11V8.5M7 11V4.75M10 11V7.25M13 11V3"/>'),
 gear:SG('<path d="M2 4.5h7.5M12.5 4.5H14M2 11.5h2.5M7.5 11.5H14"/><circle cx="11" cy="4.5" r="1.5"/><circle cx="6" cy="11.5" r="1.5"/>'),
 help:SG('<circle cx="8" cy="8" r="6.25"/><path d="M6.25 6.25a1.75 1.75 0 1 1 2.5 1.6c-.5.25-.75.6-.75 1.15v.4"/>')+'<circle cx="8" cy="11.5" r=".85"/>',
 copy:SG('<rect x="5.25" y="5.25" width="9" height="9" rx="1.5"/><path d="M10.75 5.25v-2.5a1 1 0 0 0-1-1h-7a1 1 0 0 0-1 1v7a1 1 0 0 0 1 1h2.5"/>'),
 sun:SG('<circle cx="8" cy="8" r="3"/><path d="M8 1v1.5M8 13.5V15M1 8h1.5M13.5 8H15M3.05 3.05l1.06 1.06M11.89 11.89l1.06 1.06M3.05 12.95l1.06-1.06M11.89 4.11l1.06-1.06"/>'),
 moon:SG('<path d="M13.5 9.75A5.75 5.75 0 0 1 6.25 2.5a5.75 5.75 0 1 0 7.25 7.25Z"/>'),
 clock:SG('<circle cx="8" cy="8" r="6.25"/><path d="M8 4.75V8l2.25 1.5"/>'),
 branch:SG('<circle cx="4.5" cy="3.5" r="1.5"/><circle cx="4.5" cy="12.5" r="1.5"/><circle cx="11.5" cy="5" r="1.5"/><path d="M4.5 5v6M11.5 6.5c0 2.5-3 2.5-6.25 4.75"/>'),
 cpu:SG('<rect x="3.75" y="3.75" width="8.5" height="8.5" rx="1"/><path d="M6.5 1.5v2.25M9.5 1.5v2.25M6.5 12.25v2.25M9.5 12.25v2.25M1.5 6.5h2.25M1.5 9.5h2.25M12.25 6.5h2.25M12.25 9.5h2.25"/>')};
const ic=(n,cls)=>`<svg class="ic${cls?' '+cls:''}" viewBox="0 0 16 16" aria-hidden="true">${IC[n]||''}</svg>`;
const SI={done:'check',ok:'check',active:'dot',current:'dot',running:'dot',waiting:'person',you:'person',partial:'half',skipped:'dash',error:'x',todo:'ring',next:'ring',idle:'ring'};
const sic=s=>ic(SI[s]||'ring');
/* tabs: role=tablist, arrow keys; old ids (hash / localStorage) still work */
const TABS=[['ov','Overview','home'],['pipe','Pipeline','pipe'],['teams','Teams','people'],['arch','Architecture','blocks'],['agents','Agents','term'],['files','Files','file'],['activity','Activity','pulse'],['costs','Costs','coin'],['settings','Settings','gear'],['help','Help','help']];
const TALIAS={fx:'ov',ar:'arch',kb:'teams',vm:'pipe',ag:'agents',tech:'activity',modes:'settings'};
$('tabs').innerHTML=TABS.map(([k,l,i],n)=>(k==='settings'?'<span class="tsep"></span>':'')+`<button role="tab" type="button" id="t-${k}" data-t="${k}" aria-controls="p-${k}" aria-selected="false" tabindex="-1">${ic(i)}<span>${l}</span><span class="cnt" id="c-${k}" hidden></span></button>`).join('');
try{tab=(location.hash||'').slice(1)||localStorage.getItem('nivi-tab3')||localStorage.getItem('nivi-tab2')||'ov'}catch(_){}
function setTab(t,focus){t=TALIAS[t]||t;if(!TABS.some(x=>x[0]===t))t='ov';tab=t;if(t==='settings'&&typeof mload==='function')mload();if(t==='teams'&&typeof kload==='function')kload();if(t==='arch'&&typeof aload==='function')aload();if(t==='ov'&&typeof fxload==='function')fxload();try{localStorage.setItem('nivi-tab3',t);history.replaceState(null,'','#'+t)}catch(_){};
 document.querySelectorAll('#tabs [role=tab]').forEach(b=>{const on=b.dataset.t===t;b.setAttribute('aria-selected',on);b.tabIndex=on?0:-1;if(on&&focus)b.focus()});document.querySelectorAll('.tab').forEach(x=>x.classList.toggle('on',x.dataset.tab===t));if(typeof render==='function'&&D)render()}
document.querySelectorAll('#tabs [role=tab]').forEach(b=>{b.onclick=()=>setTab(b.dataset.t);b.onkeydown=e=>{const L=TABS.map(x=>x[0]),i=L.indexOf(b.dataset.t);let j=null;if(e.key==='ArrowRight')j=(i+1)%L.length;else if(e.key==='ArrowLeft')j=(i-1+L.length)%L.length;else if(e.key==='Home')j=0;else if(e.key==='End')j=L.length-1;if(j!==null){e.preventDefault();setTab(L[j],true)}}});
/* theme: system by default, manual toggle persisted */
const isDark=()=>{const t=document.documentElement.dataset.theme;return t?t==='dark':matchMedia('(prefers-color-scheme: dark)').matches};
function themeBtn(){$('theme').innerHTML=ic(isDark()?'sun':'moon');$('theme').title=isDark()?'Switch to light theme':'Switch to dark theme'}
$('theme').onclick=()=>{const t=isDark()?'light':'dark';document.documentElement.dataset.theme=t;try{localStorage.setItem('nivi-theme',t)}catch(_){};themeBtn();if(A)adraw();if(FX)fxdraw()};
try{matchMedia('(prefers-color-scheme: dark)').addEventListener('change',themeBtn)}catch(_){};themeBtn();
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const ST={todo:'to do',active:'in progress',done:'done',waiting:'waiting for you',partial:'partly done',skipped:'skipped'};
async function list(){const r=await (await fetch('api/runs')).json();RUNS=r;const s=$('sel');const pb=r.filter(x=>x.phaseb);
 if(!cur||!r.find(x=>x.id===cur))cur=(pb[pb.length-1]||r[r.length-1]||{}).id||'';
 const hm=new Set(r.map(x=>x.home)).size>1;s.innerHTML=r.map(x=>`<option value="${esc(x.id)}" ${x.id===cur?'selected':''}>${esc(hm?x.id:x.req)} · ${esc(x.feature)} — ${esc(x.state)} / ${esc(x.step)}</option>`).join('')||'<option value="">no request yet</option>';}
$('sel').onchange=e=>{cur=e.target.value;K=null;kInc=null;MS=null;aSel=null;A=null;TF=null;FX=null;TM=null;tmAt=0;selSt=null;selLv=null;filt='all';try{localStorage.setItem('nivi-run',cur)}catch(_){};open_.clear();tick()};
function ago(t){const s=Math.max(0,(Date.now()-(typeof t==='number'?t*1000:Date.parse(t)))/1000|0);return s<60?s+' s':s<3600?(s/60|0)+' min':(s/3600|0)+' h '+((s%3600)/60|0)+' min'}
function lvInc(id){const O=D.overview;if(['SYS.1','SYS.2','SYS.3'].includes(id))return '<div class="inc"><span class="once">once for the feature</span></div>';
 const st=O.stages.find(x=>x.per&&x.levels.includes(id));if(!st)return '';const IS={done:'✓',active:'●',waiting:'?',partial:'◐',skipped:'–',todo:'○'};
 return `<div class="inc">${st.per.map(c=>`<span class="${c.status}" title="increment ${c.code}">${c.code} ${IS[c.status]||''}</span>`).join('')}</div>`}
const PBV={'B2-architecture':['SWE.1','SWE.2'],'B1-baseline':['SWE.4'],'B5-crews':['SWE.3','SWE.4','SWE.6'],'B11-integration':['SWE.5'],'B13-system':['SYS.4'],'B14-runtime':['SYS.5'],'B15-docs':['ACC'],'B17-audit':['ACC'],'B18-guard':['ACC'],'H2':['ACC']};
const PBN={'B1-baseline':['Repos built and tested unchanged, before any code change (hover for why)','Baseline (B1): before any team changes code, the factory builds every repo exactly as it is and runs the repo\'s own existing tests. It changes nothing; it measures the starting point. Later, a test that was green here and is red after the change was broken by the feature; a test already red here is an environment or upstream problem, and no agent attempt is spent on it. V-model: the nearest level is SWE.4 (unit verification), run on the old code before SWE.3 starts, as the reference for regression; it is not the crews\' own SWE.4.']};
const VPB={};Object.entries(PBV).forEach(([k,v])=>v.forEach(l=>(VPB[l]=VPB[l]||[]).push(k)));
function vhl(ls,on){document.getElementById('vm')?.classList.toggle('vdim',on);document.querySelectorAll('.lv').forEach(e=>e.classList.toggle('vhl',on&&ls.includes(e.dataset.lv)));document.querySelectorAll('#pipe .step').forEach(e=>e.classList.toggle('vhl',on&&(e.dataset.pbv||'').split(' ').some(x=>ls.includes(x))))}
function lvPB(id){const st=VPB[id];if(!st||!D||!D.steps)return '';const S=Object.fromEntries(D.steps.map(x=>[x.id,x]));
 return `<div class="pbref"><span class="m">Phase B:</span>${st.map(k=>{const x=S[k]||{};return `<span class="pbs ${esc(x.status||'')}">${esc(x.label||k)}${PBN[k]?' (reference)':''}${x.status==='active'?' · now':x.status==='waiting'?' · needs you':''}</span>`}).join('')}</div>`}
function lvCard(id,side,i){const L=D.vmodel.levels[id];return `<div class="lv ${side} ${L.status} ${selLv===id?'sel':''}" style="--i:${i}" data-lv="${id}"><div class="h"><span class="c">${esc(id)}</span><span class="nm">${esc(L.name)}</span><span class="st pill ${L.status}">${sic(L.status)}${ST[L.status]}</span></div><div class="p">${esc(L.plain)}</div>${L.metric?`<div class="mt">${esc(L.metric)}</div>`:''}${lvInc(id)}${lvPB(id)}</div>`}
function vm(){const rows=D.vmodel.rows;$('vm').innerHTML=rows.map(([l,r],i)=>lvCard(l,'l',i)+`<div class="link" aria-hidden="true">⟷</div>`+lvCard(r,'rr',i)).join('');
 document.querySelectorAll('.lv').forEach(e=>e.onclick=()=>{selLv=selLv===e.dataset.lv?null:e.dataset.lv;filt=selLv?'level':'all';render()});
 document.querySelectorAll('.lv').forEach(e=>{e.onmouseenter=()=>vhl([e.dataset.lv],true);e.onmouseleave=()=>vhl([e.dataset.lv],false)});
 if(selLv){const L=D.vmodel.levels[selLv];$('lvd').innerHTML=`<div class="lvd"><b>${esc(selLv)} ${esc(L.name)}</b> <span class="m" style="font-size:12.5px">· agents: ${L.roles.length?L.roles.map(esc).join(', '):'scripts only'} · the shells below show only this level</span><div class="files">${L.files.length?L.files.map(f=>`<a href="#" data-f="${esc(f.path)}">${esc(f.path)} <span class="m">${f.kb} KB</span>${f.verdict?`<span class="vd ${f.verdict}">${f.verdict}</span>`:''}</a>`).join(''):'<span class="m">no work products yet</span>'}</div></div>`;
  document.querySelectorAll('[data-f]').forEach(a=>a.onclick=e=>{e.preventDefault();view(a.dataset.f)})}else $('lvd').innerHTML='';}
let mmd=0;const mmInit=()=>{try{if(window.mermaid)mermaid.initialize({startOnLoad:false,theme:isDark()?'dark':'default',securityLevel:'strict'})}catch(_){}};mmInit();
function mode(prev){$('ovh').hidden=!prev;$('ovp').hidden=prev;$('ovm').classList.toggle('on',prev);$('ovr').classList.toggle('on',!prev)}
async function view(p){$('ovt').textContent=p;$('ovp').textContent='loading…';$('ovh').innerHTML='';$('ov').classList.add('on');ovFrom=document.activeElement;setTimeout(()=>$('ovc').focus(),0);
 const r=await fetch('api/file?id='+encodeURIComponent(cur)+'&path='+encodeURIComponent(p));const t=await r.text();$('ovp').textContent=t;
 const isMd=/\.md$/i.test(p)&&r.ok;$('ovm').style.display=isMd?'':'none';$('ovr').style.display=isMd?'':'none';
 if(!isMd){mode(false);return}
 if(!window.marked||!window.DOMPurify){$('ovh').innerHTML='<p class="fm">Preview needs the marked / DOMPurify libraries from cdn.jsdelivr.net (offline?). Showing raw text.</p>';mode(false);return}
 let src=t,fm='';const m=src.match(/^---\n([\s\S]*?)\n---\n/);if(m){fm=m[1];src=src.slice(m[0].length)}
 const html=DOMPurify.sanitize(marked.parse(src,{gfm:true,breaks:false}));
 $('ovh').innerHTML=(fm?`<pre class="fm">${esc(fm)}</pre>`:'')+html;mode(true);
 const blocks=[...$('ovh').querySelectorAll('pre code.language-mermaid')];if(blocks.length)mmInit();
 for(const c of blocks){const div=document.createElement('div');div.className='mermaid';const code=c.textContent;c.parentElement.replaceWith(div);
  const id='mmd'+(mmd++);try{if(await mermaid.parse(code,{suppressErrors:true})===false)throw new Error('mermaid syntax');const {svg}=await mermaid.render(id,code);div.innerHTML=DOMPurify.sanitize(svg,{USE_PROFILES:{svg:true,svgFilters:true},ADD_TAGS:['foreignObject'],HTML_INTEGRATION_POINTS:{foreignobject:true}})}catch(e){const x=document.getElementById(id);if(x&&!div.contains(x))x.remove();div.innerHTML='<div class="fm">diagram has a Mermaid syntax error, shown as text</div><pre>'+esc(code)+'</pre>'}finally{document.getElementById('d'+id)?.remove()}}}
$('ovm').onclick=()=>mode(true);$('ovr').onclick=()=>mode(false);
let ovFrom=null;const ovClose=()=>{if(!$('ov').classList.contains('on'))return;$('ov').classList.remove('on');try{ovFrom&&ovFrom.focus()}catch(_){}};$('ovc').onclick=ovClose;$('ov').onclick=e=>{if(e.target===$('ov'))ovClose()};document.addEventListener('keydown',e=>{if(e.key==='Escape')ovClose()});
const dotc=s=>s.status==='running'?'':/^(done|GO|APPROVE)$/.test(s.status)?'ok':/RETURN|REJECT|error|lost/.test(s.status)?'bad':/blocked|usage|continue|stopped|idle/.test(s.status)?'wt':'';
const SL={blocked:'handed back',RETURN:'returned',REJECT:'rejected',continue:'continues in next session',done:'done',running:'running',lost:'ended without a result',stopped:'stopped',error:'error'};
function shown(){let s=D.sessions.slice().reverse();
 if(filt==='running')s=s.filter(x=>x.status==='running');else if(filt==='A')s=s.filter(x=>x.phase==='A');else if(filt==='B')s=s.filter(x=>x.phase==='B');
 else if(filt==='level'&&selLv){const roles=D.vmodel.levels[selLv].roles;s=s.filter(x=>roles.includes(x.role))}
 else if(filt==='roles'&&roleF){s=s.filter(x=>roleF.includes(x.role))}
 return s}
function shells(){const all=shown();const s=showAll?all:all.slice(0,12);
 const n=D.sessions.filter(x=>x.status==='running').length;
 $('chips').innerHTML=[['all','All '+D.sessions.length],['running','Running '+n],['A','Phase A (SYS)'],['B','Phase B (SWE)']].map(([k,l])=>`<button class="${filt===k?'on':''}" data-c="${k}">${l}</button>`).join('')+(selLv?`<button class="on" data-c="all">level ${esc(selLv)} ✕</button>`:'')+(filt==='roles'&&roleF?`<button class="on" data-c="all">${esc(roleL)} ✕</button>`:'');
 document.querySelectorAll('[data-c]').forEach(b=>b.onclick=()=>{filt=b.dataset.c;if(filt!=='level'){selLv=null}if(filt!=='roles'){roleF=null}render()});
 // v0.23.9: no agent working while Phase B runs = scripted work (harness checks in Docker): say so, show it
 {const T=(D.tasks||[]).filter(t=>t.status==='running'),busy=D.sessions.some(x=>x.phase==='B'&&x.status==='running');
  const h=D.running&&!busy&&T.length?`<div class="agi"><b>No agent is working right now.</b> Phase B is running scripted work, without an agent session (so no shell here). Click the row to see its container log.</div>${tlist(T)}`:'';
  if($('agidle')._h!==h){$('agidle').innerHTML=h;$('agidle')._h=h}}
 // v0.23.7: keyed, in-place update. Cards are kept, only changed parts are rewritten, and each shell keeps
 // its own scroll position (pinned to the end only while you are at the end), so a refresh never jumps.
 const box=$('shells');
 if(!s.length){box.innerHTML='<span class="empty">No agent session for this filter yet. Phase A agents appear while /nivi writes and reviews the spec; Phase B crews after H1.</span>'}
 else{box.querySelector('.empty')?.remove();
  const have={};box.querySelectorAll(':scope>.sh').forEach(e=>have[e.dataset.k]=e);const want=new Set(s.map(x=>x.key));
  Object.keys(have).forEach(k=>{if(!want.has(k))have[k].remove()});
  let prev=null;
  s.forEach(x=>{const op=open_.has(x.key)||x.status==='running';const c=cache[x.key];
   let el=have[x.key];if(!el){el=document.createElement('div');el.dataset.k=x.key;el.innerHTML='<div class="hd"></div><div class="bd" hidden></div><div class="sm" hidden></div>';
    const hd=el.firstChild;hd.dataset.k=x.key;hd.tabIndex=0;hd.setAttribute('role','button');
    hd.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();hd.click()}};
    hd.onclick=()=>{const k=x.key;open_.has(k)?open_.delete(k):open_.add(k);if(open_.has(k))load(k).then(shells);shells()};
    el.querySelector('.bd').dataset.k=x.key}
   const want_at=prev?prev.nextSibling:box.firstChild;if(el!==want_at)box.insertBefore(el,want_at);prev=el;
   el.className='sh'+(x.status==='running'?' running':'');
   const hd=el.querySelector('.hd'),bd=el.querySelector('.bd'),sm=el.querySelector('.sm');
   const hh=`<span class="sd ${dotc(x)}"></span><span class="ro">${esc(x.name||x.role)}</span><span class="lb">${esc(x.role)} · ${esc(x.model||'')} ${esc(x.label||'')}</span><span class="us">${esc(SL[x.status]||x.status)} · ${c&&c.turns?c.turns+' turns · ':''}${x.use?esc(x.use)+' · ':''}${esc(ago(x.updated))} ago</span>`;
   if(hd._h!==hh){hd.innerHTML=hh;hd._h=hh}
   bd.hidden=!op;
   if(op){const n=c?c.items.length:-1,last=c&&n?c.items[n-1].t:'';
    const end=bd._n===undefined||bd._n<1||bd.scrollTop+bd.clientHeight>=bd.scrollHeight-20;
    // scrolled up = reading: hold the text still (the server window slides at 400 lines), show a jump-to-end chip
    if(!end&&(bd._n!==n||bd._l!==last)){if(!el.querySelector('.shnew')){const b=document.createElement('button');b.type='button';b.className='shnew';b.textContent='new output ↓';b.onclick=()=>{bd.scrollTop=bd.scrollHeight};el.insertBefore(b,sm)}}
    if(end&&(bd._n!==n||bd._l!==last)){const top=bd.scrollTop;el.querySelector('.shnew')?.remove();
     bd.innerHTML=c?c.items.map(i=>`<div class="${i.k}">${i.k==='run'?'▸ ':i.k==='user'?'PO› ':''}${esc(i.t)}</div>`).join(''):'loading…';
     bd._n=n;bd._l=last;bd.scrollTop=bd.scrollHeight}}
   const st=x.summary&&!op?x.summary:'';sm.hidden=!st;if(sm.textContent!==st)sm.textContent=st});
 }
 $('more').innerHTML=all.length>12?`<button class="more" type="button" id="mb">${showAll?'Show fewer':'Show all '+all.length+' sessions'}</button>`:'';
 if($('mb'))$('mb').onclick=()=>{showAll=!showAll;shells()};}
async function load(k){const r=await (await fetch('api/shell?id='+encodeURIComponent(cur)+'&key='+encodeURIComponent(k))).json();cache[k]=r.error?{items:[{k:'m',t:r.error}]}:r;}
function ovw(){const O=D.overview,H=O.head;
 const IS={done:'✓',active:'●',waiting:'?',partial:'◐',skipped:'–',todo:'○'};
 $('jr').innerHTML=O.stages.map(x=>(x.n===1?'<li class="jg">System side · done once for the whole feature (SYS.1–SYS.3, H1)</li>':x.n===5?'<li class="jg">Software and verification side · one pass per increment S0 → S1 → S2 of the same V (SWE.1–SWE.6, SYS.4, SYS.5, H2)</li>':'')+`<li class="${x.status} ${selSt===x.id?'sel':''}" data-st="${x.id}" id="st-${x.id}" tabindex="0"><div class="num">${x.status==='done'?ic('check'):x.human?ic('person'):x.n}</div><div class="bx">
  <div class="t"><b>${x.n}. ${esc(x.title)}</b><span class="pill ${x.status}">${sic(x.status)}${ST[x.status]||x.status}</span><span class="w">${esc(x.when)}</span></div>
  ${x.once?'<div class="inc"><span class="once">once for the whole feature</span></div>':x.per?`<div class="inc">${x.per.map(c=>`<span class="${c.status}" title="increment ${c.code}: ${ST[c.status]||c.status}">${c.code} ${IS[c.status]||''}</span>`).join('')}</div>`:''}
  <div class="pl">${esc(x.plain)}</div>${x.result?`<div class="rs ${/^previous/.test(x.result)?'prev':''}">${esc(x.result)}</div>`:''}
  ${x.who.length?`<div class="who">${x.who.map(w=>`<span>${esc(w)}</span>`).join('')}</div>`:''}
  ${selSt===x.id?`<div class="xp"><span class="m" style="font-size:12px">ASPICE ${x.levels.map(esc).join(', ')} · what it produced:</span><div class="files">${x.files.length?x.files.map(f=>`<a href="#" data-f="${esc(f.path)}">${esc(f.path)}${f.verdict?`<span class="vd ${f.verdict}">${f.verdict}</span>`:''}</a>`).join(''):'<span class="m">nothing yet</span>'}</div>${x.roles.length?`<button class="btn" type="button" data-w="${x.id}">Watch these agents</button>`:''}<button class="btn g" type="button" data-v="${esc(x.levels[0])}">Show in V-model</button></div>`:''}
 </div></li>`).join('');
 document.querySelectorAll('#jr li[data-st]').forEach(li=>{li.onclick=e=>{if(e.target.closest('a,button'))return;selSt=selSt===li.dataset.st?null:li.dataset.st;ovw();stepper();const n=$('st-'+li.dataset.st);n&&n.focus({preventScroll:true})};li.onkeydown=e=>{if((e.key==='Enter'||e.key===' ')&&e.target===li){e.preventDefault();li.click()}}});
 document.querySelectorAll('#jr [data-f]').forEach(a=>a.onclick=e=>{e.preventDefault();view(a.dataset.f)});
 document.querySelectorAll('#jr [data-w]').forEach(b=>b.onclick=()=>{const x=O.stages.find(s=>s.id===b.dataset.w);roleF=x.roles;roleL='step '+x.n;filt='roles';selLv=null;setTab('agents');render()});
 document.querySelectorAll('#jr [data-v]').forEach(b=>b.onclick=()=>{selLv=b.dataset.v;filt='level';setTab('pipe');render()});
 const SW={done:'accepted',current:'now',next:'later'},PC={done:'done',current:'active',next:'todo'};$('c-teams').hidden=!O.deliveries.length;$('c-teams').textContent=O.deliveries.reduce((a,d)=>a+d.packages.length,0);
 $('dl').innerHTML=O.deliveries.length?O.deliveries.map(d=>`<div class="dlv ${d.when}"><div class="h"><b>${esc(d.name)}</b><span class="c">${esc(d.code)}</span><span class="pill ${PC[d.when]}">${sic(PC[d.when])}${SW[d.when]}</span></div><div class="wh">${esc(d.what)}</div>
  <table>${d.packages.map(p=>`<tr><td>${esc(p.ecu)}</td><td>${esc(p.team)}</td><td class="n m">${p.sys} req.</td><td class="s ${p.state==='built'?'built':p.state==='queued'?'queued':p.state==='not started'?'not':'act'}">${p.state==='built'?'✓ built':esc(p.state)}</td></tr>`).join('')}</table></div>`).join(''):'<span class="empty">No team packages yet. They are planned in step 5 (Design the software).</span>';
 const V=O.deliv;$('odl').innerHTML=V?`<div class="mi ${V.h2?'ok':'warn'}"><b>${V.h2?'Approved release candidate (H2)':'Test delivery: not approved at H2 yet'}</b><div>Built ${esc((V.built||'').slice(0,16).replace('T',' '))} · ${Object.entries(V.repos).map(([r,n])=>esc(r)+': '+n+' patch(es)').join(' · ')} · ${V.verified?'✓ patches proven to rebuild the tested code':'⚠ some repo uses its combined patch'}</div>
  <div style="margin-top:6px">One command: <code>${esc(V.dir)}/deploy.sh apply</code> · dry run <code>check</code> · take out <code>undo</code> · <a href="#" data-f="${esc(V.readme)}">open README</a></div>
  <div class="who" style="margin-top:6px">${Object.entries(V.teams).map(([t,fs])=>`<span title="${esc(fs.join('\n'))}">${esc(t)} · ${fs.length}</span>`).join('')}</div></div>`:'<span class="empty">No delivery yet. It is written after the system tests (step 9), in 50-delivery/.</span>';
 document.querySelectorAll('#odl [data-f]').forEach(a=>a.onclick=e=>{e.preventDefault();view(a.dataset.f)});
 $('ms').innerHTML=O.missing.length?O.missing.map(m=>`<div class="mi ${m.sev}"><b>${esc(m.title)}</b><div>${esc(m.text)}${m.how?` · <code>${esc(m.how)}</code>`:''}${m.file?` · <a href="#" data-f="${esc(m.file)}">open</a>`:''}</div></div>`).join(''):'<span class="empty">Nothing is missing: every planned delivery is built and tested.</span>';
 document.querySelectorAll('#ms [data-f]').forEach(a=>a.onclick=e=>{e.preventDefault();view(a.dataset.f)});
 $('ft').innerHTML=O.factory_todo.map(([t,x])=>`<p class="ft"><b>${esc(t)}:</b> <span>${esc(x)}</span></p>`).join('');
 if(!$('gl').innerHTML)$('gl').innerHTML=O.glossary.map(([t,x])=>`<dt>${esc(t)}</dt><dd>${esc(x)}</dd>`).join('');}
function stgCompany(){$('stgh').textContent='Development stage · one V-model, all ECUs in parallel (company flow)';$('stghint').innerHTML='<b>One ASPICE V-model per feature.</b> The system side (SYS.1–SYS.3) and the <b>interface contract</b> are done once and approved at H1, like an OEM. Then the teams of <b>every impacted ECU build in parallel</b> against that contract, like suppliers; each ECU signs off automatically when its integrated image is green. Then <b>one</b> system integration (ECU bench tests, SYS.4, SYS.5 in CARLA) and <b>one</b> H2. Change the flow in the <b>Modes</b> tab.';
 const O=D.overview,C=O.company,W={done:'✓ done',current:'● now',next:'○ next'};
 const E={signed:['done','✓ signed off'],red:['waiting','✗ integration red'],built:['current','built, integrating'],building:['current','● building'],todo:['next','○ to do']};
 $('trk').innerHTML=`<div class="seg ${C.spec==='done'?'done':'current'}"><span class="grp">System side · once</span><b>Specification + contract</b><small>SYS.1–SYS.3 · UC · interface contract · H1</small><div class="s">${C.spec==='done'?'✓ approved':'● now'}</div><span class="ar">▶</span></div>`
  +`<div class="seg ${C.ecus.every(e=>e.status==='signed')?'done':C.ecus.some(e=>e.status!=='todo')?'current':'next'}" style="flex:2 1 0"><span class="grp">Software side · all ECUs in parallel</span><b>ECU teams (suppliers)</b><small>SWE.1–SWE.6 per ECU · automatic sign-off</small><div class="inc">${C.ecus.map(e=>`<span class="${E[e.status][0]==='done'?'done':E[e.status][0]==='waiting'?'waiting':E[e.status][0]==='current'?'active':''}">${esc(e.ecu)} ${E[e.status][1].split(' ')[0]}</span>`).join('')}</div><span class="ar">▶</span></div>`
  +`<div class="seg ${C.system}"><span class="grp">System integration · once</span><b>All ECUs together</b><small>ECU bench tests · SYS.4 · SYS.5 CARLA</small><div class="s">${W[C.system]}</div><span class="ar">▶</span></div>`
  +`<div class="seg ${C.h2==='done'?'done':C.h2==='waiting'?'current':'next'}"><span class="grp">Release · once</span><b>H2</b><small>your acceptance</small><div class="s">${C.h2==='done'?'✓ accepted':C.h2==='waiting'?'● waiting for you':'○ next'}</div></div>`;
 $('stc').innerHTML=C.ecus.map(e=>`<div class="sc ${E[e.status][0]==='done'?'done':E[e.status][0]==='next'?'next':'current'}"><div class="hd"><span class="cd">ECU</span><span class="nm">${esc(e.ecu)}</span><span class="pill ${E[e.status][0]==='done'?'done':E[e.status][0]==='waiting'?'waiting':E[e.status][0]==='next'?'todo':'active'}">${esc(E[e.status][1])}</span></div>
  ${e.teams.map(t=>`<div class="rw" style="grid-template-columns:18px 1fr"><span class="${t.phase==='built'?'g':'b'}">${ic(t.phase==='built'?'check':'dot')}</span><span><b>${esc(t.team)}</b> · ${esc(t.phase)}</span></div>`).join('')}
  <div class="pb"><i style="width:${e.total?Math.round(100*e.done/e.total):0}%"></i></div><p class="ft">${e.done} of ${e.total} team packages built${e.signoff?' · signed off '+esc(e.signoff):''}</p></div>`).join('')||'<span class="empty">the ECU packages are planned in step 5 (Design the software)</span>';
 const b=$('stagebadge');b.className='pill active';b.textContent='Company flow · '+C.ecus.filter(e=>e.status==='signed').length+'/'+C.ecus.length+' ECUs signed off';}
let STGH0=null;function stg(){const O=D.overview,L=O.ladder||[];if(STGH0===null)STGH0=[$('stgh').textContent,$('stghint').innerHTML];if(O.flow==='company'&&O.company){stgCompany();return}$('stgh').textContent=STGH0[0];$('stghint').innerHTML=STGH0[1];if(!L.length){$('trk').innerHTML='';$('stc').innerHTML='<span class="empty">the increments are planned in step 5 (Design the software)</span>';$('stagebadge').textContent='';$('stagebadge').hidden=true;return}
 const sp=O.stages.filter(x=>x.once),spDone=sp.every(x=>x.status==='done'),spSt=spDone?'done':sp.some(x=>x.status!=='todo')?'current':'next';
 const W={done:'✓ done',current:'● now',next:'○ next'};
 $('trk').innerHTML=`<div class="seg ${spSt}"><span class="grp">System side · once</span><b>Specification</b><small>SYS.1–SYS.3 · UC · approved at H1</small><div class="s">${spDone?'✓ approved':W[spSt]}</div><span class="ar">▶</span></div>`
  +L.map((x,i)=>`<div class="seg ${x.when}"><span class="grp">Software side · increment ${i+1}${x.code==='S2'?' · release':''}</span><b>${esc(x.code)} ${esc(x.short)}</b><small>SWE.1–SWE.6 · SYS.4${x.code==='S2'?' · SYS.5':''} · H2</small><div class="s">${x.when==='done'?(x.unaccepted?'⚠ built, not accepted at H2':'✓ accepted'+(x.accepted?' '+esc(x.accepted):'')):W[x.when]}</div>${i<L.length-1?'<span class="ar">▶</span>':''}</div>`).join('');
 const act=O.stages.find(s=>s.status==='active'||s.status==='waiting');const P={done:'done',current:'active',next:'todo'},Wt={done:'done',current:'now',next:'next'};
 $('stc').innerHTML=L.map(x=>`<div class="sc ${x.when}"><div class="hd"><span class="cd">${esc(x.code)}</span><span class="nm">${esc(x.short)}</span><span class="pill ${P[x.when]}">${Wt[x.when]}</span></div><div class="tt">${esc(x.title)}</div>
  <div class="rw"><span class="rk">Adds</span><span>${esc(x.built)}</span></div><div class="rw"><span class="rk">Tested</span><span>${esc(x.tested)}</span></div><div class="rw"><span class="rk">Runs in</span><span> ${esc(x.where)}</span></div>
  ${x.progress?`<div class="pb" title="team packages built"><i style="width:${x.progress[1]?Math.round(100*x.progress[0]/x.progress[1]):0}%"></i></div><p class="ft">${x.progress[0]} of ${x.progress[1]} team packages built (all increments so far)</p>`:'<p class="ft">no new team packages: this increment runs what is built in X-Verse with CARLA</p>'}
  ${x.when==='done'&&x.unaccepted?`<div class="nw" style="color:var(--wait)">⚠ the run moved on to the next increment without your H2 acceptance of this one</div>`:x.when==='done'?`<div class="ok">✓ increment accepted by you at H2${x.accepted?' on '+esc(x.accepted):''}</div>`:x.when==='current'&&act?`<div class="nw">● now: step ${act.n} of ${O.stages.length}, ${esc(act.title)}</div>`:''}</div>`).join('');
 const n=O.stage_now;const b=$('stagebadge');b.className='pill '+(n&&n.when==='done'?'done':'active');b.hidden=!n;b.textContent=n?`Increment ${n.code} · ${n.short}${n.when==='done'?' · accepted':' · in progress'}`:'';}
let K=null,kInc=null,kTeam='',kQ='',kOpen=new Set(),kAt=0;
let A=null,aAt=0,aHov=null;
async function aload(){if(!cur)return;A=await (await fetch('api/arch?id='+encodeURIComponent(cur))).json();aAt=Date.now();adraw()}
function apipe(){$('apipe').innerHTML=(D&&D.steps?D.steps:[]).map(s=>`<span class="${s.status}">${s.status==='done'?'✓ ':s.status==='active'?'● ':''}${esc(s.label)}</span>`).join('<span class="sep" aria-hidden="true">›</span>');}
function adraw(){if(!A||A.error)return;
 apipe();
 const X=A.activity;$('anow').innerHTML=X?`<div class="now" style="display:block"><b>● Now: ${esc(X.step||'')}</b> · ${esc(X.who)}${X.last?`<br><span class="m">last: ${esc(X.last)}</span>`:''}${X.note?`<br><span class="m">${esc(X.note)}</span>`:''}${tlist(X.tasks)}</div>`:'<div class="m" style="font-size:13px;margin:4px 0 10px">Nothing is running right now.</div>';
 const E=A.ecus,ids=E.map(e=>e.ecu),inc={},out={};ids.forEach(i=>{inc[i]=0;out[i]=[]});A.links.forEach(l=>{inc[l.to]++;out[l.from].push(l.to)});
 const rank={};let q=ids.filter(i=>!inc[i]);if(!q.length)q=[A.links.length?A.links[0].from:ids[0]];q.forEach(i=>rank[i]=0);
 while(q.length){const n=q.shift();for(const t of out[n]||[])if(rank[t]===undefined){rank[t]=rank[n]+1;q.push(t)}}
 ids.forEach(i=>{if(rank[i]===undefined)rank[i]=Math.max(0,...Object.values(rank))+1});
 /* hub layout: the gateway (X-COM) sends and receives every message, so it is a wide bar at the bottom and every other ECU
    sits in one row on top of it; each sender→receiver set is one straight vertical wire with its own tag */
 const deg={};ids.forEach(i=>deg[i]=0);A.links.forEach(l=>{deg[l.from]++;deg[l.to]++});
 const hub=ids.find(i=>/xcom|x-com/i.test(i))||ids.filter(i=>/gateway/i.test(i)).sort((x,y)=>deg[y]-deg[x])[0]||ids.slice().sort((x,y)=>deg[y]-deg[x])[0];
 const top=ids.filter(i=>i!==hub).sort((x,y)=>(rank[x]-rank[y])||ids.indexOf(x)-ids.indexOf(y));
 const W=250,GX=40,V=190,hh=e=>78+e.teams.length*48+(e.repos.length?16:0),EC={};E.forEach(e=>EC[e.ecu]=e);
 const side=A.links.filter(l=>l.from!==hub&&l.to!==hub&&l.from!==l.to),T0=side.length?20+70:20,pos={};
 top.forEach((i,n)=>pos[i]={x:20+n*(W+GX),y:T0,w:W,h:hh(EC[i])});
 const rowB=T0+Math.max(0,...top.map(i=>pos[i].h)),Wt=Math.max(20+top.length*(W+GX),W+40);
 if(hub){const e=EC[hub];pos[hub]={x:20,y:top.length?rowB+V:20,w:Wt-40,h:72+46+(e.repos.length?14:0)}}
 const H=hub?pos[hub].y+pos[hub].h+20:rowB+20;
 const flow=A.running&&['B11-integration','B13-system','B14-runtime'].includes(A.step);
 const CL={todo:'to do',tests:'tests first',code:'coding',review:'code review',done:'done',out:'deferred',backlog:'later increment'};
 const PAL=isDark()?['#58a6ff','#3fb950','#d29922','#f778ba','#a371f7','#39c5cf','#f0883e']:['#0969da','#1a7f37','#9a6700','#bf3989','#8250df','#0f6e75','#bc4c00'],colr={};top.forEach((i,n)=>colr[i]=PAL[n%PAL.length]);if(hub)colr[hub]=isDark()?'#9198a1':'#59636e';
 const tag=l=>{const sg=l.sigs.map(String),sig=sg.every(x=>/^SIG-/.test(x)),n=sig?5:3;return (sig?'SIG '+sg.slice(0,n).map(x=>x.slice(4)).join('·'):sg.slice(0,n).join(' '))+(sg.length>n?` +${sg.length-n}`:'')};
 const ports={};A.links.forEach(l=>{const o=l.from===hub?l.to:l.to===hub?l.from:null;if(o&&pos[o])(ports[o]=ports[o]||[]).push(l)});
 const W2=[];Object.entries(ports).forEach(([o,ls])=>{ls.sort((x,y)=>(x.to===hub?0:1)-(y.to===hub?0:1));const p=pos[o];ls.forEach((l,j)=>W2.push({l,o,x:p.x+p.w*(j+1)/(ls.length+1),down:l.to===hub}))});
 let svg=`<svg width="${Wt}" height="${H}"><defs>`+[...new Set(Object.values(colr))].map(c=>`<marker id="ah${c.slice(1)}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="${c}"/></marker>`).join('')+'</defs>';
 const wire=(l,d,c,lx,ly)=>{const lab=tag(l),w=lab.length*6.4+14;return `<g class="lk" data-f="${esc(l.from)}" data-t="${esc(l.to)}"><title>${esc(l.from+' → '+l.to+'\n'+l.names.join('\n'))}</title><path class="hit" d="${d}"/><path class="l${flow?' flow':''}" d="${d}" style="stroke:${c}" marker-end="url(#ah${c.slice(1)})"/><rect x="${lx-w/2}" y="${ly-9}" width="${w}" height="18" rx="9" style="stroke:${c}"/><text x="${lx}" y="${ly+4}" text-anchor="middle" style="fill:${c}">${esc(lab)}</text></g>`};
 W2.forEach(k=>{const p=pos[k.o],yb=p.y+p.h,yh=pos[hub].y,c=colr[k.o],d=k.down?`M${k.x},${yb} V${yh}`:`M${k.x},${yh} V${yb}`;
  svg+=wire(k.l,d,c,k.x,rowB+V*(k.down?0.33:0.67))});
 side.forEach(l=>{const a=pos[l.from],b=pos[l.to];if(!a||!b)return;const x1=a.x+a.w*0.5,x2=b.x+b.w*0.5,yt=T0,ap=20;
  svg+=wire(l,`M${x1},${yt} C${x1},${ap} ${x2},${ap} ${x2},${yt}`,colr[l.from],(x1+x2)/2,ap+12)});
 svg+='</svg>';
 let h='';E.forEach(e=>{const p=pos[e.ecu],busy=e.teams.some(t=>t.now)||Object.values(e.baseline).includes('building');
  const rp=e.repos.map(r=>{const b=e.baseline[r];return esc(r)+(b==='green'?'<i class="g">✓</i>':b==='red'?'<i class="r">✗</i>':b==='building'?'<i class="b">● building baseline</i>':'')}).join(' · ');
  if(!p)return;h+=`<div class="ab${busy?' busy':''}${e.ecu===hub?' hub':''}" data-e="${esc(e.ecu)}" style="left:${p.x}px;top:${p.y}px;width:${p.w}px;height:${p.h}px"><h3>${esc(e.ecu)}</h3><div class="stk" title="${esc((e.stack||'')+(e.role?' · '+e.role:''))}">${esc(e.stack||'')}${e.role?' · '+esc(e.role):''}</div>${rp?`<div class="rp">${rp}</div>`:''}`+'<div class="tm">'+e.teams.map(t=>`<div class="at ${t.col}${t.now?' nowt':''}" title="${esc(t.key)}">${t.now?`<span class="wk">● ${esc(t.now)}</span>`:''}<b>${esc(t.team)}</b><span class="m">${esc(CL[t.col]||t.col)} · ${t.n} req.${t.review?' · review r'+t.review:''}</span></div>`).join('')+'</div></div>'});
 const ar=$('arch');ar.style.width=Wt+'px';ar.style.height=H+'px';ar.innerHTML=svg+h;
 const hl=()=>{const f=aHov;ar.classList.toggle('foc',!!f);ar.querySelectorAll('g.lk').forEach(g=>g.classList.toggle('hl',!!f&&(f.e?g.dataset.f===f.e||g.dataset.t===f.e:g.dataset.f===f.f&&g.dataset.t===f.t)));ar.querySelectorAll('.ab').forEach(x=>x.classList.toggle('hl',!!f&&!!f.e&&x.dataset.e===f.e))};
 ar.querySelectorAll('g.lk').forEach(g=>{g.onmouseenter=()=>{aHov={f:g.dataset.f,t:g.dataset.t};hl()};g.onmouseleave=()=>{aHov=null;hl()}});
 ar.querySelectorAll('.ab').forEach(x=>{x.onmouseenter=()=>{aHov={e:x.dataset.e};hl()};x.onmouseleave=()=>{aHov=null;hl()};x.onclick=()=>{aSel=x.dataset.e;tfload()};x.classList.toggle('asel',x.dataset.e===aSel)});hl();
 const O=A.other||[];$('aoth').innerHTML=`<summary>${O.length} other X-Verse ECU${O.length===1?'':'s'} not in this request (context only)</summary>`+O.map(o=>`<span class="oe"><b>${esc(o.ecu)}</b> · ${esc(o.stack)}${o.role?' · '+esc(o.role):''}</span>`).join('');
 if(!aSel&&E.length)aSel=(E.find(e=>e.teams.some(t=>t.now))||E.find(e=>e.teams.some(t=>t.col!=='done'&&t.col!=='out'))||E[0]).ecu;if(aSel&&Date.now()-tfAt>4000)tfload()}
/* v0.18 team flows of one ECU */
let aSel=null,TF=null,tfAt=0;
async function tfload(){if(!cur||!aSel)return;tfAt=Date.now();TF=await (await fetch('api/teamflow?id='+encodeURIComponent(cur)+'&ecu='+encodeURIComponent(aSel))).json();tfdraw();document.querySelectorAll('#arch .ab').forEach(x=>x.classList.toggle('asel',x.dataset.e===aSel))}
const tfOpen={};
function tfdraw(){if(!TF||TF.error){$('aflow').textContent=TF&&TF.error||'';return}
 $('aflowh').textContent=`Team flows · ${TF.ecu}${TF.stack?' ('+TF.stack+')':''} · ${TF.teams.length} team${TF.teams.length===1?'':'s'}`;
 const NW=118,GX=30,NH=54,Y0=6;
 $('aflow').className='';$('aflow').innerHTML=TF.teams.map(t=>{const N=t.nodes,ix={};N.forEach((n,i)=>ix[n.id]=i);
  const L=t.loops.filter(l=>l.n||['bench'].includes(l.from)),W=N.length*(NW+GX),H=Y0+NH+24+L.length*19+12;
  let sv=`<svg width="${W}" height="${H}"><defs><marker id="tfa" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0L10,5L0,10z" style="fill:var(--wire)"/></marker><marker id="tfo" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0L10,5L0,10z" style="fill:var(--warn)"/></marker></defs>`;
  N.forEach((n,i)=>{if(i<N.length-1){const x=i*(NW+GX)+NW,y=Y0+NH/2;sv+=`<path d="M${x+2},${y} H${x+GX-2}" style="stroke:var(--wire)" stroke-width="1.5" fill="none" marker-end="url(#tfa)"/>`}});
  L.forEach((l,j)=>{const a=ix[l.from],b=ix[l.to];if(a===undefined||b===undefined)return;const xa=a*(NW+GX)+NW/2,xb=b*(NW+GX)+NW/2,yb=Y0+NH,yd=yb+16+j*19,c=l.n?'var(--warn)':'var(--fg-subtle)';
   sv+=`<path d="M${xa},${yb} V${yd} H${xb+6} V${yb+2}" style="stroke:${c}" stroke-width="1.4" stroke-dasharray="5 3" fill="none" marker-end="url(#${l.n?'tfo':'tfa'})"/><text x="${(xa+xb)/2}" y="${yd-3}" text-anchor="middle" style="fill:${c}">${esc(l.label)}${l.n?' ×'+l.n:''}</text>`});
  sv+='</svg>';
  const nd=N.map((n,i)=>`<div class="tn ${n.status}" title="${esc(n.plain)}" style="left:${i*(NW+GX)}px;top:${Y0}px;width:${NW}px;height:${NH}px"><b>${esc(n.label)}</b><small>${n.runs?n.runs+' run'+(n.runs>1?'s':''):''}</small></div>`).join('');
  const lv=t.live?`<span class="lv">● ${esc(t.live.role)} (${esc(t.live.tier)}) working ${esc(ago(t.live.since))}</span>`:'';
  const fb=t.cr?`<span class="m">last change: ${esc(t.cr)}</span>`:'';
  const RT=(t.returns||[]).slice().reverse(),nb=RT.filter(x=>x.to).length;
  const rt=RT.length?`<details class="tfr"${tfOpen[t.key]?' open':''} data-k="${esc(t.key)}"><summary>Why it went back · ${nb} return${nb===1?'':'s'}${RT.length>nb?' · '+(RT.length-nb)+' notes':''} (newest first)</summary><table><tr><th>when</th><th>from → to</th><th>who</th><th>why</th></tr>${RT.map(x=>`<tr class="${x.to?'':'note'}"><td class="m">${esc((x.at||'').slice(5,16).replace('T',' '))}</td><td>${x.to?esc((x.from||'?')+' → '+x.to):''}</td><td>${esc(x.who)}</td><td>${esc(x.why)}${x.file?` <a href="#" data-rf="${esc(x.file)}">open</a>`:''}</td></tr>`).join('')}</table></details>`:'';
  return `<div class="tf"><div class="th"><b>${esc(t.team)}</b><span class="m">${esc(t.app)}</span>${lv}${fb}</div><div class="tfw"><div class="tfs" style="width:${W}px;height:${H}px">${sv}${nd}</div></div>${rt}</div>`}).join('')||'<span class="empty">No team package on this ECU in this request.</span>';
 document.querySelectorAll('#aflow [data-rf]').forEach(a=>a.onclick=e=>{e.preventDefault();view(a.dataset.rf)});
 document.querySelectorAll('#aflow details.tfr').forEach(d=>d.ontoggle=()=>{tfOpen[d.dataset.k]=d.open})}
/* v0.18 the factory at a glance */
let FX=null,fxAt=0,RUNS=[];
async function fxload(){if(!cur)return;fxAt=Date.now();const [a,b]=await Promise.all([fetch('api/factory?id='+encodeURIComponent(cur)),fetch('api/tokens?id='+encodeURIComponent(cur))]);FX=await a.json();FX.meter=await b.json().catch(()=>null);if(FX.meter&&!FX.meter.error){TM=FX.meter;tmAt=Date.now()}fxdraw()}
const MT=v=>(v/1e6).toFixed(1)+' M',KT=v=>v>=1000?(v/1000).toFixed(1)+' k':v.toFixed(0);
function tmline(T,bud){if(!T||T.error||!T.total)return T&&T.error?`<div class="m">${esc(T.error)}</div>`:'';const M=MT,t=T.total,r1=T.rate['60s'],r5=T.rate['300s'],f=T.forecast||{};const B=T.budget||bud;
 const live=T.idle_s!=null&&T.idle_s<120;const k=KT;
 return `<div class="tmk">
 <span>Spent <b>${M(t.all.context)}</b> context · <b>${M(t.all.output)}</b> output</span>
 <span>Phase A <b>${M(t.A.context)}</b> · Phase B <b>${M(t.B.context)}</b>${B?' / '+(B/1e6).toFixed(0)+' M budget':''}</span>
 <span>${live?'<span class="g">● now</span>':'idle'} <b>${k(r1.context)}</b> tok/s context · <b>${k(r1.output)}</b> tok/s output <span class="m">(5 min: ${k(r5.context)} · ${k(r5.output)})</span></span>
 <span>Forecast Phase B <b>${f.phase_b_context?M(f.phase_b_context):'–'}</b>${f.remaining!=null&&f.phase_b_context?' (remaining '+M(f.remaining)+')':''}${B&&f.phase_b_context?(f.phase_b_context>B?' <span class="pill bad">over budget</span>':''):''}</span></div>${f.basis?`<p class="m" style="font-size:12px;margin:8px 0 0">Forecast basis: ${esc(f.basis)}</p>`:''}`}
const PH={null:'to do',branch:'to do',tests:'tests',red:'tests fail first',build:'coding',review:'review',done:'done'};
function fxdraw(){const F=FX;if(!F||(F.error&&!F.macro))return;const M={};F.macro.forEach(m=>M[m.id]=m);
 const ban=$('fxban');const tk=F.tokens||{},bud=F.budget||0;const ctx=tk.context?(tk.context/1e6).toFixed(1)+' M':'–';
 const teams=F.ecus.flatMap(e=>e.teams),done=teams.filter(t=>t.phase==='done').length;
 ban.className='fxban';
 
 ban.innerHTML=`<div class="k"><span><b>${done}/${teams.length}</b> team packages done</span><span><b>${F.ecus.length}</b> ECUs in this request</span><span><b>${F.loops.ecu_bench}</b>/2 ECU-bench loops</span><span><b>${F.loops.problems}</b> problems · <b>${F.loops.changes}</b> changes</span><span><b>${ctx}</b>${bud?' / '+(bud/1e6).toFixed(0)+' M':''} tokens</span><span><b>${F.visits}</b> agent sessions</span>${F.running&&F.now?`<span class="b">● now: ${esc(F.now)}</span>`:''}</div>${tlist(F.tasks)}`;
 /* layout: 3 columns */
 const CW=300,GX=96,X=[16,16+CW+GX,16+2*(CW+GX)],NH=52,G=26,T=34,ne=F.ecus.length,TH=40+ne*50+(F.other_ecus.length?22:0);
 const pos={request:[0,T],spec:[0,T+NH+G],H1:[0,T+2*(NH+G)],arch:[1,T],teams:[1,T+NH+G]};
 ['integ','system','live','evidence','H2','deploy'].forEach((k,i)=>pos[k]=[2,T+i*(NH+G)]);
 const hgt=k=>k==='teams'?TH:NH,W=X[2]+CW+16,H=Math.max(T+6*(NH+G),T+NH+G+TH+G)+40;
 const box=k=>{const [c,y]=pos[k];return {x:X[c],y,w:CW,h:hgt(k)}};
 const sub={request:'what you asked for',spec:'UC, signals, routes, reviews',H1:'you approved the spec',arch:`team requirements (TRS)${F.loops.arch?' · '+F.loops.arch+' review rounds':''}`,
  teams:'',integ:'each ECU: its teams together',system:'ECUs together, isolated bench',live:'live run in Studio with CARLA + each team\'s ECU tests',evidence:'docs, trace, golden guard',H2:'you accept the release',deploy:'patch into the X-Verse workspace (~/xverse-ws), with undo'};
 let h='';[['Specify · the OEM part',0],['Build · the suppliers, in parallel',1],['Verify & release',2]].forEach(([t,c])=>h+=`<div class="fcol" style="left:${X[c]}px;top:6px">${t}</div>`);
 for(const k of Object.keys(pos)){const b=box(k),m=M[k];
  let inner=`<b>${esc(m.label)}</b><small>${esc(sub[k])}</small>`;
  if(k==='teams')inner=`<b>${esc(m.label)} · ${done}/${teams.length} done</b>`+F.ecus.map(e=>`<div class="fe" data-e="${esc(e.ecu)}"><span class="en">${esc(e.ecu)}<i>${esc(e.stack)}</i></span>${e.teams.map(t=>`<span class="tc ${esc(t.phase)}${F.now&&F.now.includes('/'+t.team)?' live':''}" title="${esc(t.team)}: ${esc(PH[t.phase]||t.phase)}${t.cr?' · '+esc(t.cr):''}">${esc(t.team.replace(/^sw-(app-)?/,''))}</span>`).join('')}</div>`).join('')+(F.other_ecus.length?`<small style="margin-top:4px">+ ${F.other_ecus.length} other X-Verse ECUs without a team here</small>`:'');
  h+=`<div class="fn ${m.status}${k==='H1'||k==='H2'?' gate':''}" data-k="${k}" title="${esc(m.plain)}" style="left:${b.x}px;top:${b.y}px;width:${b.w}px;height:${b.h}px">${inner}</div>`}
 /* arrows */
 const ar=(d,c,lab,lx,ly)=>`<path d="${d}" style="stroke:${c?'var(--warn)':'var(--wire)'}" stroke-width="1.6" fill="none" ${c?'stroke-dasharray="6 4"':''} marker-end="url(#${c?'fo':'fa'})"/>`+(lab?`<text x="${lx}" y="${ly}" text-anchor="middle">${esc(lab)}</text>`:'');
 let sv=`<svg width="${W}" height="${H}"><defs><marker id="fa" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" style="fill:var(--wire)"/></marker><marker id="fo" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" style="fill:var(--warn)"/></marker></defs>`;
 const down=(a,b)=>{const A_=box(a),B=box(b),x=A_.x+CW/2;sv+=ar(`M${x},${A_.y+A_.h+2} V${B.y-2}`)};
 down('request','spec');down('spec','H1');down('arch','teams');['integ','system','live','evidence','H2','deploy'].reduce((a,b)=>(down(a,b),b));
 const h1=box('H1'),a=box('arch'),tm=box('teams'),ig=box('integ'),lv=box('live'),h2=box('H2'),sp=box('spec');
 sv+=ar(`M${h1.x+CW+2},${h1.y+NH/2} H${h1.x+CW+GX/2} V${a.y+NH/2} H${a.x-2}`);
 sv+=ar(`M${tm.x+CW+2},${tm.y+20} H${tm.x+CW+GX/2} V${ig.y+NH/2} H${ig.x-2}`);
 const yb=lv.y+NH/2,yt=Math.min(yb,tm.y+tm.h-16);sv+=ar(`M${lv.x-2},${yb} H${tm.x+CW+GX/2+12} V${yt} H${tm.x+CW+4}`,'#d29922');sv+=`<text x="${lv.x-GX/2-4}" y="${yb+18}" text-anchor="middle">ECU test FAIL</text><text x="${lv.x-GX/2-4}" y="${yb+31}" text-anchor="middle">→ team ×${F.loops.ecu_bench}</text>`;
 const yB=H-14,xg=h2.x-22;sv+=ar(`M${h2.x-2},${h2.y+NH/2} H${xg} V${yB} H8 V${sp.y+NH/2} H${sp.x-2}`,'#d29922',`returned at H2 → change request / problem report (${F.loops.changes} CR · ${F.loops.problems} PR so far)`,W/2-150,yB-5);
 sv+=ar(`M${a.x+CW-50},${a.y+NH+1} C${a.x+CW-50},${a.y+NH+20} ${a.x+CW+26},${a.y+NH+20} ${a.x+CW+26},${a.y+NH/2} S${a.x+CW+10},${a.y+8} ${a.x+CW+2},${a.y+10}`,'#d29922');sv+=`<text x="${a.x+CW-58}" y="${a.y+NH+17}" text-anchor="end">review RETURN</text>`;
 sv+='</svg>';
 const fx=$('fx');fx.style.width=W+'px';fx.style.height=H+'px';fx.innerHTML=sv+h;
 const go={request:'ov',spec:'pipe',H1:'pipe',arch:'arch',teams:'teams',integ:'pipe',system:'pipe',live:'pipe',evidence:'files',H2:'ov',deploy:'ov'};
 fx.querySelectorAll('.fn').forEach(n=>{n.tabIndex=0;n.setAttribute('role','button');n.onclick=()=>setTab(go[n.dataset.k]||'ov');n.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();n.click()}}});
 fx.querySelectorAll('.fe').forEach(n=>n.onclick=ev=>{ev.stopPropagation();aSel=n.dataset.e;setTab('arch');tfload()});
 $('fxleg').innerHTML='<span><i class="tc done">done</i></span><span><i class="tc tests">tests</i></span><span><i class="tc build">coding</i></span><span><i class="tc review">review</i></span><span><i class="tc">to do</i></span><span><i class="lgd" style="background:var(--ok-emph)"></i>done</span><span><i class="lgd" style="background:var(--run)"></i>now</span><span><i class="lgd" style="background:var(--warn)"></i>needs you</span><span><i class="lgd" style="border:1.5px dashed var(--teal)"></i>runs again (reopened)</span><span><svg width="26" height="8" aria-hidden="true"><path d="M1 4h24" style="stroke:var(--warn)" stroke-width="1.6" stroke-dasharray="6 4"/></svg>loop back</span>';
 const MA=['spec','H1','arch','teams','integ','system','live','evidence','H2','deploy'];
 $('fxall').innerHTML=(RUNS||[]).map(r=>{const me=r.id===cur;const st=me?MA.map(k=>M[k].status):MA.map(()=>'');
  return `<div class="fxr${me?' sel':''}" data-id="${esc(r.id)}"><span><b>${esc(r.req)}</b> · ${esc(r.feature)}</span><span>${me?`<span class="mb">${st.map((x,i)=>`<i class="${x}" title="${MA[i]}"></i>`).join('')}</span>`:`<span class="m">${esc(r.title||'')}</span>`}</span><span class="pill ${r.state==='baselined'?'done':/^H\d/.test(r.state)?'waiting':'active'}">${esc(r.state)} / ${esc(r.step)}</span></div>`}).join('')||'<span class="empty">No request yet. Start one in Claude with /nivi "what you want".</span>';
 $('fxall').querySelectorAll('.fxr').forEach(x=>{x.tabIndex=0;x.onkeydown=e=>{if(e.key==='Enter')x.click()}});$('fxall').querySelectorAll('.fxr').forEach(x=>x.onclick=()=>{if(x.dataset.id!==cur){$('sel').value=x.dataset.id;$('sel').onchange({target:$('sel')})}})}
async function kload(){if(!cur)return;K=await (await fetch('api/kanban?id='+encodeURIComponent(cur))).json();kAt=Date.now();if(kInc===null)kInc=K.current||'all';kb()}
function kb(){if(!K||K.error){$('kb').innerHTML='<span class="empty" style="padding:12px">'+esc(K&&K.error||'loading…')+'</span>';return}
 const incs=[...new Set(K.lanes.map(l=>l.inc))],IL={S0:'S0 App',S1:'S1 ECU',S2:'S2 Full simulation',out:'Deferred',company:'All ECUs (company flow)'};
 const PROG=['tests','code','review'];$('kinc').innerHTML=[['all','All'],['prog','▶ In progress ('+K.lanes.filter(l=>PROG.includes(l.col)||l.now).length+')']].concat(['company','S0','S1','S2','out'].filter(x=>incs.includes(x)).map(x=>[x,IL[x]+(x===K.current?' (now)':'')])).map(([k,l])=>`<button class="${kInc===k?'on':''}" data-ki="${k}">${esc(l)}</button>`).join('');
 document.querySelectorAll('[data-ki]').forEach(b=>b.onclick=()=>{kInc=b.dataset.ki;kb()});
 const teams=K.lanes.map(l=>l.key);const ts=$('kteam');if(ts.options.length!==teams.length+1){ts.innerHTML='<option value="">all teams</option>'+K.lanes.map(l=>`<option value="${esc(l.key)}">${esc(l.ecu)} · ${esc(l.team)}</option>`).join('');ts.value=kTeam}
 const q=kQ.toLowerCase();const lanes=K.lanes.filter(l=>(kInc==='all'||(kInc==='prog'?(PROG.includes(l.col)||l.now):l.inc===kInc))&&(!kTeam||l.key===kTeam)).map(l=>({...l,cards:l.cards.filter(c=>!q||c.id.toLowerCase().includes(q)||c.title.toLowerCase().includes(q)||c.parent.join(' ').toLowerCase().includes(q))})).filter(l=>!q||l.cards.length);
 const cols=K.cols.filter(([k])=>k!=='out'||lanes.some(l=>l.col==='out')).filter(([k])=>k!=='backlog'||lanes.some(l=>l.col==='backlog'));
 const cnt={};lanes.forEach(l=>cnt[l.col]=(cnt[l.col]||0)+l.cards.length);
 const A=K.activity;$('ksum').innerHTML=(A?`<div class="now" style="width:100%;flex-basis:100%;display:block"><b>● Now: ${esc(A.step||'')}</b> · ${esc(A.who)}${A.last?`<br><span class="m">last: ${esc(A.last)}</span>`:''}${A.note?`<br><span class="m">${esc(A.note)}</span>`:''}${tlist(A.tasks)}</div>`:`<div class="m" style="flex-basis:100%">Nothing is running right now.</div>`)+`<span><b>${lanes.reduce((a,l)=>a+l.cards.length,0)}</b> requirements in <b>${lanes.length}</b> team lanes</span>`+cols.map(([k,n])=>`<span>${esc(n)} <b>${cnt[k]||0}</b></span>`).join('');
 const box=$('kb');box.style.setProperty('--nc',cols.length);
 const pi=cols.map(([k])=>k).filter(k=>PROG.includes(k)),p0=cols.findIndex(([k])=>k===pi[0]);
 let h=pi.length?`<div class="kg" style="grid-column:${p0+2}/span ${pi.length}">▶ In progress · ${lanes.filter(l=>PROG.includes(l.col)).length} team(s) · ${lanes.filter(l=>PROG.includes(l.col)).reduce((a,l)=>a+l.cards.length,0)} req.</div>`+`<div class="kg0" style="grid-column:1/${p0+2}"></div>`+(p0+pi.length<cols.length?`<div class="kg0" style="grid-column:${p0+pi.length+2}/-1"></div>`:''):'';
 h+='<div class="kh">Team</div>'+cols.map(([k,n,d])=>`<div class="kh${PROG.includes(k)?' kp':''}">${esc(n)}<small>${esc(d)}</small></div>`).join('');
 if(!lanes.length)h+=`<div class="kl" style="grid-column:1/-1"><span class="m">no requirement matches</span></div>`;
 for(const l of lanes){h+=`<div class="kl${l.now?' now':''}">${l.now?`<span class="kn">● working now: ${esc(l.now)}</span>`:''}<b>${esc(l.team)}</b><span class="m">${esc(l.ecu)}</span><br><span class="ic2">${esc(IL[l.inc]||l.inc)}</span> <span class="m">${esc(l.phase)}${l.review?' · review r'+l.review:''} · ${l.cards.length} req.</span></div>`;
  for(const [k] of cols){if(k!==l.col){h+=`<div class="kc${PROG.includes(k)?' kp':''}"></div>`;continue}
   const all=kOpen.has(l.key)||q,cs=all?l.cards:l.cards.slice(0,8);
   h+=`<div class="kc on${PROG.includes(k)?' kp':''}">${cs.map(c=>`<div class="kd ${l.col}" data-tf="${esc(l.trs||'')}" title="${esc((c.res_tests||[]).join('\n')||c.status||'')}">${c.res?`<span class="rs ${c.res}">${({pass:'✓ tests pass',fail:'✗ test fails',partial:'◐ some not run',unknown:'○ not run'})[c.res]}${c.res_target&&c.res!=='unknown'?'*':''}</span>`:''}<span class="i">${esc(c.id)}</span><div class="t">${esc(c.title)}</div><div class="u">${c.parent.length?'↑ '+c.parent.map(esc).join(', '):c.kind==='SYS'?'system requirement · SWRs not written yet':''}${c.test?' · '+esc(c.test):''}</div>${c.sys_ev.length?`<div class="ev">${c.sys_ev.slice(0,3).map(e=>{const v=e.split(' ')[1];return `<span class="${v}">${esc(e.replace(' runtime',' needs CARLA'))}</span>`}).join('')}</div>`:''}</div>`).join('')}${l.cards.length>8&&!q?`<button class="kmore" data-ko="${esc(l.key)}">${all?'show fewer':'+ '+(l.cards.length-8)+' more'}</button>`:''}</div>`}}
 box.innerHTML=h;
 box.querySelectorAll('[data-ko]').forEach(b=>b.onclick=()=>{const k=b.dataset.ko;kOpen.has(k)?kOpen.delete(k):kOpen.add(k);kb()});
 box.querySelectorAll('[data-tf]').forEach(c=>c.onclick=()=>{if(c.dataset.tf)view(c.dataset.tf)});}
$('kteam').onchange=e=>{kTeam=e.target.value;kb()};$('kq').oninput=e=>{kQ=e.target.value;kb()};
let MS=null,mSel={flow:null,autonomy:null};
async function mload(){if(!cur)return;MS=await (await fetch('api/settings?id='+encodeURIComponent(cur))).json();mSel={...(MS.effective||MS.defaults)};mrender()}
function mrender(){if(!MS)return;const sc=$('mscope');const v=sc.value||cur;
 sc.innerHTML=(MS.req?`<option value="${esc(cur)}">this request (${esc(MS.req)})</option>`:'')+'<option value="default">factory default (new requests)</option>';sc.value=v==='default'?'default':cur;
 const base=sc.value==='default'?MS.defaults:mSel;
 document.querySelectorAll('.mc').forEach(c=>{const k=c.dataset.k,val=c.dataset.v;const on=(sc.value==='default'?(mSel._d||MS.defaults)[k]:mSel[k])===val;c.classList.toggle('on',on);c.querySelector('input').checked=on;
  const dis=k==='flow'&&sc.value!=='default'&&MS.flow_locked&&val!==MS.effective.flow;c.classList.toggle('dis',dis);c.title=dis?'fixed: the software design (step 5) already started for this request':''});
 const ec=Object.entries(MS.ecus||{});$('mecus').className=ec.length?'inc':'empty';$('mecus').innerHTML=ec.length?ec.map(([e,k])=>`<span class="${k==='new'?'waiting':k==='modified'?'active':'done'}">${esc(e)} · ${esc(k)}</span>`).join('')+(MS.set_by?` <span class="m" style="border:0;background:none">set by ${esc(MS.set_by)}</span>`:''):'not asked yet (the interview asks it in round 1)';
 const ad=MS.auto_decisions||[];$('mauto').className=ad.length?'':'empty';$('mauto').innerHTML=ad.length?'<table>'+ad.slice().reverse().map(a=>`<tr><td class="m">${esc(a.at.slice(5,16).replace('T',' '))}</td><td><b>${esc(a.node)}</b></td><td>${esc(a.choice)}</td></tr>`).join('')+'</table>':'none (human in the loop, or nothing to decide yet)'}
document.querySelectorAll('.mc').forEach(c=>c.onclick=e=>{e.preventDefault();if(c.classList.contains('dis'))return;const k=c.dataset.k;
 if($('mscope').value==='default'){mSel._d={...(mSel._d||MS.defaults),[k]:c.dataset.v}}else mSel[k]=c.dataset.v;mrender()});
$('mscope').onchange=()=>mrender();
$('msave').onclick=async()=>{const sc=$('mscope').value;const v=sc==='default'?(mSel._d||MS.defaults):mSel;
 const r=await fetch('api/settings',{method:'POST',headers:{'Content-Type':'application/json','X-NIVI-Board':'1'},body:JSON.stringify({scope:sc,flow:v.flow,autonomy:v.autonomy})});
 $('mmsg').textContent=(r.ok?'✓ ':'✗ ')+await r.text();mload()};
/* ── request header, stepper, KPIs ── */
let TM=null,tmAt=0,lastOk=0,lastErr=false;
async function tload(){if(!cur)return;tmAt=Date.now();try{const t=await (await fetch('api/tokens?id='+encodeURIComponent(cur))).json();TM=t&&!t.error?t:TM}catch(_){}}
function cmdOf(h){const m=String(h||'').match(/\/nivi\s.*$/);return m?m[0]:''}
function cmdBox(c){return c?`<div class="cmd"><code>${esc(c)}</code><button type="button" data-copy="${esc(c)}" aria-label="Copy command">${ic('copy')}<span>Copy</span></button></div>`:''}
async function copyTxt(t,btn){let ok=false;try{await navigator.clipboard.writeText(t);ok=true}catch(_){try{const a=document.createElement('textarea');a.value=t;a.style.position='fixed';a.style.opacity='0';document.body.appendChild(a);a.select();ok=document.execCommand('copy');a.remove()}catch(_){}}
 if(btn){btn.classList.toggle('ok',ok);btn.querySelector('span').textContent=ok?'Copied':'Copy failed';setTimeout(()=>{btn.classList.remove('ok');const s=btn.querySelector('span');if(s)s.textContent='Copy'},1600)}}
document.addEventListener('click',e=>{const b=e.target.closest('[data-copy]');if(b)copyTxt(b.dataset.copy,b)});
function liveState(){const d=D;if(!d)return['','Connecting…'];if(lastErr)return['err','Connection lost'];if(d.running){const hb=d.heartbeat;if(hb&&(hb.stalled_checks>=2||hb.age>180))return['err',hb.stalled_checks>=2?'Phase B not responding (watchdog)':'Phase B heartbeat missing'];const n=(d.team_questions||[]).filter(q=>!q.decided&&!q.sent).length;return n?['wait',`Running · ${n} question${n>1?'s':''} for you`]:['on','Running']}if(d.conductor)return['on','Conductor at work · '+(d.conductor.short||d.conductor.what||'')];if(d.pending)return['wait','Waiting for you'];if(d.error)return['err','Error'];
 if(TM&&TM.idle_s!=null&&TM.idle_s<120)return['on',d.run.phaseb?'Active':'Active in Claude chat'];return['','Idle']}
function liveTick(){const [c,t]=liveState();$('live').className='live '+c;$('livet').textContent=t;$('lupd').textContent=lastOk?'· updated '+ago(lastOk/1000)+' ago':''}
setInterval(liveTick,1000);
function hdr(){const d=D,r=d.run,O=d.overview,H=O.head||{};
 $('crumb').innerHTML=`${ic('branch')}<span>${esc((r.home||'').split('/').pop())}</span><span aria-hidden="true">/</span><b>${esc(r.req)}</b>${r.uc?`<span aria-hidden="true">·</span><span>${esc(r.uc)}</span>`:''}<span aria-hidden="true">·</span><span class="mono">${esc(r.feature)}</span>`;
 $('rtitle').textContent=r.title||r.feature;document.title=`${r.req} · ${r.feature} — NIVI Factory`;
 const sk=d.error?'error':d.pending||H.kind==='you'?'waiting':d.running?'active':H.kind==='done'?'done':H.kind==='work'?'active':'todo';
 $('metai').innerHTML=`<span class="pill ${sk}">${sic(sk)}${esc(r.state)} / ${esc(r.step)}</span><span class="pill">${r.phaseb?'Phase B · build':'Phase A · specify'}</span><span class="mi2">${ic('cpu')}${d.visits||0} LLM sessions</span>`;
 const TQ=(d.team_questions||[]).filter(q=>!q.decided&&!q.sent);
 const kind=d.error?'error':d.pending||H.kind==='you'||TQ.length?'you':H.kind==='done'?'done':H.kind==='work'?'work':'idle';
 let cmd=cmdOf(H.how);if(!cmd&&(d.pending||(!r.phaseb&&!d.running&&kind!=='done')))cmd='/nivi resume '+r.req;
 const T={you:['person','What needs you'],work:['dot','No action needed · the factory is working'],done:['check','Finished'],idle:['info','Paused'],error:['alert','The run stopped with an error']}[kind];
 let body='';
 if(d.pending)body=`<div class="cx"><b>${esc(d.pending.node||'')}</b> · ${esc(d.pending.question||'')}</div>${(d.pending.options||[]).length?`<div class="opts">${d.pending.options.map(o=>'<code>'+esc(o)+'</code>').join('')}</div>`:''}`;
 else if(TQ.length&&!d.error){body=`<div class="cx"><b>${TQ.length} team question${TQ.length>1?'s':''} for you</b> · ${TQ.map(q=>esc(q.pkg)).join(', ')}. Answer below in <b>Questions from the teams</b> (Overview); the other teams keep working meanwhile.</div>`;cmd=''}
 else if(d.error)body=`<div class="cx err">${esc(d.error.at||'')}\n${esc(d.error.message||'')}</div>`;
 else body=`<div class="cx"><b>${esc(H.title||'')}</b>${H.text?' · '+esc(H.text):''}</div>${H.options&&H.options.length?`<div class="opts">${H.options.map(o=>'<code>'+esc(o)+'</code>').join('')}</div>`:''}${H.delivery?`<div class="cx" style="font-size:12px">${esc(H.delivery)}</div>`:''}`;
 const lab=kind==='you'||d.pending?'Answer in Claude':kind==='done'?'':'Continue in Claude';
 $('callout').className='callout '+kind;$('callout').innerHTML=`<div class="ct">${ic(T[0])}<span>${T[1]}</span></div>${body}${cmd?`<div class="cx" style="font-size:12px;margin-top:2px">${lab}</div>${cmdBox(cmd)}`:''}`;
 $('c-agents').hidden=!d.sessions.length;const nr=d.sessions.filter(x=>x.status==='running').length;$('c-agents').textContent=nr?nr+' live':d.sessions.length;$('c-agents').className='cnt'+(nr?' run':'')}
function stepper(){const O=D.overview;
 $('stepper').innerHTML=O.stages.map(x=>`<li class="${x.status}${selSt===x.id?' sel':''}" data-sx="${esc(x.id)}" tabindex="0" title="${esc(x.plain)}" aria-label="Step ${x.n}: ${esc(x.title)} · ${esc(ST[x.status]||x.status)}"><div class="sc2">${x.status==='done'?ic('check'):x.status==='waiting'||(x.human&&x.status==='todo')?ic('person'):x.status==='partial'?ic('half'):x.n}</div><div class="sl">${esc(x.title)}</div><div class="ss">${esc(ST[x.status]||x.status)}</div></li>`).join('');
 $('stepper').querySelectorAll('li').forEach(li=>{li.onclick=()=>{selSt=li.dataset.sx;setTab('ov');ovw();stepper();const n=$('st-'+selSt);if(n)n.scrollIntoView({block:'center',behavior:'smooth'})};li.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();li.click()}}})}
function kpis(){const O=D.overview,T=TM;const kp=(l,v,s,x)=>`<div class="kpi${x&&x.cls?' '+x.cls:''}"><div class="kl2">${l}</div><b title="${esc(String(v))}">${v}</b>${s?`<div class="ks" title="${esc(s.replace(/<[^>]*>/g,''))}">${s}</div>`:''}${x&&x.bar!=null?`<div class="pb" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(Math.min(100,x.bar))}"><i class="${x.bar>100?'over':x.bar>85?'hi':''}" style="width:${Math.min(100,x.bar).toFixed(0)}%"></i></div>`:''}</div>`;
 const frac=v=>{const m=String(v).match(/^(\d+)\s*\/\s*(\d+)$/);return m&&+m[2]?100*m[1]/m[2]:null};
 let h=O.kpi.filter(([l])=>l!=='tokens used').map(([l,v])=>{const f=frac(v);return kp(esc(l.charAt(0).toUpperCase()+l.slice(1)),esc(v),'',{bar:f})}).join('');
 const tu=(O.kpi.find(([l])=>l==='tokens used')||[])[1];
 if(T&&T.total){const t=T.total,B=T.budget||0,r1=T.rate['60s'],r5=T.rate['300s'],f=T.forecast||{},live=T.idle_s!=null&&T.idle_s<120;
  h+=kp('Tokens spent',MT(t.all.context),`A ${MT(t.A.context)} · B ${MT(t.B.context)}${B?' / '+(B/1e6).toFixed(0)+' M':''}`,{cls:'tok',bar:B?100*t.B.context/B:null});
  h+=kp('Rate now',`${KT(r1.context)} <small>tok/s</small>`,live?`5 min avg ${KT(r5.context)} tok/s`:`idle for ${ago(Date.now()/1000-T.idle_s)}`,{cls:'tok'});
  h+=kp('Forecast Phase B',f.phase_b_context?MT(f.phase_b_context):'–',f.phase_b_context?(f.remaining!=null?'remaining '+MT(f.remaining):'')+(B&&f.phase_b_context>B?' · <span class="r">over budget</span>':''):'needs the planned packages (step 5)',{cls:'tok'})}
 else if(tu)h+=kp('Tokens used',esc(tu),'token meter loading…',{cls:'tok'});
 $('kpi').innerHTML=h}
/* ── files tab: every work product, grouped by V-model level ── */
let fQ='';
function filesView(){const L=D.vmodel.levels,seen=new Set(),groups=[];
 for(const [id,v] of Object.entries(L)){const fs=(v.files||[]).filter(f=>!seen.has(f.path));fs.forEach(f=>seen.add(f.path));if(fs.length)groups.push([id+' '+v.name,v.status,fs])}
 const st=[];for(const x of D.overview.stages)for(const f of x.files||[])if(!seen.has(f.path)){seen.add(f.path);st.push(f)}if(st.length)groups.push(['Other work products','',st]);
 const V=D.overview.deliv;if(V&&V.readme&&!seen.has(V.readme))groups.push(['Delivery','done',[{path:V.readme}]]);
 const n=seen.size;$('c-files').hidden=!n;$('c-files').textContent=n;
 const q=fQ.toLowerCase();let shown=0;
 const rows=groups.map(([g,s,fs])=>{const ff=fs.filter(f=>!q||f.path.toLowerCase().includes(q));shown+=ff.length;return ff.length?`<tr class="grp"><td colspan="3">${esc(g)} <span>· ${ff.length} file${ff.length===1?'':'s'}</span></td></tr>`+ff.map(f=>`<tr><td><a href="#" data-f="${esc(f.path)}" class="mono">${esc(f.path)}</a></td><td>${f.verdict?`<span class="vd ${f.verdict}" style="margin:0">${f.verdict}</span>`:''}</td><td class="n m">${f.kb!=null?f.kb+' KB':''}</td></tr>`).join(''):''}).join('');
 $('fcount').textContent=n?(q?shown+' of '+n:n)+' files':'';
 $('files').innerHTML=rows?`<div style="border:1px solid var(--border-muted);border-radius:8px;overflow:hidden"><table class="ftab"><tr><th>Path</th><th>Verdict</th><th class="n">Size</th></tr>${rows}</table></div>`:(n?'<span class="empty">No file matches the filter.</span>':'<span class="empty">No work product yet. The UC, reviews, plans and test reports appear here as the factory writes them (from step 2 on). Click one to read it, with Markdown and Mermaid rendered.</span>');
 $('files').querySelectorAll('[data-f]').forEach(a=>a.onclick=e=>{e.preventDefault();view(a.dataset.f)})}
$('fq').oninput=e=>{fQ=e.target.value;filesView()};
/* ── v0.23.5 step task breakdown (Now box) ── */
const TI={done:['✓','ok'],red:['✕','bad'],running:['','run'],waiting:['!','warn'],todo:['','mute']};
const dur=s=>s==null?'':s<60?s+' s':s<3600?Math.floor(s/60)+' min '+String(s%60).padStart(2,'0')+' s':Math.floor(s/3600)+' h '+String(Math.floor(s%3600/60)).padStart(2,'0')+' min';
function tlist(T){if(!T||!T.length)return'';const n=T.filter(t=>t.status==='done').length,pc=Math.round(100*n/T.length);
 return `<div class="sk"><div class="sk-h">Tasks in this step <span class="sk-c">${n} of ${T.length} done</span><span class="sk-bar"><i style="width:${pc}%"></i></span></div>`
 +T.map(t=>{const c=TI[t.status]||['·',''],o=t.repo&&SKO.has(t.repo);return `<div class="sk-r ${c[1]} ${t.repo?'sk-x':''} ${o?'sk-o':''}" ${t.repo?`data-skrepo="${esc(t.repo)}" role="button" tabindex="0" aria-expanded="${o}" title="Show what this task did (log, transcript or report)"`:''}><span class="sk-i">${c[0]}</span><span class="sk-n">${t.repo?`<span class="sk-cv">${o?'▾':'▸'}</span>`:''}${esc(t.name)}</span><span class="sk-d" title="${esc(t.detail||'')}">${esc(t.detail||'')}</span><span class="sk-t">${t.status==='running'?'running · ':''}${dur(t.secs)}</span></div>${o?`<div class="sk-log" data-sklog="${esc(t.repo)}">${sklogHtml(t.repo)}</div>`:''}`}).join('')+'</div>'}
const SKO=new Set(),SKL={};
function sklogHtml(r){const L=SKL[r];if(!L)return '<div class="sk-lh">Loading the log…</div>';if(L.error)return `<div class="sk-lh">${esc(L.error)}</div>`;
 return `<div class="sk-lh"><b>${esc(L.repo||r)}</b>${L.source?' · '+esc(L.source):''}${L.current?` · test now: <code>${esc(L.current.replace(/\/$/,'').replace(/(.{30})\d+$/,'$1…'))}</code>`:''}${L.note?`<br>${esc(L.note)}`:''}</div>${L.lines&&L.lines.length?`<pre class="sk-pre">${L.lines.map(x=>{const e=esc(x);return /ERROR|FAILED|Error|error:|Traceback|RED/.test(x)?`<span class="sk-err">${e}</span>`:e}).join('\n')}</pre>`:''}`}
async function skfetch(r){try{SKL[r]=await (await fetch(`/api/tasklog?id=${encodeURIComponent(cur)}&repo=${encodeURIComponent(r)}`)).json()}catch(e){SKL[r]={error:'log not reachable'}}
 document.querySelectorAll(`[data-sklog="${CSS.escape(r)}"]`).forEach(x=>{const p=x.querySelector('.sk-pre'),bottom=!p||p.scrollTop+p.clientHeight>=p.scrollHeight-8;x.innerHTML=sklogHtml(r);const q=x.querySelector('.sk-pre');if(q&&bottom)q.scrollTop=q.scrollHeight})}
document.addEventListener('click',e=>{const row=e.target.closest('[data-skrepo]');if(!row)return;const r=row.dataset.skrepo;if(SKO.has(r))SKO.delete(r);else{SKO.add(r);skfetch(r)}render();if(row.closest('#fxban')&&typeof FX!=='undefined'&&FX)fxdraw()});
document.addEventListener('keydown',e=>{if((e.key==='Enter'||e.key===' ')&&e.target.matches&&e.target.matches('[data-skrepo]')){e.preventDefault();e.target.click()}});
setInterval(()=>{if(!document.hidden)SKO.forEach(r=>skfetch(r))},3000);
new MutationObserver(()=>document.querySelectorAll('.sk-pre:not([data-sc])').forEach(p=>{p.dataset.sc=1;p.scrollTop=p.scrollHeight})).observe(document.body,{childList:true,subtree:true});
/* ── activity tab ── */
let evF='all',evQ='';
const evCls=l=>/PASS|-> (done|GO|APPROVE)|green|red as expected/.test(l)?'g':/WATCHDOG|FAIL|ERROR|RED|-> (RETURN|REJECT|error|blocked)/.test(l)?'r':/HUMAN|TEAM QUESTION|usage limit|-> continue/.test(l)?'y':/ LLM \d+ \S+ \(/.test(l)?'b':/== /.test(l)?'m':'';
function activity(){const d=D,EF=[['all','All'],['r','Problems'],['y','Needs you'],['b','Agent sessions'],['g','Passed']];
 $('evf').innerHTML=EF.map(([k,l])=>`<button type="button" class="${evF===k?'on':''}" data-ef="${k}">${l}</button>`).join('');
 $('evf').querySelectorAll('[data-ef]').forEach(b=>b.onclick=()=>{evF=b.dataset.ef;activity()});
 const q=evQ.toLowerCase(),L=d.events.filter(l=>(evF==='all'||evCls(l)===evF)&&(!q||l.toLowerCase().includes(q)));
 const ev=$('ev');const atEnd=ev.scrollTop+ev.clientHeight>=ev.scrollHeight-20;
 ev.innerHTML=L.length?L.map(l=>{const m=l.match(/^(\S+?)T(\d\d:\d\d:\d\d)\S*\s(.*)$/s);return `<div class="${evCls(l)}">${m?`<span class="ts" title="${esc(m[1])}">${esc(m[2])}</span>${esc(m[3])}`:esc(l)}</div>`}).join(''):`<div class="m" style="padding:16px;text-align:center;font-family:var(--sans)">${d.events.length?'No event matches the filter.':'No events yet. The Phase B run (after H1) writes its steps, agent sessions, test results and human nodes here.'}</div>`;
 if(atEnd)ev.scrollTop=ev.scrollHeight}
$('evq').oninput=e=>{evQ=e.target.value;activity()};
/* ── costs + pipeline details ── */
function costs(){const d=D;
 $('tmeter').innerHTML=TM&&TM.total?tmline(TM,0):'<span class="empty">No token data yet. The meter counts Phase A from the request\'s creation and Phase B from its agent sessions.</span>';
 const sc=d.stepcost||[];const smx=Math.max(1,...sc.map(x=>x.context));
 $('scost').innerHTML=sc.length?`<div style="overflow:auto"><table><tr><th>Step</th><th class="n">Sessions</th><th class="n">Context</th><th class="n">USD</th><th class="n">LLM</th><th class="n">Wall</th><th class="n">Found</th><th class="n">Passed</th></tr>${sc.map(x=>`<tr><td class="mono">${esc(x.step)}<div class="bar" style="width:${(x.context/smx*100).toFixed(0)}%"></div></td><td class="n">${x.sessions}</td><td class="n">${(x.context/1e6).toFixed(1)} M</td><td class="n">${x.usd.toFixed(0)}</td><td class="n">${(x.llm_s/60).toFixed(0)} min</td><td class="n">${(x.wall_s/3600).toFixed(1)} h</td><td class="n">${x.found?`<span class="r">${x.found}</span>`:0}</td><td class="n">${x.passed}</td></tr>`).join('')}<tr><td><b>Total</b></td><td class="n">${sc.reduce((a,x)=>a+x.sessions,0)}</td><td class="n"><b>${(sc.reduce((a,x)=>a+x.context,0)/1e6).toFixed(1)} M</b></td><td class="n"><b>${sc.reduce((a,x)=>a+x.usd,0).toFixed(0)}</b></td><td class="n">${(sc.reduce((a,x)=>a+x.llm_s,0)/60).toFixed(0)} min</td><td class="n">${(sc.reduce((a,x)=>a+x.wall_s,0)/3600).toFixed(1)} h</td><td class="n">${sc.reduce((a,x)=>a+x.found,0)}</td><td class="n">${sc.reduce((a,x)=>a+x.passed,0)}</td></tr></table></div>`:'<span class="empty">No Phase B step yet. Each step\'s tokens, cost, time and findings appear here once the build starts (after H1).</span>';
 const t=Object.entries(d.tokens);const mx=Math.max(1,...t.map(([,v])=>v.context));
 $('tok').innerHTML=t.length?`<div style="overflow:auto"><table><tr><th>Role</th><th class="n">Sessions</th><th class="n">Turns</th><th class="n">Context</th></tr>${t.sort((a,b)=>b[1].context-a[1].context).map(([k,v])=>`<tr><td class="mono">${esc(k)}<div class="bar" style="width:${(v.context/mx*100).toFixed(0)}%"></div></td><td class="n">${v.sessions}</td><td class="n">${v.turns}</td><td class="n">${(v.context/1e6).toFixed(2)} M</td></tr>`).join('')}<tr><td><b>Total</b></td><td class="n">${t.reduce((a,[,v])=>a+v.sessions,0)}</td><td class="n">${t.reduce((a,[,v])=>a+v.turns,0)}</td><td class="n"><b>${(t.reduce((a,[,v])=>a+v.context,0)/1e6).toFixed(2)} M</b></td></tr></table></div>`:'<span class="empty">No Phase B agent session yet. Tokens per role (builder, test writer, reviewer…) appear once the crews run.</span>'}
function techView(){const d=D;
 $('pipe').innerHTML=d.steps.map(s=>{const lv=PBV[s.id]||[];return `<div class="step ${s.status} ${lv.length?'pbv':''}" data-pbv="${lv.join(' ')}" title="${PBN[s.id]?esc(PBN[s.id][1])+'\n\n':''}${lv.length?'V-model: '+lv.join(', ')+' (hover to see them in the V-model, click to open)':'factory step, no V-model level'}">${esc(s.label)}<small>${esc(s.id)}</small><span class="vchips">${lv.length?lv.map(l=>`<span class="vchip">${l}${PBN[s.id]?' ref':''}</span>`).join(''):'<span class="vchip none">factory</span>'}</span>${PBN[s.id]?`<span class="pbn">${esc(PBN[s.id][0])}</span>`:''}</div>`}).join('');
 document.querySelectorAll('#pipe .pbv').forEach(b=>{const ls=b.dataset.pbv.split(' ');b.onmouseenter=()=>vhl(ls,true);b.onmouseleave=()=>vhl(ls,false);b.onclick=()=>{selLv=ls[0];filt='level';render();document.querySelector(`.lv[data-lv="${ls[0]}"]`)?.scrollIntoView({behavior:'smooth',block:'center'})}});
 $('now').innerHTML=d.current?`<div class="now"><div class="dot"></div><div><b>${esc(d.current.role)}</b> (${esc(d.current.tier)}) working ${esc(ago(d.current.since))}<br><span class="m" style="font-size:12px">${esc(d.current.package||'')} · attempt ${esc(d.current.attempt)} · session ${esc(d.current.n)}</span></div></div>`:'';
 $('wait').innerHTML=d.pending?`<div class="wait"><b>Waiting for you (${esc(d.pending.node)})</b><br>${esc(d.pending.question)}<br><br>Options: ${d.pending.options.map(o=>'<code>'+esc(o)+'</code>').join(' · ')}<br><span class="m">Answer in Claude: <code>/nivi resume ${esc(d.run.req)}</code></span></div>`:'';
 $('err').innerHTML=d.error?`<div class="err"><b>Error</b> ${esc(d.error.at)}\n${esc(d.error.message)}</div>`:'';
 const ph=p=>d.crew.indexOf(p.phase);
 $('pkgs').innerHTML=d.packages.length?d.packages.map(p=>`<div class="pkg"><div class="k">${esc(p.key)} · builder ${esc(p.tier||'-')} attempt ${esc(p.attempt||0)} · review round ${esc(p.review||0)}</div><div class="crew">${d.crew.map((c,i)=>`<span class="${i<ph(p)||p.phase==='done'?'done':i===ph(p)?(d.running?'active':''):''}">${esc(d.crew_name[c]||c)}</span>`).join('')}</div></div>`).join(''):'<span class="empty">No package yet. Crews start in step 6, after the software design.</span>';
 const rr=[];for(const k of ['integration','system'])for(const x of (d.runs[k]||[]))rr.push(`<span class="pill ${x.pass?'done':'error'}">${sic(x.pass?'done':'error')}${k} ${esc(x.run)} ${x.pass?'PASS':'FAIL'}</span>`);
 const np=rr.filter(x=>x.includes('PASS</span>')).length;$('runs').innerHTML=rr.length?`<div class="rsum"><span class="pill">${rr.length} runs</span><span class="pill done">${np} PASS</span><span class="pill ${rr.length-np?'error':''}">${rr.length-np} FAIL</span></div>`+rr.slice().reverse().join('')+(d.demo?`<div class="m" style="margin-top:8px;font-size:12px">demo bundle: ${esc(d.demo)}</div>`:''):'<span class="empty">No test run yet. Integration (step 7) and system runs (step 8) appear here with PASS / FAIL.</span>'}
const TQSEL={};
const TQDRAFT={};
function tqCard(q){const sent=q.sent||TQSEL[q.node],A=q.advice,base0=(q.options||[]).find(o=>!/^(Accept|Stop)/.test(o))||(q.options||[])[0]||'';
 const adv=A?(A.error?`<div class="adv m">${esc(A.error)}</div>`:`<div class="adv"><b>Why the team is stuck</b>${A.cause?` · <span class="m">${esc(A.cause)}</span>`:''}<div class="dg">${esc(A.diagnosis||'')}</div>${A.conductor_fix?`<div class="cf"><b>Needs a factory fix (Claude in the terminal):</b> ${esc(A.conductor_fix)}</div>`:''}
  ${(A.suggestions||[]).length?`<div class="sg">${A.suggestions.map((x,i)=>`<button type="button" class="${x.label===A.recommended?'rec':''}" data-tqn="${esc(q.node)}" data-tqo="${esc(x.base)}" data-tqs="${i}" ${sent?'disabled':''}><b>${esc(x.label)}</b>${x.label===A.recommended?' · recommended':''}<small>${esc(x.instruction)}</small>${x.why?`<small><i>${esc(x.why)}</i></small>`:''}</button>`).join('')}</div>`:''}</div>`)
  :`<div class="adv m">Claude is looking into why the team is stuck (about 1–2 min)…</div>`;
 const own=sent?'':`<details class="own"${TQDRAFT[q.node]?' open':''}><summary style="cursor:pointer">Write your own answer</summary><textarea data-tqd="${esc(q.node)}" placeholder="What should the team do? (given to the team as your decision and saved in its folder)">${esc(TQDRAFT[q.node]||'')}</textarea><div class="row">then <select data-tqb="${esc(q.node)}">${(q.options||[]).filter(o=>!/^Stop/.test(o)).map(o=>`<option${o===base0?' selected':''}>${esc(o)}</option>`).join('')}</select><button type="button" data-tqown="${esc(q.node)}">Send my answer</button></div>${q.effects?`<div class="m" style="font-size:12px;margin-top:6px">Your text goes only to the role your chosen option runs:<ul style="margin:4px 0 0 18px;padding:0">${(q.options||[]).filter(o=>!/^Stop/.test(o)&&q.effects[o]).map(o=>`<li><b>${esc(o)}</b>: ${esc(q.effects[o])}</li>`).join('')}</ul></div>`:''}</details>`;
 return `<div class="tq${sent?'':' open'}"><h3><span class="tg">${sent?'answer sent':'needs you'}</span>${esc(q.pkg||q.node)}<span class="m" style="font-weight:400;font-size:12px">asked ${esc((q.at||'').slice(11,16))}</span></h3><div class="qx">${esc((q.question||'').replace(/^[^:]+: /,''))}</div>${q.context?`<details><summary class="m" style="font-size:12px;cursor:pointer">details</summary><div class="ctx">${esc(q.context)}</div></details>`:''}${adv}<div class="ob"><span class="m" style="font-size:12px;align-self:center">or the plain options:</span>${(q.options||[]).map(o=>`<button type="button" data-tqn="${esc(q.node)}" data-tqo="${esc(o)}" title="${esc((q.effects||{})[o]||'')}" ${sent?'disabled':''}>${esc(o)}</button>`).join('')}</div>${own}${sent?`<div class="dn">Sent: <b>${esc(sent)}</b>${q.live?' · Phase B picks it up within 10 s':' · Phase B is not running: it applies when Phase B starts again'}</div>`:''}</div>`}
function tqRender(){const Q=(D&&D.team_questions)||[],box=$('tqp');if(!box)return;const open=Q.filter(q=>!q.decided);
 const recent=Q.filter(q=>q.decided).slice(-3);box.hidden=!open.length&&!recent.length;if(box.hidden)return;
 if(box.contains(document.activeElement)&&document.activeElement.tagName==='TEXTAREA')return;   // never redraw under the PO's typing
 $('tq').innerHTML=open.map(tqCard).join('')+(recent.length?`<div class="m" style="font-size:12px;margin-top:6px">Answered: ${recent.map(q=>`${esc(q.pkg)} → <b>${esc(q.label||q.decided)}</b> (${esc((q.decided_at||'').slice(11,16))})`).join(' · ')}</div>`:'')}
async function tqSend(n,o,ins,label){const r=await fetch('api/answer',{method:'POST',headers:{'Content-Type':'application/json','X-NIVI-Board':'1'},body:JSON.stringify({id:cur,node:n,choice:o,instruction:ins||'',label:label||''})});
 const t=await r.text();if(r.ok){TQSEL[n]=label||o;delete TQDRAFT[n];tqRender()}else alert('Not sent: '+t)}
document.addEventListener('input',e=>{const t=e.target.closest&&e.target.closest('[data-tqd]');if(t)TQDRAFT[t.dataset.tqd]=t.value});
document.addEventListener('click',async e=>{const own=e.target.closest('[data-tqown]');if(own){const n=own.dataset.tqown,txt=(TQDRAFT[n]||'').trim(),b=document.querySelector(`[data-tqb="${CSS.escape(n)}"]`).value;
  if(!txt){alert('Write what the team should do first.');return}
  if(confirm(`Your answer for ${n.replace(/^crew:/,'')}:\n\n${txt}\n\nApplied as: ${b}\n\nSend it to Phase B?`))tqSend(n,b,txt,'Your answer');return}
 const b=e.target.closest('[data-tqn]');if(!b)return;const n=b.dataset.tqn,o=b.dataset.tqo;const Q=((D&&D.team_questions)||[]).find(q=>q.node===n);
 const S=b.dataset.tqs!=null&&Q&&Q.advice?Q.advice.suggestions[+b.dataset.tqs]:null;
 if(!confirm(S?`Answer for ${n.replace(/^crew:/,'')}: ${S.label}\n\n${S.instruction}\n\nApplied as: ${o}\n\nSend it to Phase B?`:`Answer for ${n.replace(/^crew:/,'')}:\n\n${o}\n\nSend this to Phase B?`))return;
 tqSend(n,o,S?S.instruction:'',S?S.label:'')});
async function render(){tqRender();hdr();stepper();kpis();ovw();stg();vm();shells();techView();filesView();activity();costs();if(tab==='settings'&&!MS)mload();if(tab==='teams'&&Date.now()-kAt>8000)kload();if(tab==='arch'&&Date.now()-aAt>5000)aload();else if(tab==='arch'&&A)apipe();if(tab==='ov'&&Date.now()-fxAt>4000)fxload();}
async function tick(){if(!cur)return;let d;try{d=await (await fetch('api/run?id='+encodeURIComponent(cur))).json();lastErr=false;lastOk=Date.now()}catch(_){lastErr=true;liveTick();return}if(d.error&&!d.run)return;D=d;
 if(Date.now()-tmAt>5000)await tload();
 const vis=new Set(shown().slice(0,showAll?999:12).filter(x=>x.status==='running'||open_.has(x.key)).map(x=>x.key));
 await Promise.all([...vis].filter(k=>{const x=d.sessions.find(s=>s.key===k);return x&&(x.status==='running'||!cache[k])}).map(load));
 render();liveTick()}
setTab(tab);
list().then(()=>{if(tab==='ov')fxload();if(tab==='arch')aload();tick()}).catch(()=>{lastErr=true;liveTick()});setInterval(tick,2500);setInterval(()=>list().catch(()=>{}),10000);
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        u = urlparse(self.path)
        org = self.headers.get("Origin")
        ok_org = org in (None, f"http://127.0.0.1:{PORT[0]}", f"http://localhost:{PORT[0]}")
        n = int(self.headers.get("Content-Length") or 0)
        if u.path not in ("/api/settings", "/api/answer") or self.headers.get("X-NIVI-Board") != "1" or not ok_org or n > 8000:
            return self.send(403, "forbidden", "text/plain")
        if u.path == "/api/answer":
            code, msg = save_answer(self.rfile.read(n).decode(errors="replace"))
            return self.send(code, msg, "text/plain; charset=utf-8")
        code, msg = save_settings(self.rfile.read(n).decode(errors="replace"))
        return self.send(code, msg, "text/plain; charset=utf-8")

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        g = lambda k: q.get(k, [""])[0]  # noqa: E731
        if u.path in ("/", "/index.html"):
            return self.send(200, PAGE, "text/html; charset=utf-8")
        if u.path == "/api/runs":
            return self.send(200, json.dumps(runs()), "application/json")
        if u.path == "/api/run":
            return self.send(200, json.dumps(detail(g("id")), default=str), "application/json")
        if u.path == "/api/settings":
            return self.send(200, json.dumps(settings(g("id")), default=str), "application/json")
        if u.path == "/api/arch":
            return self.send(200, json.dumps(arch(g("id")), default=str), "application/json")
        if u.path == "/api/teamflow":
            return self.send(200, json.dumps(teamflow(g("id"), g("ecu")), default=str), "application/json")
        if u.path == "/api/factory":
            return self.send(200, json.dumps(factory(g("id")), default=str), "application/json")
        if u.path == "/api/tokens":
            return self.send(200, json.dumps(tokens(g("id")), default=str), "application/json")
        if u.path == "/api/tasklog":
            return self.send(200, json.dumps(task_log(g("id"), g("repo")), default=str), "application/json")
        if u.path == "/api/kanban":
            return self.send(200, json.dumps(kanban(g("id")), default=str), "application/json")
        if u.path == "/api/shell":
            return self.send(200, json.dumps(shell(g("id"), g("key")), default=str), "application/json")
        if u.path == "/api/file":
            code, body = read_file(g("id"), g("path"))
            return self.send(code, body, "text/plain; charset=utf-8")
        self.send(404, "not found", "text/plain")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--home", action="append", default=[])
    a = ap.parse_args()
    HOMES.extend([nivi_paths.HOME, *[Path(h).expanduser() for h in a.home]])
    PORT[0] = a.port
    print(f"NIVI live board: http://127.0.0.1:{a.port}  (homes: {', '.join(map(str, HOMES))})")
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()


if __name__ == "__main__":
    main()
