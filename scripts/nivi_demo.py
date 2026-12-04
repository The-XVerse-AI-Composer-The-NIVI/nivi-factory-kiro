#!/usr/bin/env python3
"""NIVI Factory, Kiro edition: the offline demo (no LLM, no X-Verse, no Docker; Python 3.10+ and PyYAML).

  python3 scripts/nivi_demo.py            install the bundled example (REQ-002) into nivi-work/, run the factory's
                                          own Phase A checks and the spec simulation on it, print the measured KPIs
  python3 scripts/nivi_demo.py --kpi      only the measured KPIs of the two real requests (evidence/)

What it shows: the deterministic half of the factory. A language model writes and reviews the use case; these scripts
decide whether it is good enough (format, cross-references, round trip, budget, executable criteria, and the UC's own
acceptance criteria judged on a reference model). Exit 0 = every check passed.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOME / "scripts"))
import nivi_paths  # noqa: E402

EX = HOME / "examples" / "hpc"
REQ = "REQ-002"


def install():
    """examples/hpc -> <tryout>/hpc/specs/002-hpc and requests/REQ-002 (workspace path made absolute)."""
    ws = nivi_paths.TRYOUT / "hpc" / "specs" / "002-hpc"
    if not ws.exists():
        shutil.copytree(EX / "specs" / "002-hpc", ws)
    rq = HOME / "requests" / REQ
    rq.mkdir(parents=True, exist_ok=True)
    shutil.copy(EX / "request-REQ-002" / "request.md", rq / "request.md")
    st = (EX / "request-REQ-002" / "state.yaml").read_text()
    (rq / "state.yaml").write_text("\n".join(f"workspace: {ws}" if ln.startswith("workspace:") else ln
                                             for ln in st.splitlines()) + "\n")
    return ws


def run(title, args, ok=(0,)):
    print(f"\n== {title}\n$ {' '.join(str(a) for a in args)}")
    p = subprocess.run([sys.executable, *map(str, args)], cwd=HOME, capture_output=True, text=True)
    out = (p.stdout + p.stderr).strip().splitlines()
    for ln in out[-6:]:
        print("  " + ln)
    good = p.returncode in ok
    print(f"  -> {'PASS' if good else 'FAIL'} (exit {p.returncode})")
    return good


def kpis():
    print("\n== Measured impact: two real requests built by the factory (evidence/)")
    print(f"  {'request':<14}{'SYS':>5}{'SWR':>6}{'sessions':>10}{'USD':>9}{'lead h':>9}  system tests     defects (escaped H2)")
    for d in sorted((HOME / "evidence").glob("REQ-*")):
        k = json.loads((d / "kpi.json").read_text())
        sz, ef, lt = k.get("size") or {}, k.get("effort") or {}, k.get("lead_time_h") or {}
        print(f"  {d.name:<14}{sz.get('SYS', '?'):>5}{sz.get('SWR', '?'):>6}{ef.get('sessions_b', '?'):>10}"
              f"{ef.get('usd_b', '?'):>9}{lt.get('request_to_H2', '?'):>9}  {str(k.get('system_pass', '?')):<16} "
              f"{len(k.get('defects') or [])} ({k.get('escaped_H2', '?')})")
    print("  details: evidence/<REQ>/kpi.md · evidence/IMPACT.md")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kpi", action="store_true", help="only print the measured KPIs")
    a = ap.parse_args()
    if a.kpi:
        kpis()
        return 0
    ws = install()
    uc = ws / "UC-002-hpc.md"
    print(f"NIVI Factory (Kiro edition) offline demo · example {REQ}: {uc}")
    S = HOME / "scripts"
    results = [
        run("Lint: the fixed requirement format (errors fail, warnings are advice)", [S / "uc_tools.py", "lint", uc]),
        run("Check: cross-references, ECU catalogue, signals, teams", [S / "uc_tools.py", "check", uc]),
        run("Round trip: every block parses and re-renders identically", [S / "uc_tools.py", "roundtrip", uc]),
        run("Executable acceptance criteria (§13)", [S / "criteria.py", "lint", uc]),
        run("Spec simulation: the UC's own criteria judged on a reference model, before any code",
            [S / "specsim.py", "run", REQ]),
        # informational: this UC was approved over its size budget at H1 (recorded), so exit 1 is expected
        run("Budget (informational: approved over budget at H1, recorded)", [S / "uc_tools.py", "budget", uc], ok=(0, 1)),
    ]
    kpis()
    passed = sum(results)
    print(f"\nRESULT: {passed}/{len(results)} checks passed" + ("" if passed == len(results) else " -- see above"))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
