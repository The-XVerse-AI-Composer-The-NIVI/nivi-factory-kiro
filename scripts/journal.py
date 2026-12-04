#!/usr/bin/env python3
"""NIVI Factory journal: one line per task attempt, plus the escalation statistics (design §20).

  add --req R --role ROLE --task-class C --model M --attempt N --outcome pass|fail
      [--failure compile|test|static|review-reject|lint|check|timeout|budget|other] [--run RUN]
      [--feature F] [--package ECU/TEAM] [--visits N] [--wall-s S] [--summary TEXT]
  stats [--task-class C] [--last N]     success rate per task class x model
  tier TASK_CLASS                        starting model for a task class (adaptive start tier)
  next TASK_CLASS --model M --attempt N  model for the next attempt after a failure (escalation ladder)
"""
import argparse
import os
import datetime as dt
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1])
JOURNAL = HOME / "journal"
LADDER = ["haiku", "sonnet", "opus", "human"]
ATTEMPTS_PER_TIER = 3
MIN_TASKS, MIN_RATE, PROBE_EVERY = 5, 0.5, 10
OPUS_ONLY = {"uc-section", "uc-review", "sys-architecture", "sw-architecture", "test-writing", "code-review",
             "interview", "triage", "feature-interaction", "tara", "failure-routing"}
FAILURES = {"compile", "test", "static", "review-reject", "lint", "check", "timeout", "budget", "other"}


def factory_version():
    v = (HOME / "VERSION").read_text().strip() if (HOME / "VERSION").exists() else "0.0.0"
    try:
        sha = subprocess.run(["git", "-C", str(HOME), "rev-parse", "--short", "HEAD"], capture_output=True,
                             text=True, timeout=5).stdout.strip()
    except Exception:  # noqa: BLE001
        sha = ""
    return f"{v}+{sha}" if sha else f"{v}+uncommitted"


def tier_of(model):
    m = model.lower()
    return next((t for t in LADDER if t in m), m)


def entries():
    out = []
    for f in sorted(JOURNAL.glob("*.jsonl")):
        for ln in f.read_text().splitlines():
            if ln.strip():
                out.append(json.loads(ln))
    return out


def cmd_add(a):
    if a.outcome not in ("pass", "fail"):
        sys.exit("outcome must be pass or fail")
    if a.outcome == "fail" and a.failure not in FAILURES:
        sys.exit(f"failure must be one of {sorted(FAILURES)}")
    e = {"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "factory": factory_version(),
         "run": a.run, "req": a.req, "feature": a.feature, "package": a.package, "task_class": a.task_class,
         "role": a.role, "model": a.model, "tier": tier_of(a.model), "attempt": a.attempt, "outcome": a.outcome,
         "failure": a.failure if a.outcome == "fail" else None, "visits": a.visits, "wall_s": a.wall_s,
         "summary": a.summary}
    JOURNAL.mkdir(parents=True, exist_ok=True)
    with (JOURNAL / f"{dt.date.today():%Y-%m}.jsonl").open("a") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")
    print(f"journal: {a.task_class} {a.role} {e['tier']} attempt {a.attempt} -> {a.outcome}")


def tasks(es, task_class=None):
    """Group attempts into tasks: (req, run, package, task_class, role); remember which tiers were tried and solved."""
    t = defaultdict(lambda: {"tried": set(), "solved_by": None, "attempts": 0, "class": None})
    for e in es:
        if task_class and e["task_class"] != task_class:
            continue
        k = (e.get("req"), e.get("run"), e.get("package"), e["task_class"], e["role"])
        t[k]["class"] = e["task_class"]
        t[k]["tried"].add(e["tier"])
        t[k]["attempts"] += 1
        if e["outcome"] == "pass" and not t[k]["solved_by"]:
            t[k]["solved_by"] = e["tier"]
    return list(t.values())


def rate(ts, tier):
    tried = [x for x in ts if tier in x["tried"]]
    solved = [x for x in tried if x["solved_by"] == tier]
    return (len(solved) / len(tried) if tried else None), len(tried)


def cmd_stats(a):
    ts = tasks(entries(), a.task_class)
    if a.last:
        ts = ts[-a.last:]
    by_class = defaultdict(list)
    for x in ts:
        by_class[x["class"]].append(x)
    if not by_class:
        print("journal is empty")
        return
    print(f"{'task class':<22} {'tasks':>5}  " + "  ".join(f"{t:>12}" for t in LADDER[:3]) + "  avg attempts")
    for c, xs in sorted(by_class.items()):
        cols = []
        for t in LADDER[:3]:
            r, n = rate(xs, t)
            cols.append(f"{'-' if r is None else f'{r:.0%}'} ({n})".rjust(12))
        print(f"{c:<22} {len(xs):>5}  " + "  ".join(cols) + f"  {sum(x['attempts'] for x in xs) / len(xs):.1f}")


def cmd_tier(a):
    if a.task_class in OPUS_ONLY:
        print("opus\t# Opus-only role (design §11)")
        return
    ts = tasks(entries(), a.task_class)
    r, n = rate(ts[-20:], "sonnet")
    if n >= MIN_TASKS and r is not None and r < MIN_RATE:
        if (len(ts) + 1) % PROBE_EVERY == 0:
            print(f"sonnet\t# probe: every {PROBE_EVERY}th task retries Sonnet (rate {r:.0%} over {n})")
        else:
            print(f"opus\t# adaptive start: Sonnet solved {r:.0%} of last {n} '{a.task_class}' tasks (< {MIN_RATE:.0%})")
        return
    print(f"sonnet\t# default start tier ({'no history' if n == 0 else f'Sonnet rate {r:.0%} over {n}'})")


def cmd_next(a):
    t = tier_of(a.model)
    if a.attempt < ATTEMPTS_PER_TIER:
        print(f"{t}\t# retry {a.attempt + 1}/{ATTEMPTS_PER_TIER} on {t}, with the previous failure as input")
        return
    nxt = LADDER[min(LADDER.index(t) + 1, len(LADDER) - 1)] if t in LADDER else "human"
    print(f"{nxt}\t# escalate after {ATTEMPTS_PER_TIER} failed attempts on {t}"
          + ("; stop at a human node (/nivi resume)" if nxt == "human" else ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("add")
    for k in ("--req", "--role", "--task-class", "--model", "--outcome"):
        p.add_argument(k, required=True)
    p.add_argument("--attempt", type=int, required=True)
    for k in ("--failure", "--run", "--feature", "--package", "--summary"):
        p.add_argument(k)
    p.add_argument("--visits", type=int)
    p.add_argument("--wall-s", type=float)
    p = sp.add_parser("stats"); p.add_argument("--task-class"); p.add_argument("--last", type=int)
    p = sp.add_parser("tier"); p.add_argument("task_class")
    p = sp.add_parser("next"); p.add_argument("task_class"); p.add_argument("--model", required=True)
    p.add_argument("--attempt", type=int, required=True)
    a = ap.parse_args()
    {"add": cmd_add, "stats": cmd_stats, "tier": cmd_tier, "next": cmd_next}[a.cmd](a)


if __name__ == "__main__":
    main()
