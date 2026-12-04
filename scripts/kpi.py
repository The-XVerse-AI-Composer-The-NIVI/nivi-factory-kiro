#!/usr/bin/env python3
"""NIVI Factory KPIs (v0.31): what one request cost, how right it was the first time, and where its defects were found.

No LLM, read-only. Sources (all already written by the factory):
  requests/<REQ>/state.yaml        created, H1 / H2 approvals (lead times)
  <ws>/.phaseb/step-costs.json     per Phase B step: sessions, context / output tokens, USD, LLM s, wall s, found, passed
  <ws>/.phaseb/state.yaml          visits, budget, packages (tier, attempt), team questions
  journal/*.jsonl                  every task attempt (phase A + B): task class, model tier, attempt, outcome
  <ws>/problems/PR-*.md            each defect: "Found: <date> by <what>" -> where in the flow it was found
  <ws>/changes/CR-*.md             changes (lane fast / full)
  <ws>/90-traceability/generated/requirements.yaml, 10-teams/**/TRS-*.md    SYS / SWR counts
  phaseb.system_verdicts           one verdict per §13 system test (B13, B14, script evidence)

  kpi.py REQ [--json OUT]          writes deliveries/<REQ>-<feature>/kpi.md + kpi.json, prints the headline
  kpi.py compare REQ REQ ...       one table across requests (the factory's trend)

Defect stages (from the PR text, first match): spec (A-phase review / spec-sim), team (B5 tests / review), integration
(B11), system-bench (B13), live (B14 / live run), post-H2 (after the H2 approval time: escaped), ops (board / tooling).
"""
import argparse
import collections
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nivi_paths  # noqa: E402

HOME = nivi_paths.HOME
STAGES = (("post-H2", None), ("ops", r"board audit|board|tooling|factory ui"),
          ("live", r"B14|live run|liverun|studio_run|attended"), ("system-bench", r"B13|bench"),
          ("integration", r"B11|integration"), ("team", r"B5|code review|test writer|builder"),
          ("spec", r"A5|A7|A6s|spec-sim|review"))


def ts(x):
    if not x:
        return None
    if isinstance(x, (int, float)):
        return dt.datetime.fromtimestamp(x, dt.timezone.utc)
    s = str(x).replace("Z", "+00:00")
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        try:
            d = dt.datetime.strptime(s[:16], "%Y-%m-%d %H:%M")
        except ValueError:
            d = dt.datetime.strptime(s[:10], "%Y-%m-%d")
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


def hours(a, b):
    return round((b - a).total_seconds() / 3600, 1) if a and b else None


def journal(req):
    rows = []
    for f in sorted((HOME / "journal").glob("*.jsonl")):
        for ln in f.read_text().splitlines():
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if r.get("req") == req:
                rows.append(r)
    return rows


def defect_stage(text, found_at, h2_at):
    """Explicit `- Stage: <stage> (...)` wins; else the date (after H2 = escaped), else keywords in the Found line or the
    header (first 12 lines)."""
    m = re.search(r"^-?\s*Stage:\s*([\w-]+)\s*(.*)$", text, re.M)
    if m:
        return m.group(1), m.group(2).strip("() ")
    m = re.search(r"^(?:- Found:|\| Found \|)\s*(.+)$", text, re.M)
    line = m.group(1) if m else "\n".join(text.splitlines()[:12])
    if found_at and h2_at and found_at > h2_at:
        return "post-H2", line
    for name, rx in STAGES[1:]:
        if re.search(rx, line, re.I):
            return name, line
    return "other", line


def found_time(text):
    m = re.search(r"Found:\s*(\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2})?)", text)
    return ts(m.group(1)) if m else None


def collect(req):
    st = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text())
    ws = Path(st["workspace"])
    appr = {}
    for a in st.get("approvals") or []:
        appr.setdefault(a["gate"], []).append(a)
    created = ts(st.get("created"))
    h1 = ts(appr["H1"][0]["at"]) if appr.get("H1") else None
    h2 = ts(appr["H2"][-1]["at"]) if appr.get("H2") else None
    k = {"req": req, "feature": st.get("feature"), "title": st.get("title"), "state": st.get("state"),
         "lead_time_h": {"request_to_H1": hours(created, h1), "H1_to_H2": hours(h1, h2),
                         "request_to_H2": hours(created, h2)}}
    # Phase B effort per step
    sc = ws / ".phaseb" / "step-costs.json"
    steps = json.loads(sc.read_text()) if sc.exists() else []
    k["phase_b_steps"] = [{x: s.get(x) for x in ("step", "sessions", "context", "output", "usd", "llm_s", "wall_s",
                                                 "found", "passed")} for s in steps]
    pb = yaml.safe_load((ws / ".phaseb" / "state.yaml").read_text()) if (ws / ".phaseb" / "state.yaml").exists() else {}
    tok = pb.get("tokens") or {}
    k["effort"] = {"llm_visits": pb.get("visits"), "visit_budget": pb.get("budget"),
                   "sessions_b": sum(s.get("sessions") or 0 for s in steps),
                   "context_tokens_m": round((tok.get("context") or 0) / 1e6, 1),
                   "output_tokens_k": round((tok.get("output") or 0) / 1e3),
                   "usd_b": round(sum(s.get("usd") or 0 for s in steps), 2),
                   "llm_hours_b": round(sum(s.get("llm_s") or 0 for s in steps) / 3600, 1),
                   "team_questions": len(pb.get("team_questions") or [])}
    # quality from the journal
    j = journal(req)
    by = collections.defaultdict(lambda: {"tasks": 0, "first_time_right": 0, "attempts": []})
    for r in j:
        c = by[r.get("task_class") or "?"]
        c["attempts"].append(r.get("attempt") or 1)
        if r.get("outcome") == "pass":
            c["tasks"] += 1
            if (r.get("attempt") or 1) == 1:
                c["first_time_right"] += 1
    k["quality"] = {t: {"tasks": v["tasks"], "first_time_right_pct": round(100 * v["first_time_right"] / v["tasks"])
                        if v["tasks"] else None, "max_attempt": max(v["attempts"]) if v["attempts"] else None}
                    for t, v in sorted(by.items())}
    k["packages"] = {p: {"tier": (v or {}).get("tier"), "attempt": (v or {}).get("attempt")}
                     for p, v in (pb.get("packages") or {}).items()}
    # requirements
    rq = ws / "90-traceability" / "generated" / "requirements.yaml"
    rd = yaml.safe_load(rq.read_text()) if rq.exists() else {}
    sys_ids = [x for x in (rd.get("requirements") or []) if str(x.get("id", "")).startswith("SYS-")] \
        if isinstance(rd, dict) else []
    swr = sum(len(re.findall(r"^#### SWR-\d+", f.read_text(), re.M)) for f in (ws / "10-teams").rglob("TRS-*.md")
              if ".phaseb" not in str(f))
    k["size"] = {"SYS": len(sys_ids), "SWR": swr, "packages": len(k["packages"])}
    # defects and changes
    defects = []
    for f in sorted((ws / "problems").glob("PR-*.md")):
        if not re.fullmatch(r"PR-\d+\.md", f.name):      # feedback notes are not defects
            continue
        t = f.read_text()
        fa = found_time(t)
        stage, line = defect_stage(t, fa, h2)
        title = t.splitlines()[0].lstrip("# ").strip() if t.strip() else f.stem
        defects.append({"id": f.stem, "stage": stage, "found": fa.isoformat() if fa else None,
                        "title": title[:140], "by": line[:160]})
    k["defects"] = defects
    k["defects_by_stage"] = dict(collections.Counter(d["stage"] for d in defects))
    k["escaped_H2"] = sum(1 for d in defects if d["stage"] == "post-H2")
    crs = []
    for f in sorted((ws / "changes").glob("CR-*.md")):
        t = f.read_text()
        lane = "fast" if re.search(r"Lane:\s*fast", t) else "full"
        crs.append({"id": f.stem, "lane": lane})
    k["changes"] = {"total": len(crs), "fast": sum(c["lane"] == "fast" for c in crs)}
    # system tests
    try:
        import phaseb
        r = phaseb.Run(req)
        sv = phaseb.system_verdicts(r)
    except Exception as e:  # noqa: BLE001
        sv = {"error": {"verdict": str(e)[:200], "where": "-"}}
    k["system_tests"] = {t: {"verdict": v.get("verdict"), "where": v.get("where")} for t, v in sorted(sv.items())}
    vs = [v.get("verdict", "") for v in sv.values()]
    k["system_pass"] = f"{sum(v == 'PASS' for v in vs)} of {len(vs)}"
    return k, ws


def md(k):
    e, lt = k["effort"], k["lead_time_h"]
    out = [f"# KPIs — {k['req']} {k['feature']} ({k['state']})", "", f"{k['title']}", "",
           "## Headline", "| KPI | Value |", "|---|---|",
           f"| Lead time request → H1 / H1 → H2 / total | {lt['request_to_H1']} h / {lt['H1_to_H2']} h / {lt['request_to_H2']} h |",
           f"| Size | {k['size']['SYS']} SYS, {k['size']['SWR']} SWR, {k['size']['packages']} ECU × team packages |",
           f"| Phase B effort | {e['sessions_b']} sessions, {e['llm_visits']}/{e['visit_budget']} visits, "
           f"{e['context_tokens_m']} M context + {e['output_tokens_k']} k output tokens, ${e['usd_b']}, {e['llm_hours_b']} LLM h |",
           f"| System tests PASS | {k['system_pass']} |",
           f"| Defects (problem reports) | {len(k['defects'])}: " +
           ", ".join(f"{s} {n}" for s, n in sorted(k['defects_by_stage'].items())) + " |",
           f"| Escaped H2 (found after the H2 approval) | {k['escaped_H2']} |",
           f"| Changes | {k['changes']['total']} CR ({k['changes']['fast']} fast lane) |",
           f"| Team questions to the PO | {e['team_questions']} |", "",
           "## Phase B per step", "| Step | Sessions | Context M | USD | LLM h | Wall h | Found | Passed |",
           "|---|---|---|---|---|---|---|---|"]
    for s in k["phase_b_steps"]:
        out.append(f"| {s['step']} | {s['sessions']} | {round((s['context'] or 0) / 1e6, 1)} | {round(s['usd'] or 0, 2)} | "
                   f"{round((s['llm_s'] or 0) / 3600, 1)} | {round((s['wall_s'] or 0) / 3600, 1)} | {s['found']} | {s['passed']} |")
    out += ["", "## First time right per task class (journal)", "| Task class | Tasks passed | First time right | Max attempt |",
            "|---|---|---|---|"]
    for t, v in k["quality"].items():
        out.append(f"| {t} | {v['tasks']} | {v['first_time_right_pct'] if v['first_time_right_pct'] is not None else '-'} % | {v['max_attempt']} |")
    out += ["", "## System tests", "| Test | Verdict | Where |", "|---|---|---|"]
    out += [f"| {t} | {v['verdict']} | {v['where']} |" for t, v in k["system_tests"].items()]
    out += ["", "## Defects (where found)", "| PR | Stage | Found | Title |", "|---|---|---|---|"]
    out += [f"| {d['id']} | {d['stage']} | {(d['found'] or '-')[:16]} | {d['title']} |" for d in k["defects"]]
    out += ["", "Source: `kpi.py` (no LLM) from state, step costs, journal, problem reports and system-test evidence."]
    return "\n".join(out) + "\n"


def cmd_one(a):
    k, ws = collect(a.req)
    d = HOME / "deliveries" / f"{a.req}-{k['feature']}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "kpi.json").write_text(json.dumps(k, indent=1, default=str))
    (d / "kpi.md").write_text(md(k).replace(str(Path.home()), "~"))
    if a.json:
        Path(a.json).write_text(json.dumps(k, indent=1, default=str))
    e = k["effort"]
    print(f"{a.req}: {k['size']['SYS']} SYS / {k['size']['SWR']} SWR · {e['sessions_b']} sessions · ${e['usd_b']} · "
          f"{e['context_tokens_m']} M tokens · lead {k['lead_time_h']['request_to_H2']} h · system tests {k['system_pass']} "
          f"· defects {len(k['defects'])} (escaped H2: {k['escaped_H2']}) -> {d.relative_to(HOME)}/kpi.md")
    return 0


def cmd_compare(a):
    print("| REQ | SYS | SWR | sessions | USD | M tokens | lead h | system PASS | defects | escaped H2 |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for req in a.reqs:
        try:
            k, _ = collect(req)
        except Exception as e:  # noqa: BLE001
            print(f"| {req} | error: {str(e)[:60]} |")
            continue
        e = k["effort"]
        print(f"| {req} | {k['size']['SYS']} | {k['size']['SWR']} | {e['sessions_b']} | {e['usd_b']} | "
              f"{e['context_tokens_m']} | {k['lead_time_h']['request_to_H2']} | {k['system_pass']} | {len(k['defects'])} | "
              f"{k['escaped_H2']} |")
    return 0


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "compare":
        ap = argparse.ArgumentParser()
        ap.add_argument("cmd")
        ap.add_argument("reqs", nargs="+")
        return cmd_compare(ap.parse_args())
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("req")
    ap.add_argument("--json")
    return cmd_one(ap.parse_args())


if __name__ == "__main__":
    sys.exit(main())
