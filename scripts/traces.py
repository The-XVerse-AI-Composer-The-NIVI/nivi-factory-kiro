#!/usr/bin/env python3
"""NIVI Factory v0.19: trace-first verification — a library of REAL recorded signal traces per feature.

Tests are written against what the system really emits (field names, enum codes, rates, timing), not against
guessed text: every live run and bench recording is cut per scenario into small traces under the spec workspace,
and the UC's executable §13 criteria (criteria.py) are replayed over them offline (no stack, no CARLA, seconds).

  harvest REQ [--run DIR]          cut live runs (default: all under 30-system-verification/live) into per-scenario
                                   traces: <ws>/40-traces/<mark>--<run>/{zenoh.jsonl, marks.jsonl, meta.yaml}; only
                                   the UC's §4 keys; idempotent. phaseb B14 calls it after every live run.
  capture REQ --name N [--keys K …] [--seconds S]
                                   record a fresh read-only trace from the running X-Verse (Zenoh subscribe only;
                                   refused while the Pi is reachable, constitution v1.3); default keys: UC §4
  list REQ                         the library (INDEX.md) with the live verdict of each source scenario
  replay REQ [--uc UC] [--all]     judge the UC's §13 criteria over the golden traces (live verdict PASS; --all:
                                   every trace): an offline regression of the criteria and of the behaviour
  path REQ                         the library folder (for briefs)

A trace folder is directly usable by `criteria.py judge <UC> --run <trace folder>` and by team tests (load the
jsonl, assert on real values)."""
import argparse
import gzip
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import yaml

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1])
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import criteria  # noqa: E402

PI = ("172.31.42.22", 22)
MAX_SAMPLES = 20000          # per trace: keeps the library small enough to commit with the specs


def workspace(req):
    rs = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text())
    return Path(rs["workspace"]).expanduser()


def uc_of(ws):
    return next(iter(sorted(ws.glob("UC-*.md"))), None)


def lib(ws):
    d = ws / "40-traces"
    d.mkdir(exist_ok=True)
    return d


def keys_of(uc):
    return set(criteria.uc_facts(uc)["signals"]) if uc else set()


def write_index(ws):
    d = lib(ws)
    rows = []
    for m in sorted(d.glob("*/meta.yaml")):
        x = yaml.safe_load(m.read_text())
        rows.append(f"| `{m.parent.name}` | {x.get('scenario') or '-'} | {x.get('source')} | {x.get('samples')} | "
                    f"{x.get('duration_s')} | {x.get('live_verdict', '-')} |")
    (d / "INDEX.md").write_text(
        "# Trace library (real recordings, v0.19)\n\nUse: `criteria.py judge <UC> --run <folder>`; team tests load "
        "`<folder>/zenoh.jsonl.gz` ({t, k, v} per line, gzip) and assert on these real values.\n\n"
        "| trace | scenario | source | samples | s | live verdict |\n|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n")
    return len(rows)


def harvest(req, run=None):
    ws = workspace(req)
    uc = uc_of(ws)
    keys = keys_of(uc)
    scen = criteria.uc_facts(uc)["scenarios"] if uc else []
    runs = [Path(run)] if run else sorted((ws / "30-system-verification" / "live").glob("2*/zenoh.jsonl"))
    runs = [x if x.is_dir() else x.parent for x in runs]
    made = 0
    for rd in runs:
        if not (rd / "marks.jsonl").exists() or not (rd / "zenoh.jsonl").exists():
            continue
        by, marks, t_end = criteria.load_trace(rd)
        verdicts = {}
        if (rd / "report.json").exists():
            verdicts = json.loads((rd / "report.json").read_text()).get("scenarios", {}) or {}
        for i, m in enumerate(marks):
            if m["id"] == "__end__":
                continue
            t0 = m["t"]
            t1 = next((x["t"] for x in marks[i + 1:]), t_end)
            dest = lib(ws) / f"{m['id']}--{rd.name}"
            if (dest / "meta.yaml").exists():
                continue
            rows = sorted((r for k, v in by.items() if not keys or k in keys for r in v if t0 - 2 <= r["t"] <= t1),
                          key=lambda r: r["t"])[:MAX_SAMPLES]
            if not rows:
                continue
            dest.mkdir(parents=True, exist_ok=True)
            with gzip.open(dest / "zenoh.jsonl.gz", "wt") as fh:
                fh.write("".join(json.dumps(r) + "\n" for r in rows))
            (dest / "marks.jsonl").write_text(json.dumps({"t": t0, "id": m["id"]}) + "\n"
                                              + json.dumps({"t": t1, "id": "__end__"}) + "\n")
            (dest / "meta.yaml").write_text(yaml.safe_dump({
                "mark": m["id"], "scenario": criteria.scenario_of(m["id"], scen), "source": rd.name,
                "source_path": str(rd), "samples": len(rows), "duration_s": round(t1 - t0, 1),
                "keys": sorted({r["k"] for r in rows}), "live_verdict": verdicts.get(m["id"], "-")}, sort_keys=False))
            made += 1
    n = write_index(ws)
    print(f"harvest {req}: +{made} traces, {n} in {lib(ws)}")
    return made


def pi_reachable():
    try:
        with socket.create_connection(PI, timeout=3):
            return True
    except OSError:
        return False


def capture(req, name, keys=None, seconds=20):
    if pi_reachable():
        sys.exit("the Pi is reachable: no factory runtime work (constitution v1.3)")
    import liverun
    ws = workspace(req)
    keys = keys or sorted(keys_of(uc_of(ws)))
    if not keys:
        sys.exit("no keys: the UC has no §4 Zenoh keys and none were given")
    dest = lib(ws) / f"{name}--capture-{time.strftime('%Y%m%d-%H%M%S')}"
    dest.mkdir(parents=True)
    rec = dest / ".recorder.py"
    rec.write_text(liverun.RECORDER)
    t0 = time.time()
    p = subprocess.Popen([sys.executable, str(rec), str(dest / "zenoh.jsonl"), *keys], stdout=subprocess.DEVNULL,
                         stderr=open(dest / ".recorder.log", "w"), start_new_session=True)
    try:
        time.sleep(seconds)
    finally:
        p.terminate()
        p.wait(timeout=10)
    rec.unlink()
    t1 = time.time()
    (dest / "marks.jsonl").write_text(json.dumps({"t": t0, "id": name}) + "\n" + json.dumps({"t": t1, "id": "__end__"}) + "\n")
    raw = dest / "zenoh.jsonl"
    rows = raw.read_text().count("\n") if raw.exists() else 0
    if raw.exists():
        with gzip.open(dest / "zenoh.jsonl.gz", "wt") as fh:
            fh.write(raw.read_text())
        raw.unlink()
    (dest / "meta.yaml").write_text(yaml.safe_dump({"mark": name, "scenario": None, "source": "capture",
                                                    "samples": rows, "duration_s": round(t1 - t0, 1), "keys": keys},
                                                   sort_keys=False))
    write_index(ws)
    print(f"capture {name}: {rows} samples in {seconds} s -> {dest}")


def replay(req, uc=None, all_traces=False):
    """Golden traces (live verdict PASS) by default: a criterion that fails on known-good behaviour is itself wrong."""
    ws = workspace(req)
    uc = Path(uc) if uc else uc_of(ws)
    total, bad, rows = 0, 0, []
    for t in sorted(lib(ws).glob("*/meta.yaml")):
        if not all_traces and yaml.safe_load(t.read_text()).get("live_verdict") != "PASS":
            continue
        res, _ = criteria.judge(uc, t.parent)
        for r in res:
            total += 1
            bad += r["verdict"] != "PASS"
            rows.append(f"| `{t.parent.name}` | {r['criterion']} | {r['req']} | {r['check']} | **{r['verdict']}** | "
                        f"{r['evidence']} |")
    print("| trace | criterion | req | check | verdict | evidence |\n|---|---|---|---|---|---|")
    print("\n".join(rows))
    print(f"\nREPLAY {'PASS' if total and not bad else 'FAIL' if bad else 'NO DATA'}: {total} checks over the "
          f"library, {bad} not PASS")
    return 0 if total and not bad else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("harvest"); p.add_argument("req"); p.add_argument("--run")
    p = sp.add_parser("capture"); p.add_argument("req"); p.add_argument("--name", required=True)
    p.add_argument("--keys", nargs="+"); p.add_argument("--seconds", type=float, default=20)
    p = sp.add_parser("list"); p.add_argument("req")
    p = sp.add_parser("replay"); p.add_argument("req"); p.add_argument("--uc")
    p.add_argument("--all", action="store_true", help="also traces whose live verdict was not PASS")
    p = sp.add_parser("path"); p.add_argument("req")
    a = ap.parse_args()
    if a.cmd == "harvest":
        harvest(a.req, a.run)
    elif a.cmd == "capture":
        capture(a.req, a.name, a.keys, a.seconds)
    elif a.cmd == "list":
        ws = workspace(a.req)
        write_index(ws)
        print((lib(ws) / "INDEX.md").read_text())
    elif a.cmd == "replay":
        sys.exit(replay(a.req, a.uc, a.all))
    elif a.cmd == "path":
        print(lib(workspace(a.req)))


if __name__ == "__main__":
    main()
