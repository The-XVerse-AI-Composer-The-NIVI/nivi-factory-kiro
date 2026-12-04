#!/usr/bin/env python3
"""NIVI Factory v0.19.11 — cost and value per Phase B step (PO improvement 5, 2026-11-10).

For each step of a request's Phase B (B2 architecture, B5 crews per package, B11, B13, B14, …) it reports:
  - LLM sessions, context tokens (input + cache), output tokens, USD (from the session JSON), LLM time;
  - wall time spent in the step (sum of the spans between its `== Bxx` header and the next header);
  - value: what the step found (FAIL / RETURN / REJECT / routed back) and what it passed (PASS / GO / APPROVE).
No LLM. Inputs: <workspace>/.phaseb/events.log and .phaseb/logs/NNN-<role>.out.json.

  stepcost.py show REQ [--json]      table (or JSON); also written to .phaseb/step-costs.json
"""
import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402  (v0.20: portable paths)

sys.path.insert(0, str(Path(__file__).resolve().parent))

HDR = re.compile(r"^(\S+) == (\S+)")
LLM = re.compile(r"^(\S+) LLM (\d+) (\S+) \((\w+)\)\s*(.*)$")
FOUND = re.compile(r"\b(FAIL|RETURN|REJECT)\b|routed back|back to the test writer|red check", re.I)
PASSED = re.compile(r"\b(PASS|GO|APPROVE[D]?)\b")


def ts(s):
    try:
        return dt.datetime.fromisoformat(s)
    except ValueError:
        return None


def workspace(req):
    import yaml
    f = nivi_paths.HOME / "requests" / req / "state.yaml"
    return Path(yaml.safe_load(f.read_text())["workspace"]).expanduser()


def collect(ws):
    d = ws / ".phaseb"
    lines = (d / "events.log").read_text(errors="replace").splitlines()
    steps, order = {}, []
    cur, t_cur = None, None

    def step(name):
        if name not in steps:
            steps[name] = {"step": name, "sessions": 0, "context": 0, "output": 0, "usd": 0.0, "llm_s": 0.0,
                           "wall_s": 0.0, "found": 0, "passed": 0, "packages": {}}
            order.append(name)
        return steps[name]

    def close(t):
        if cur and t_cur and t and t > t_cur:
            gap = (t - t_cur).total_seconds()
            if gap < 6 * 3600:                     # a waiting human node or a stopped run is not step time
                step(cur)["wall_s"] += gap

    seen = set()
    for ln in lines:
        m = HDR.match(ln)
        t = ts(ln.split(" ", 1)[0])
        if m:
            close(t)
            cur, t_cur = m.group(2), t
            step(cur)
            continue
        if cur is None:
            continue
        if "HUMAN NODE" in ln:
            close(t)
            t_cur = None
        s = step(cur)
        lm = LLM.match(ln)
        if lm and "->" not in lm.group(5):
            n, role = lm.group(2), lm.group(3)
            key = (n, role)
            f = d / "logs" / f"{n}-{role}.out.json"
            if key in seen or not f.exists():
                continue
            seen.add(key)
            try:
                j = json.loads(f.read_text())
            except ValueError:
                continue
            u = j.get("usage") or {}
            ctx = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + \
                u.get("cache_read_input_tokens", 0)
            s["sessions"] += 1
            s["context"] += ctx
            s["output"] += u.get("output_tokens", 0)
            s["usd"] += j.get("total_cost_usd") or 0
            s["llm_s"] += (j.get("duration_ms") or 0) / 1000
            pk = lm.group(5).split(" attempt")[0].strip()
            if pk:
                pp = s["packages"].setdefault(pk, {"sessions": 0, "context": 0, "usd": 0.0})
                pp["sessions"] += 1
                pp["context"] += ctx
                pp["usd"] += j.get("total_cost_usd") or 0
            continue
        body = ln.split(" ", 1)[1] if " " in ln else ln
        if FOUND.search(body):
            s["found"] += 1
        elif PASSED.search(body):
            s["passed"] += 1
    return [steps[k] for k in order]


def table(rows):
    out = ["| Step | LLM sessions | Context tokens | Output | USD | LLM time | Wall time | Found | Passed |",
           "|---|---|---|---|---|---|---|---|---|"]
    tot = {k: 0 for k in ("sessions", "context", "output", "usd", "llm_s", "wall_s", "found", "passed")}
    for r in rows:
        for k in tot:
            tot[k] += r[k]
        out.append(f"| {r['step']} | {r['sessions']} | {r['context'] / 1e6:.1f} M | {r['output'] / 1e3:.0f} k | "
                   f"{r['usd']:.0f} | {r['llm_s'] / 60:.0f} min | {r['wall_s'] / 3600:.1f} h | {r['found']} | "
                   f"{r['passed']} |")
    out.append(f"| **total** | {tot['sessions']} | {tot['context'] / 1e6:.1f} M | {tot['output'] / 1e3:.0f} k | "
               f"{tot['usd']:.0f} | {tot['llm_s'] / 60:.0f} min | {tot['wall_s'] / 3600:.1f} h | {tot['found']} | "
               f"{tot['passed']} |")
    out.append("\nFound = FAIL / RETURN / REJECT / routed-back events of the step (defects it caught); Passed = PASS / "
               "GO / APPROVE events. Wall time excludes waits at human nodes.")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("show")
    s.add_argument("req")
    s.add_argument("--json", action="store_true")
    a = ap.parse_args()
    ws = workspace(a.req)
    rows = collect(ws)
    (ws / ".phaseb" / "step-costs.json").write_text(json.dumps(rows, indent=1))
    print(json.dumps(rows, indent=1) if a.json else table(rows))


if __name__ == "__main__":
    main()
