#!/usr/bin/env python3
"""NIVI Factory: request state, feature registry and approvals (design §19).

  new --type NEW|CHANGE|PROBLEM --feature SLUG --title T (--text T | --text-file F) [--uc UC-nnn]
  set REQ --state STATE [--step STEP] [--note N] [--workspace PATH] [--uc UC-nnn]
  show [REQ]            one request (default: the latest open one)
  list                  all requests
  approve REQ --gate H1|H2 --by NAME [--baseline TAG] [--version V]
  registry show | match "<free text>" | upsert --feature SLUG [--uc UC] [--title T] [--workspace P]
                [--state S] [--ecus a,b] [--signals x,y] [--uc-version V]
  next-uc               next free UC number (e.g. UC-001)
"""
import argparse
import os
import datetime as dt
import re
import sys
from pathlib import Path

import yaml

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1])
REQS = HOME / "requests"
REGISTRY = HOME / "registry" / "features.yaml"
STATES = ["intake", "clarifying", "specifying", "H1", "building", "verifying", "H2", "baselined", "promoted",
          "cancelled"]
TYPES = ["NEW", "CHANGE", "PROBLEM"]


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def load(p, default):
    return yaml.safe_load(p.read_text()) if p.exists() else default


def dump(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120))


def req_path(rid):
    return REQS / rid / "state.yaml"


def all_reqs():
    return sorted(p.parent.name for p in REQS.glob("REQ-*/state.yaml"))


def cmd_new(a):
    if a.type not in TYPES:
        sys.exit(f"type must be one of {TYPES}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,40}", a.feature):
        sys.exit("feature slug: lowercase letters, digits and '-' only")
    text = Path(a.text_file).read_text() if a.text_file else (a.text or "")
    n = max([int(r.split("-")[1]) for r in all_reqs()] or [0]) + 1
    rid = f"REQ-{n:03d}"
    d = REQS / rid
    d.mkdir(parents=True)
    (d / "request.md").write_text(f"# {rid} — {a.title}\n\nType: {a.type} · feature: {a.feature} · {now()}\n\n"
                                  f"## Original request (verbatim)\n\n{text}\n")
    st = {"id": rid, "type": a.type, "feature": a.feature, "title": a.title, "uc": a.uc, "created": now(),
          "state": "intake", "step": "0-triage", "workspace": None, "approvals": [],
          "history": [{"at": now(), "state": "intake", "step": "0-triage", "note": "created"}]}
    dump(d / "state.yaml", st)
    print(rid)


def cmd_set(a):
    p = req_path(a.req)
    st = load(p, None) or sys.exit(f"unknown request {a.req}")
    if a.state:
        if a.state not in STATES:
            sys.exit(f"state must be one of {STATES}")
        st["state"] = a.state
    if a.step:
        st["step"] = a.step
    for k in ("workspace", "uc"):
        if getattr(a, k):
            st[k] = getattr(a, k)
    st["history"].append({"at": now(), "state": st["state"], "step": st["step"], "note": a.note or ""})
    dump(p, st)
    print(f"{a.req}: {st['state']} / {st['step']}")


def latest_open():
    for rid in reversed(all_reqs()):
        if load(req_path(rid), {}).get("state") not in ("promoted", "cancelled", "baselined"):
            return rid
    return None


def cmd_show(a):
    rid = a.req or latest_open()
    if not rid:
        print("no open request")
        return
    st = load(req_path(rid), {})
    print(yaml.safe_dump({k: v for k, v in st.items() if k != "history"}, sort_keys=False, allow_unicode=True))
    print("last steps:")
    for h in st.get("history", [])[-5:]:
        print(f"  {h['at']}  {h['state']:<11} {h['step']:<16} {h.get('note', '')}")


def cmd_list(_):
    rows = [load(req_path(r), {}) for r in all_reqs()]
    if not rows:
        print("no requests yet")
        return
    print(f"{'REQ':<8} {'TYPE':<8} {'FEATURE':<16} {'UC':<8} {'STATE':<11} {'STEP':<16} TITLE")
    for s in rows:
        print(f"{s['id']:<8} {s['type']:<8} {s['feature']:<16} {str(s.get('uc') or '-'):<8} {s['state']:<11} "
              f"{s['step']:<16} {s['title']}")


def cmd_approve(a):
    p = req_path(a.req)
    st = load(p, None) or sys.exit(f"unknown request {a.req}")
    st["approvals"].append({"gate": a.gate, "by": a.by, "at": now(), "baseline": a.baseline, "version": a.version})
    st["history"].append({"at": now(), "state": st["state"], "step": st["step"], "note": f"{a.gate} approved by {a.by}"})
    dump(p, st)
    if st.get("workspace"):
        ap = Path(st["workspace"]) / "approvals.md"
        if not ap.exists():
            ap.write_text("# Approvals\n\n| Gate | Request | Version | Baseline | Approved by | Date |\n|---|---|---|---|---|---|\n")
        with ap.open("a") as f:
            f.write(f"| {a.gate} | {a.req} | {a.version or '-'} | {a.baseline or '-'} | {a.by} | {now()} |\n")
    print(f"{a.req}: {a.gate} approved by {a.by}")


def cmd_registry(a):
    reg = load(REGISTRY, {"features": []})
    if a.action == "show":
        print(yaml.safe_dump(reg, sort_keys=False, allow_unicode=True))
    elif a.action == "match":
        words = set(re.findall(r"[a-z0-9_/]{3,}", (a.text or "").lower()))
        scored = []
        for f in reg["features"]:
            hay = " ".join([f.get("feature", ""), f.get("title", ""), f.get("uc", "") or "",
                            " ".join(f.get("ecus", [])), " ".join(f.get("signals", []))]).lower()
            score = sum(1 for w in words if w in hay)
            if score:
                scored.append((score, f))
        for score, f in sorted(scored, key=lambda x: -x[0]):
            print(f"{score}\t{f['feature']}\t{f.get('uc')}\tv{f.get('uc_version') or '-'}\t{f.get('state')}\t{f.get('title')}")
        if not scored:
            print("no matching feature (likely NEW)")
    elif a.action == "upsert":
        f = next((x for x in reg["features"] if x["feature"] == a.feature), None)
        if not f:
            f = {"feature": a.feature, "created": now()}
            reg["features"].append(f)
        for k in ("uc", "title", "workspace", "state", "uc_version"):
            if getattr(a, k):
                f[k] = getattr(a, k)
        if a.ecus:
            f["ecus"] = [e.strip() for e in a.ecus.split(",") if e.strip()]
        if a.signals:
            f["signals"] = [s.strip() for s in a.signals.split(",") if s.strip()]
        f["updated"] = now()
        dump(REGISTRY, reg)
        print(f"registry: {a.feature} updated")


def cmd_settings(a):
    """The request's modes (v0.8.1): flow, autonomy and the ECU inventory (new / existing per ECU), asked in interview
    round 1; v0.22: clone source (autoverse | vnext), Phase B budget (M tokens) and Studio runs (ask | auto). Read by /nivi, phaseb.py and the board. Without options: print them."""
    f = REQS / a.req / "settings.yaml"
    s = load(f, {}) or {}
    if not (a.flow or a.autonomy or a.ecu or a.source or a.budget_m is not None or a.studio_runs or a.reference):
        print(yaml.safe_dump(s, sort_keys=False) if s else "(no settings: the factory defaults in config.yaml apply)")
        return
    if a.flow:
        st = load(req_path(a.req), {})
        ws = st.get("workspace")
        if ws and (Path(ws) / "10-teams" / "packages.yaml").exists() and a.flow != s.get("flow"):
            sys.exit("the flow is fixed once the software design (step 5) has started")
        s["flow"] = a.flow
    if a.autonomy:
        s["autonomy"] = a.autonomy
    if a.source:                               # v0.22: where the try-out clones come from
        s["source"] = a.source
    if a.budget_m is not None:                 # v0.22: Phase B context budget in M tokens
        s["budget_m"] = a.budget_m
    if a.studio_runs:                          # v0.22: ask the PO before each Studio run, or run them unattended
        s["studio_runs"] = a.studio_runs
    for d in a.reference or []:                # v0.22: PO reference folders (read-only input, distilled at the harvest)
        d = str(Path(d).expanduser().resolve())
        if not Path(d).is_dir():
            sys.exit(f"--reference {d}: not a folder")
        s.setdefault("references", [])
        if d not in s["references"]:
            s["references"].append(d)
    for e in a.ecu or []:                      # --ecu score-adas=existing --ecu radar-ecu=new
        name, _, kind = e.partition("=")
        if kind not in ("new", "existing", "modified"):
            sys.exit(f"--ecu {e}: use <ecu>=new|modified|existing")
        s.setdefault("ecus", {})[name] = kind
    s.update({"set_by": a.by, "at": now()})
    dump(f, s)
    print(f"{a.req}: " + ", ".join(f"{k} {v}" for k, v in s.items() if k not in ("set_by", "at")))


def cmd_next_uc(_):
    reg = load(REGISTRY, {"features": []})
    nums = [int(f["uc"].split("-")[1]) for f in reg["features"] if f.get("uc")]
    print(f"UC-{(max(nums or [0]) + 1):03d}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("new"); p.add_argument("--type", required=True); p.add_argument("--feature", required=True)
    p.add_argument("--title", required=True); p.add_argument("--text"); p.add_argument("--text-file"); p.add_argument("--uc")
    p = sp.add_parser("set"); p.add_argument("req"); p.add_argument("--state"); p.add_argument("--step")
    p.add_argument("--note"); p.add_argument("--workspace"); p.add_argument("--uc")
    p = sp.add_parser("show"); p.add_argument("req", nargs="?")
    sp.add_parser("list")
    p = sp.add_parser("approve"); p.add_argument("req"); p.add_argument("--gate", required=True, choices=["H1", "H2"])
    p.add_argument("--by", required=True); p.add_argument("--baseline"); p.add_argument("--version")
    p = sp.add_parser("registry"); p.add_argument("action", choices=["show", "match", "upsert"]); p.add_argument("text", nargs="?")
    for k in ("--feature", "--uc", "--title", "--workspace", "--state", "--ecus", "--signals", "--uc-version"):
        p.add_argument(k)
    sp.add_parser("next-uc")
    p = sp.add_parser("settings"); p.add_argument("req"); p.add_argument("--flow", choices=["company", "increments"])
    p.add_argument("--autonomy", choices=["human", "autonomous"]); p.add_argument("--ecu", action="append")
    p.add_argument("--source", choices=["autoverse", "vnext"],
                   help="try-out clones from the autoverse checkout (config base_branch) or the vNext workspace's pinned repos")
    p.add_argument("--budget-m", type=float, help="Phase B context budget, M tokens")
    p.add_argument("--studio-runs", choices=["ask", "auto"], help="ask the PO before each Studio run (desktop takeover)")
    p.add_argument("--reference", action="append", help="a PO reference folder (read-only input; the harvest distils it)")
    p.add_argument("--by", default="interview")
    a = ap.parse_args()
    {"new": cmd_new, "set": cmd_set, "show": cmd_show, "list": cmd_list, "approve": cmd_approve,
     "registry": cmd_registry, "next-uc": cmd_next_uc, "settings": cmd_settings}[a.cmd](a)


if __name__ == "__main__":
    main()
