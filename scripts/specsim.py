#!/usr/bin/env python3
"""NIVI Factory v0.19: spec simulation before H1 — run a reference model of the UC in a deterministic longitudinal
world and judge the UC's own §13 criteria on it, so the PO sees the specified behaviour before any team builds it.

Folder <ws>/05-spec-sim/ (written by Agent nivi-spec-sim from the UC; checked by this script):
  model.py        the reference model — plain Python, no imports beyond math / dataclasses / enum:
                    INPUTS  = {"<§4 zenoh key>": "<world quantity>", ...}   what the model reads
                    OUTPUTS = ["<§4 zenoh key>", ...]                        what it publishes
                    ACTUATION = {"brake": "<§4 key, 0..1>", "throttle": "<key>"?, "cruise_off_on_brake": True}
                    class Model:  def step(self, t: float, inp: dict) -> dict   (called every 50 ms)
  scenarios.yaml  - {id: <§13 scenario id>, ego: {speed_kmh}, target: {distance_m, speed_kmh, kind}, duration_s,
                     events: [{t, key, value}] (driver / HMI inputs as §4 key values), sweep: {...} (scenarios.py)}

World quantities for INPUTS: distance_m (gap to the target, -1 beyond sensor range), ego_speed_mps, ego_speed_kmh,
closing_speed_mps, time_s, target_speed_mps, and every events[].key (latest value). World: ego cruises at the set
speed; brake 0..1 -> deceleration up to DECEL_MAX; after the first brake > 0 the cruise is off when
cruise_off_on_brake; collision when the gap reaches 0 (logged as key `sim/collision` = 1).

  run   REQ [--only IDs]    simulate every (expanded) scenario -> 05-spec-sim/run/{zenoh.jsonl, marks.jsonl,
                            report.md, report.json, plots/*.png}; judge the UC criteria (criteria.py)
  check REQ                 model.py / scenarios.yaml vs the UC: keys are §4 keys, scenario ids are §13 ids
Exit: 0 every criterion PASS and no collision where the scenario expects none; 1 otherwise; 2 invalid inputs."""
import argparse
import ast
import importlib.util
import json
import math
import os
import sys
from pathlib import Path

import yaml

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1])
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import criteria  # noqa: E402
import scenarios  # noqa: E402

DT = 0.05
DECEL_MAX = 9.0          # m/s² at brake 1.0 (dry asphalt)
CRUISE_ACC = 2.0         # m/s² towards the set speed
SENSOR_RANGE = 120.0
T0 = 1_000_000.0         # trace epoch of the simulation (deterministic)
ALLOWED_IMPORTS = {"math", "dataclasses", "enum", "collections", "typing"}


def workspace(req):
    rs = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text())
    return Path(rs["workspace"]).expanduser()


def load_model(path):
    """Import model.py after a static check (only harmless imports, no file / process / network access)."""
    src = Path(path).read_text()
    tree = ast.parse(src)
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            mods = [a.name.split(".")[0] for a in n.names] if isinstance(n, ast.Import) else [(n.module or "").split(".")[0]]
            bad = [m for m in mods if m not in ALLOWED_IMPORTS]
            if bad:
                raise ValueError(f"model.py imports {bad}: only {sorted(ALLOWED_IMPORTS)} are allowed")
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("open", "exec", "eval", "__import__", "compile"):
            raise ValueError(f"model.py calls {n.func.id}() (line {n.lineno}): not allowed")
        if isinstance(n, ast.Attribute) and n.attr.startswith("__") and n.attr not in ("__init__",):
            raise ValueError(f"model.py uses {n.attr} (line {n.lineno}): not allowed")
    spec = importlib.util.spec_from_file_location("nivi_spec_model", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for x in ("INPUTS", "OUTPUTS", "Model"):
        if not hasattr(m, x):
            raise ValueError(f"model.py has no {x}")
    return m


def check(ws, uc):
    errs = []
    f = criteria.uc_facts(uc)
    sd = ws / "05-spec-sim"
    try:
        m = load_model(sd / "model.py")
    except Exception as e:  # noqa: BLE001
        return [f"model.py: {e}"], None, []
    keys = set(f["signals"])
    for k in list(m.INPUTS) + list(m.OUTPUTS) + [v for v in getattr(m, "ACTUATION", {}).values() if isinstance(v, str)]:
        if k not in keys:
            errs.append(f"model key {k} is not a §4 Zenoh key of the UC")
    try:
        scs = scenarios.expand((yaml.safe_load((sd / "scenarios.yaml").read_text()) or []))
    except Exception as e:  # noqa: BLE001
        return errs + [f"scenarios.yaml: {e}"], m, []
    for s in scs:
        if not criteria.scenario_of(s["id"], f["scenarios"]):
            errs.append(f"scenario {s['id']} is not a §13 scenario ({', '.join(f['scenarios'])})")
        for e in s.get("events", []):
            if e.get("key") not in keys:
                errs.append(f"scenario {s['id']}: event key {e.get('key')} is not a §4 key")
    return errs, m, scs


def simulate(m, s):
    """One scenario -> (rows, outcome)."""
    act = getattr(m, "ACTUATION", {}) or {}
    model = m.Model()
    ego = s.get("ego") or {}
    tg = s.get("target") or {}
    v = float(ego.get("speed_kmh", 30)) / 3.6
    v_set = v
    x, xt = 0.0, float(tg.get("distance_m", 80))
    vt = float(tg.get("speed_kmh", 0)) / 3.6
    cruise = True
    events = sorted(s.get("events", []), key=lambda e: float(e.get("t", 0)))
    latest = {}
    rows, collided, t = [], False, 0.0
    min_gap = xt
    dur = float(s.get("duration_s", 20))
    while t <= dur + 1e-9:
        while events and float(events[0].get("t", 0)) <= t + 1e-9:
            e = events.pop(0)
            latest[e["key"]] = e["value"]
            rows.append({"t": T0 + t, "k": e["key"], "v": str(e["value"])})
        gap = xt - x
        world = {"distance_m": gap if 0 <= gap <= SENSOR_RANGE else -1.0, "ego_speed_mps": v, "ego_speed_kmh": v * 3.6,
                 "closing_speed_mps": v - vt, "time_s": t, "target_speed_mps": vt, **latest}
        inp = {k: world.get(q, latest.get(q)) for k, q in m.INPUTS.items()}
        out = model.step(t, dict(inp)) or {}
        for k, val in inp.items():
            rows.append({"t": T0 + t, "k": k, "v": str(round(val, 3) if isinstance(val, float) else val)})
        for k, val in out.items():
            rows.append({"t": T0 + t, "k": k, "v": str(round(val, 3) if isinstance(val, float) else val)})
        brake = float(out.get(act.get("brake"), 0) or 0) if act.get("brake") else 0.0
        thr = float(out.get(act.get("throttle"), 0) or 0) if act.get("throttle") else 0.0
        if brake > 0 and act.get("cruise_off_on_brake", True):
            cruise = False
        if brake > 0:
            a = -DECEL_MAX * min(brake, 1.0)
        elif cruise:
            a = max(-CRUISE_ACC, min(CRUISE_ACC, (v_set - v) / 0.5))
        else:
            a = 3.0 * thr - 0.3          # coasting
        v = max(0.0, v + a * DT)
        x += v * DT
        xt += vt * DT
        min_gap = min(min_gap, xt - x)
        if xt - x <= 0 and not collided:
            collided = True
            rows.append({"t": T0 + t, "k": "sim/collision", "v": "1"})
            v = vt
        t = round(t + DT, 6)
    return rows, {"collision": collided, "min_gap_m": round(min_gap, 2), "final_speed_kmh": round(v * 3.6, 1)}


def plot(rows, sid, out, keys):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None
    ks = [k for k in keys if any(r["k"] == k for r in rows)][:4]
    if not ks:
        return None
    fig, axs = plt.subplots(len(ks), 1, figsize=(8, 1.8 * len(ks)), sharex=True)
    axs = axs if len(ks) > 1 else [axs]
    for ax, k in zip(axs, ks):
        pts = [(r["t"] - T0, criteria.num(r["v"])) for r in rows if r["k"] == k]
        pts = [(a, b) for a, b in pts if b is not None]
        if pts:
            ax.step([p[0] for p in pts], [p[1] for p in pts], where="post", linewidth=1.2)
        ax.set_ylabel(k.split("/")[-1], fontsize=8)
        ax.grid(alpha=0.3)
    axs[-1].set_xlabel("s")
    fig.suptitle(f"spec simulation {sid}", fontsize=9)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=90)
    plt.close(fig)
    return out


def run(req, only=None):
    ws = workspace(req)
    uc = next(iter(sorted(ws.glob("UC-*.md"))))
    errs, m, scs = check(ws, uc)
    if errs:
        print("\n".join(f"ERR  {e}" for e in errs))
        print(f"SPECSIM INVALID: {len(errs)} errors")
        return 2
    if only:
        scs = [s for s in scs if s["id"] in only]
    rd = ws / "05-spec-sim" / "run"
    rd.mkdir(parents=True, exist_ok=True)
    all_rows, marks, outcomes, t_off = [], [], {}, 0.0
    for s in scs:
        rows, oc = simulate(m, s)
        for r in rows:
            r["t"] += t_off
        marks += [{"t": T0 + t_off, "id": s["id"]}, {"t": T0 + t_off + float(s.get("duration_s", 20)) + DT, "id": "__end__"}]
        all_rows += rows
        outcomes[s["id"]] = oc
        plot([{**r, "t": r["t"] - t_off} for r in rows], s["id"], rd / "plots" / f"{s['id']}.png",
             list(m.OUTPUTS) + list(m.INPUTS))
        t_off += float(s.get("duration_s", 20)) + 10
    (rd / "zenoh.jsonl").write_text("".join(json.dumps(r) + "\n" for r in all_rows))
    (rd / "marks.jsonl").write_text("".join(json.dumps(x) + "\n" for x in marks))
    res, not_run = criteria.judge(uc, rd)
    verd = {}
    for r in res:
        verd.setdefault(r["mark"], []).append(r["verdict"])
    sc = {}
    for s in scs:
        vs = verd.get(s["id"], [])
        bad_coll = outcomes[s["id"]]["collision"] and not s.get("collision_expected")
        sc[s["id"]] = ("FAIL" if bad_coll or any(x != "PASS" for x in vs) else "PASS" if vs else "NO CRITERIA")
    md = [f"# Spec simulation — {req} ({uc.name})", "",
          "Reference model `05-spec-sim/model.py` in the deterministic longitudinal world of `specsim.py` "
          f"(dt {DT} s, max decel {DECEL_MAX} m/s²). Judge: the UC's own §13 `nivi-criteria`.", "",
          "| scenario | verdict | collision | min gap m | final km/h | criteria |", "|---|---|---|---|---|---|"]
    for s in scs:
        oc = outcomes[s["id"]]
        md.append(f"| {s['id']} | **{sc[s['id']]}** | {'YES' if oc['collision'] else 'no'} | {oc['min_gap_m']} | "
                  f"{oc['final_speed_kmh']} | {len(verd.get(s['id'], []))} |")
    md += ["", "## Criteria", "", "| scenario | criterion | req | check | verdict | evidence |", "|---|---|---|---|---|---|"]
    md += [f"| {r['mark']} | {r['criterion']} | {r['req']} | {r['check']} | **{r['verdict']}** | {r['evidence']} |"
           for r in res]
    md += ["", f"Criteria with no simulated scenario: {', '.join(not_run) or '-'}", ""]
    cov = scenarios.coverage(sc, scs)
    if cov:
        md += ["## Operating-domain coverage", "", cov]
    md += ["## Plots", ""] + [f"![{s['id']}](plots/{s['id']}.png)" for s in scs if (rd / "plots" / f"{s['id']}.png").exists()]
    (rd / "report.md").write_text("\n".join(md) + "\n")
    (rd / "report.json").write_text(json.dumps({"scenarios": sc, "outcomes": outcomes, "criteria": res,
                                                "not_run": not_run}, indent=1))
    ok = sc and all(v == "PASS" for v in sc.values())
    print(f"SPECSIM {'PASS' if ok else 'FAIL'}: {sum(v == 'PASS' for v in sc.values())}/{len(sc)} scenarios PASS, "
          f"{len(res)} criteria checks -> {rd / 'report.md'}")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("run"); p.add_argument("req"); p.add_argument("--only", nargs="+")
    p = sp.add_parser("check"); p.add_argument("req")
    a = ap.parse_args()
    if a.cmd == "run":
        sys.exit(run(a.req, a.only))
    ws = workspace(a.req)
    errs, _, scs = check(ws, next(iter(sorted(ws.glob("UC-*.md")))))
    print("\n".join(f"ERR  {e}" for e in errs) + f"\nSPECSIM CHECK {'PASS' if not errs else 'FAIL'}: {len(scs)} scenarios")
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
