#!/usr/bin/env python3
"""NIVI Factory v0.19: executable §13 pass criteria — one judge for the UC, offline trace replays and the live run.

The UC's §13 keeps its human table; next to it, a fenced YAML block (first line `# nivi-criteria`) makes each pass
criterion machine-checkable over the §4 signals (keys from the signal catalog, never invented):

    ```yaml
    # nivi-criteria
    - id: C-06-S1                # unique
      req: SYS-06                # the SYS it verifies (a §13 row)
      scenario: S1               # a §13 scenario ID; `marks: [S1-50]` narrows it to recorded variants
      key: adas/aeb/status       # Zenoh key, SIG-ID or §4 signal name of the UC
      check: reaches             # reaches | never | sequence | max | min | all | rate
      value: WARNING             # enum names from §4 'Range / resolution' are allowed
      within_s: 12               # optional; also op, tol, values (sequence), ignore (sentinels, e.g. -1.0)
    ```

  lint  UC                           the block vs the UC (rules CRT-*); exit 1 on errors (also run by uc_tools check)
  judge UC --run DIR [--json OUT]    evaluate every criterion on a recorded trace (DIR/zenoh.jsonl + marks.jsonl):
                                     a live run, a bench recording or a trace captured for offline tests
  expects UC SCENARIO                the live-run `expect:` list of one scenario (the sim agent plans stimuli only)
  list  UC                           the criteria as a table

Trace format (liverun.py arm / traces.py): zenoh.jsonl (or zenoh.jsonl.gz) lines {"t": epoch_s, "k": key, "v": value};
marks.jsonl lines {"t": epoch_s, "id": "<scenario id or variant>" | "__end__"}.
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path

import yaml

CHECKS = {"reaches", "never", "sequence", "max", "min", "all", "rate", "step"}
OPS = {">", ">=", "<", "<=", "==", "!="}
FIELDS = {"id", "req", "scenario", "marks", "key", "check", "value", "values", "op", "tol", "within_s", "ignore",
          "note", "by", "settle_s"}
BLOCK_RE = re.compile(r"```ya?ml\n#\s*nivi-criteria[^\n]*\n(.*?)```", re.S)


# ───────────── the judge (moved from liverun.py v0.18; liverun imports it from here)

def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def describe(e):
    w = f" within {e['within_s']} s" if e.get("within_s") else ""
    if e["check"] == "sequence":
        return f"{e['key']} goes through {' → '.join(map(str, e['values']))}{w}"
    if e["check"] in ("max", "min", "all"):
        return f"{e['check']}({e['key']}) {e['op']} {e['value']}"
    if e["check"] == "rate":
        return f"{e['key']} rate ≥ {e['value']} Hz"
    if e["check"] == "step":
        return f"each {e['by']} event moves {e['key']} by exactly its value"
    return f"{e['key']} {e['check']} {e['value']}{w}"


def _norm(v, names):
    v = str(v)
    inv = {n: k for k, n in names.items()}
    return inv.get(v, v)


def _eq(sample, want, names, tol):
    want = want if isinstance(want, list) else [want]
    sv = str(sample)
    for w in want:
        w = _norm(w, names)
        a, b = num(sv), num(w)
        if a is not None and b is not None:
            if abs(a - b) <= (tol or 1e-9):
                return True
        elif sv.strip().lower() == str(w).strip().lower():
            return True
    return False


def _cmp(x, op, y, tol=0.0):
    return {">": x > y - tol, ">=": x >= y - tol, "<": x < y + tol, "<=": x <= y + tol,
            "==": abs(x - y) <= (tol or 1e-9), "!=": abs(x - y) > (tol or 1e-9)}[op]


def step_check(e, samples, by_samples, t0, t1, tol):
    """v0.28.1 (REQ-002 PR-009, SYS-03 "each delta event once"): every non-zero `by` event (a sample that differs from
    the previous `by` sample) while `key` > 0 (engaged) must move `key` by exactly the event's value: last `key` sample
    before the event vs the last one before min(event + settle_s, next event, window end). A target that moves 3x for
    one +5 event FAILs; round target values are not required (the target starts at the engage speed)."""
    settle = float(e.get("settle_s", 1.0))
    ks = [(r["t"], num(r["v"])) for r in samples if num(r["v"]) is not None]
    bs = [(r["t"], num(r["v"])) for r in by_samples if t0 <= r["t"] < t1 and num(r["v"]) is not None]
    evs, prev = [], 0.0
    for t, v in bs:
        if v != prev and abs(v) > 1e-9:
            evs.append((t, v))
        prev = v

    def last_before(t):
        x = [n for tt, n in ks if tt < t]
        return x[-1] if x else None
    done, bad = 0, []
    for i, (t, v) in enumerate(evs):
        before = last_before(t)
        if before is None or before <= 0:
            continue                                   # not engaged: the event is ignored (SWR-05)
        end = min(t + settle, evs[i + 1][0] if i + 1 < len(evs) else t1, t1)
        after = last_before(end)
        done += 1
        if after is None or abs((after - before) - v) > (tol or 0.05):
            bad.append(f"{v:+g} at +{t - t0:.1f} s moved {e['key'].split('/')[-1]} {(after or 0) - before:+.2f}")
    if not done:
        return "NO DATA", f"no {e.get('by')} event while engaged"
    return ("FAIL", f"{len(bad)}/{done} events off: " + "; ".join(bad[:4])) if bad else ("PASS", f"{done} events, each exact")


def evaluate(e, samples, t0, t1, names, by_samples=None):
    """-> (verdict PASS|FAIL|NO DATA, evidence)"""
    names = names if e["key"] == names.get("__key__") else {}
    names = {k: v for k, v in names.items() if k != "__key__"}
    tol = float(e.get("tol", 0))
    lim = t0 + float(e["within_s"]) if e.get("within_s") else t1
    ign = [float(x) for x in e.get("ignore", [])]          # sentinel values, e.g. -1.0 = no target
    w = [r for r in samples if t0 <= r["t"] < t1
         and not (num(r["v"]) is not None and any(abs(num(r["v"]) - x) < 1e-6 for x in ign))]
    if not w:
        return "NO DATA", f"no {e['key']} samples in the window"
    ck = e["check"]
    if ck == "step":
        return step_check(e, samples, by_samples or [], t0, t1, tol)
    if ck == "reaches":
        hit = next((r for r in w if r["t"] <= lim and _eq(r["v"], e["value"], names, tol)), None)
        return ("PASS", f"at +{hit['t'] - t0:.2f} s") if hit else ("FAIL", f"values seen: {sorted({r['v'] for r in w})[:8]}")
    if ck == "never":
        hit = next((r for r in w if _eq(r["v"], e["value"], names, tol)), None)
        return ("FAIL", f"{hit['v']} at +{hit['t'] - t0:.2f} s") if hit else ("PASS", f"{len(w)} samples, none matched")
    if ck == "sequence":
        seq = []
        for r in w:
            if r["t"] <= lim and (not seq or seq[-1] != r["v"]):
                seq.append(r["v"])
        i = 0
        for v in seq:
            if i < len(e["values"]) and _eq(v, e["values"][i], names, tol):
                i += 1
        shown = " → ".join(names.get(x, x) for x in seq[:12])
        return ("PASS" if i == len(e["values"]) else "FAIL"), f"seen {shown}"
    ns = [(r, num(r["v"])) for r in w]
    ns = [(r, n) for r, n in ns if n is not None]
    if not ns:
        return "NO DATA", "no numeric samples"
    if ck in ("max", "min"):
        r, n = (max if ck == "max" else min)(ns, key=lambda x: x[1])
        return ("PASS" if _cmp(n, e["op"], float(e["value"]), tol) else "FAIL"), f"{ck} {n:g} at +{r['t'] - t0:.2f} s"
    if ck == "all":
        bad = [(r, n) for r, n in ns if not _cmp(n, e["op"], float(e["value"]), tol)]
        return ("FAIL", f"{len(bad)}/{len(ns)} off, first {bad[0][1]:g} at +{bad[0][0]['t'] - t0:.2f} s") if bad \
            else ("PASS", f"all {len(ns)} samples")
    if ck == "rate":
        hz = len(w) / max(t1 - t0, 1e-3)
        return ("PASS" if hz >= float(e["value"]) else "FAIL"), f"{hz:.1f} Hz"
    return "FAIL", f"unknown check {ck}"



# ───────────── UC facts

def section(txt, n):
    a = txt.find(f"\n## {n}.")
    if a < 0:
        return ""
    b = txt.find("\n## ", a + 5)
    return txt[a:b if b > 0 else len(txt)]


def uc_facts(uc):
    """§4 signals (key, SIG, name, enum), §13 scenario IDs and table rows, SYS IDs — from the UC text itself."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import uc_tools
    doc = uc_tools.parse(uc)
    txt = Path(uc).read_text(encoding="utf-8")
    sigs = {}
    for b in doc["blocks"]:
        if b["kind"] != "SIG":
            continue
        m = re.search(r"([a-z0-9_]+(?:/[a-z0-9_]+)+)", str(b["attrs"].get("Zenoh key", "")))
        if not m:
            continue
        pairs = re.findall(r"(?:^|,)\s*(\d+)\s+([A-Z][A-Z0-9_]+)", str(b["attrs"].get("Range / resolution", "")))
        sigs[m.group(1)] = {"sig": b["id"], "name": b["title"].strip("` "),
                            "enum": {str(k): v for k, v in pairs} if len(pairs) >= 2 else {}}
    s13 = section(txt, 13)
    scen = set(re.findall(r"\*\*(S\d+[a-z]?|ST-\d+)\b", s13))
    rows = []      # (row id, [covered SYS], level, method): both §13 table layouts
    for _, r in doc["tables"].get("13", []):
        if not r:
            continue
        if re.match(r"SYS-T-\d+", r[0]) and len(r) >= 4:          # template v0.10+: one row per scenario test
            scen.add(r[0])
            rows.append((r[0], re.findall(r"SYS-\d+", r[1]), r[2], r[3]))
        elif re.match(r"SYS-\d+", r[0]):                          # older layout: one row per requirement
            rows.append((r[0], [r[0]], r[1] if len(r) > 1 else "", r[2] if len(r) > 2 else ""))
    scen = sorted(scen)
    sys_ids = {b["id"] for b in doc["blocks"] if b["kind"] == "SYS"}
    crit, errs = [], []
    for m in BLOCK_RE.finditer(s13):
        try:
            got = yaml.safe_load(m.group(1)) or []
            crit += got if isinstance(got, list) else []
            if not isinstance(got, list):
                errs.append("the nivi-criteria block must be a YAML list")
        except yaml.YAMLError as e:
            errs.append(f"nivi-criteria block is not valid YAML: {str(e)[:200]}")
    return {"signals": sigs, "scenarios": scen, "rows": rows, "sys": sys_ids, "criteria": crit, "parse_errors": errs,
            "has_block": bool(BLOCK_RE.search(s13))}


def resolve_key(f, k):
    k = str(k or "").strip("` ")
    if k in f["signals"]:
        return k
    for key, s in f["signals"].items():
        if k in (s["sig"], s["name"]):
            return key
    return None


def scenario_of(mark, scenarios):
    """Longest §13 scenario ID that the recorded mark belongs to (S1-50 -> S1, S8c -> S8c or S8, S5b -> S5b)."""
    best = None
    for s in scenarios:
        if mark == s or (mark.startswith(s) and re.match(r"^([-_.]|[a-z])", mark[len(s):])):
            if best is None or len(s) > len(best):
                best = s
    return best


# ───────────── lint

def lint(uc):
    """-> [(severity, rule, message)]"""
    f = uc_facts(uc)
    out = [("error", "CRT-01", e) for e in f["parse_errors"]]
    if not f["has_block"]:
        return out + [("warning", "CRT-00", "§13 has no `# nivi-criteria` block: pass criteria are prose only "
                                            "(B14 and offline tests cannot judge them automatically)")]
    seen = set()
    for i, c in enumerate(f["criteria"]):
        if not isinstance(c, dict):
            out.append(("error", "CRT-01", f"criterion #{i + 1} is not a mapping"))
            continue
        cid = c.get("id") or f"#{i + 1}"
        for x in sorted(set(c) - FIELDS):
            out.append(("error", "CRT-02", f"{cid}: unknown field '{x}' (allowed: {', '.join(sorted(FIELDS))})"))
        if cid in seen:
            out.append(("error", "CRT-03", f"{cid}: duplicate id"))
        seen.add(cid)
        if c.get("req") not in f["sys"]:
            out.append(("error", "CRT-04", f"{cid}: req '{c.get('req')}' is not a SYS requirement of the UC"))
        if c.get("scenario") not in f["scenarios"]:
            out.append(("error", "CRT-05", f"{cid}: scenario '{c.get('scenario')}' is not a §13 scenario "
                                            f"({', '.join(f['scenarios'])})"))
        key = resolve_key(f, c.get("key"))
        if not key:
            out.append(("error", "CRT-06", f"{cid}: key '{c.get('key')}' is not a §4 signal of the UC "
                                            "(Zenoh key, SIG-ID or signal name)"))
        ck = c.get("check")
        if ck not in CHECKS:
            out.append(("error", "CRT-07", f"{cid}: check '{ck}' not in {sorted(CHECKS)}"))
            continue
        if ck in ("max", "min", "all") and c.get("op") not in OPS:
            out.append(("error", "CRT-08", f"{cid}: {ck} needs op in {sorted(OPS)}"))
        vals = c.get("values") if ck == "sequence" else c.get("value")
        if vals is None or (ck == "sequence" and not isinstance(vals, list)):
            out.append(("error", "CRT-09", f"{cid}: {'values (a list)' if ck == 'sequence' else 'value'} missing"))
            continue
        if ck in ("max", "min", "all", "rate") and num(vals) is None:
            out.append(("error", "CRT-09", f"{cid}: {ck} needs a numeric value (got {vals!r})"))
        enum = f["signals"].get(key, {}).get("enum") if key else None
        if enum:
            for v in vals if isinstance(vals, list) else [vals]:
                if str(v) not in enum and str(v) not in enum.values():
                    out.append(("error", "CRT-10", f"{cid}: value {v!r} is not in the enum of {key} "
                                                    f"({', '.join(enum.values())})"))
        for x in ("within_s", "tol"):
            if x in c and num(c[x]) is None:
                out.append(("error", "CRT-11", f"{cid}: {x} must be a number"))
    covered = collections.defaultdict(set)
    for c in f["criteria"]:
        if isinstance(c, dict):
            covered[c.get("req")].add(c.get("scenario"))
    for rid, reqs, level, method in f["rows"]:
        if not (re.search(r"\bT\b", method) and re.search(r"SYS\.[45]", level)):
            continue
        for q in reqs:
            if q not in covered:
                out.append(("error", "CRT-12", f"{q}: §13 test {rid} ({level}, {method}) has no executable criterion"))
    return out


# ───────────── judge a recorded trace

def load_trace(run):
    run = Path(run)
    by = collections.defaultdict(list)
    gz = run / "zenoh.jsonl.gz"
    import gzip
    fh = gzip.open(gz, "rt") if gz.exists() and not (run / "zenoh.jsonl").exists() else open(run / "zenoh.jsonl")
    for ln in fh:
        try:
            r = json.loads(ln)
            by[r["k"]].append(r)
        except (ValueError, KeyError):
            pass
    marks = []
    if (run / "marks.jsonl").exists():
        marks = [json.loads(x) for x in (run / "marks.jsonl").read_text().splitlines() if x.strip()]
    t_end = max((r["t"] for v in by.values() for r in v), default=0)
    return by, sorted(marks, key=lambda m: m["t"]), t_end


def to_expect(f, c):
    """A criterion as a liverun `expect:` entry (resolved key, enum names kept, ref = the SYS)."""
    e = {k: v for k, v in c.items() if k in ("check", "value", "values", "op", "tol", "within_s", "ignore")}
    e["key"] = resolve_key(f, c["key"])
    e["ref"] = c["req"]
    e["criterion"] = c.get("id")
    return e


def judge(uc, run):
    f = uc_facts(uc)
    by, marks, t_end = load_trace(run)
    res = []
    for i, m in enumerate(marks):
        if m["id"] == "__end__":
            continue
        scen = scenario_of(m["id"], f["scenarios"])
        t0 = m["t"]
        t1 = next((x["t"] for x in marks[i + 1:]), t_end)
        for c in f["criteria"]:
            if not isinstance(c, dict) or c.get("scenario") != scen:
                continue
            if c.get("marks") and m["id"] not in c["marks"]:
                continue
            e = to_expect(f, c)
            if not e["key"]:
                continue
            names = {**f["signals"][e["key"]]["enum"], "__key__": e["key"]}
            v, ev = evaluate(e, by.get(e["key"], []), t0, t1, names, by.get(e.get("by"), []))
            res.append({"mark": m["id"], "scenario": scen, "criterion": c.get("id"), "req": c["req"],
                        "check": describe(e), "verdict": v, "evidence": ev})
    judged = {(r["criterion"]) for r in res}
    not_run = [c.get("id") for c in f["criteria"] if isinstance(c, dict) and c.get("id") not in judged]
    return res, not_run


# ───────────── CLI

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("lint"); p.add_argument("uc")
    p = sp.add_parser("list"); p.add_argument("uc")
    p = sp.add_parser("judge"); p.add_argument("uc"); p.add_argument("--run", required=True); p.add_argument("--json")
    p = sp.add_parser("expects"); p.add_argument("uc"); p.add_argument("scenario")
    a = ap.parse_args()
    if a.cmd == "lint":
        fs = lint(a.uc)
        for s, r, m in fs:
            print(f"{s.upper():<7} {r} {m}")
        n = sum(1 for s, *_ in fs if s == "error")
        print(f"CRITERIA {'PASS' if not n else 'FAIL'}: {len(uc_facts(a.uc)['criteria'])} criteria, {n} errors, "
              f"{len(fs) - n} warnings")
        sys.exit(1 if n else 0)
    f = uc_facts(a.uc)
    if a.cmd == "list":
        print("| id | req | scenario | check |\n|---|---|---|---|")
        for c in f["criteria"]:
            print(f"| {c.get('id')} | {c.get('req')} | {c.get('scenario')} | {describe(to_expect(f, c))} |")
    elif a.cmd == "expects":
        print(yaml.safe_dump([to_expect(f, c) for c in f["criteria"] if c.get("scenario") == a.scenario],
                             sort_keys=False, allow_unicode=True), end="")
    elif a.cmd == "judge":
        res, not_run = judge(a.uc, a.run)
        print("| mark | criterion | req | check | verdict | evidence |\n|---|---|---|---|---|---|")
        for r in res:
            print(f"| {r['mark']} | {r['criterion']} | {r['req']} | {r['check']} | **{r['verdict']}** | {r['evidence']} |")
        fails = [r for r in res if r["verdict"] != "PASS"]
        print(f"\nJUDGE {'PASS' if res and not fails else 'FAIL' if fails else 'NO DATA'}: {len(res)} checks, "
              f"{len(fails)} not PASS; criteria not exercised by this trace: {', '.join(not_run) or '-'}")
        if a.json:
            Path(a.json).write_text(json.dumps({"results": res, "not_run": not_run}, indent=1))
        sys.exit(0 if res and not fails else 1)


if __name__ == "__main__":
    main()
