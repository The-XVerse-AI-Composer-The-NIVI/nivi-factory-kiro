#!/usr/bin/env python3
"""NIVI Factory v0.19: certified ECU platforms — a versioned middleware + OS baseline that features build on.

A platform (e.g. S-CORE on Linux x86_64, S-CORE on QNX x86_64 in QEMU) is defined once in
platforms/<id>/platform.yaml (components = repo + path globs, owned by platform teams; the image name; the
certification suite) and released in immutable versions platforms/<id>/versions/<v>.yaml. A feature PINS one version
and normally adds only app packages. When a feature needs the middleware to change, the change is a PLATFORM CHANGE:
a new candidate version (never an edit of a released one, never a re-tag of an existing image), built and
re-certified once — the platform suite plus every feature already on the platform — and released by the PO only.

  list                                 platforms, versions, status, consumers
  show ID [--version V]                definition + one version
  impact REQ [--json]                  does the feature change a platform? From the UC (SYS with IT (Implementation Team) sw-xverse-platform
                                       on a platform ECU) and, once they exist, the packages (owned paths that match a
                                       platform component). One line for the H1 pack + details.
  pin REQ [--platform ID --version V]  pin the feature to a version (default: every platform of its ECUs, latest
                                       released): <ws>/04-readiness/platforms.yaml; the feature becomes a consumer
  propose REQ                          for each impacted platform: candidate version <next> (from the pinned one) with
                                       the change list; the feature is re-pinned to the candidate
  certify ID V [--dry-run]             run the platform suite, then every consumer's re-certification commands
                                       (placeholders {req} {ws} {ref} {scripts} {out}); evidence under versions/<v>/
  release ID V --by NAME               PO only (refused for the autonomous policy): candidate -> released, LATEST
  check REQ                            for Phase B (B2): packages that change platform components without a
                                       candidate of this request -> errors

Statuses: defined (recipe only, not built) · baseline (in use, no factory certification) · candidate · certified
(suite green, not released) · released · retired.
"""
import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1])
PLAT = HOME / "platforms"
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
AUTONOMOUS = re.compile(r"autonomous", re.I)
ORDER = ["defined", "baseline", "candidate", "certified", "released", "retired"]


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def platforms():
    return {p.parent.name: yaml.safe_load(p.read_text()) for p in sorted(PLAT.glob("*/platform.yaml"))}


def versions(pid):
    vs = [yaml.safe_load(f.read_text()) for f in (PLAT / pid / "versions").glob("*.yaml")]
    return sorted(vs, key=lambda v: [int(x) for x in re.findall(r"\d+", str(v["version"]))])


def version(pid, v):
    f = PLAT / pid / "versions" / f"{v}.yaml"
    if not f.exists():
        sys.exit(f"{pid}: no version {v} ({', '.join(str(x['version']) for x in versions(pid))})")
    return yaml.safe_load(f.read_text())


def save_version(pid, v):
    f = PLAT / pid / "versions" / f"{v['version']}.yaml"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(yaml.safe_dump(v, sort_keys=False, allow_unicode=True, width=120))


def latest_usable(pid):
    vs = [v for v in versions(pid) if v["status"] in ("released", "baseline")]
    rel = [v for v in vs if v["status"] == "released"]
    return (rel or vs or [None])[-1]


def req_ws(req):
    rs = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text())
    return rs, Path(rs["workspace"]).expanduser()


def uc_of(ws):
    return next(iter(sorted(ws.glob("UC-*.md"))), None)


def pins(ws):
    f = ws / "04-readiness" / "platforms.yaml"
    return (yaml.safe_load(f.read_text()) or {}) if f.exists() else {}


def save_pins(ws, p):
    f = ws / "04-readiness" / "platforms.yaml"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("# platform pins of this feature (nivi_platform.py; v0.19)\n" + yaml.safe_dump(p, sort_keys=False))


def match(path, globs):
    return any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch(path, g.rstrip("/") + "/**") or
               path.startswith(g.rstrip("*").rstrip("/") + "/") and g.endswith("/**") or path == g.rstrip("/")
               for g in globs)


def comp_of(defn, repo, path):
    for c in defn.get("components", []):
        if c.get("repo") == repo and match(path.rstrip("/") if not path.endswith("/") else path + "x", c["paths"]):
            return c["name"]
        if c.get("repo") == repo and path.endswith("/") and any(g.startswith(path) for g in c["paths"]):
            return c["name"]
    return None


# ───────────── impact

def impact(req):
    _, ws = req_ws(req)
    uc = uc_of(ws)
    out = {}
    blocks = []
    if uc:
        import uc_tools
        blocks = [b for b in uc_tools.parse(uc)["blocks"] if b["kind"] == "SYS"]
    pk_f = ws / "10-teams" / "packages.yaml"
    pk = (yaml.safe_load(pk_f.read_text()) or {}).get("packages", []) if pk_f.exists() else []
    for pid, d in platforms().items():
        ecus = set(d.get("ecus", []))
        import uc_tools
        sys_hits = sorted({s for p in pk if p.get("ecu") in ecus and p.get("team") in uc_tools.TEAMS
                           for s in p.get("sys", [])} |      # v0.19.23: from the architect's allocation
                          {b["id"] for b in blocks          # old UCs: the platform tag on the SYS
                           if b["attrs"].get("ART", "").strip("` ") == "sw-xverse-platform"
                           and b["attrs"].get("ECU", "").strip("` ") in ecus})
        pkg_hits = {}
        for p in pk:
            for op in p.get("owned_paths", []):
                c = comp_of(d, p.get("repo"), op)
                if c:
                    pkg_hits.setdefault(p["key"], set()).add(c)
        uses = bool(ecus & {b["attrs"].get("ECU", "").strip("` ") for b in blocks}) or any(
            p.get("ecu") in ecus for p in pk)
        if not uses and not sys_hits and not pkg_hits:
            continue
        pin = (pins(ws).get(pid) or {}).get("version")
        base = pin or (latest_usable(pid) or {}).get("version")
        out[pid] = {"uses": uses, "pinned": pin, "base": base, "changes": bool(sys_hits or pkg_hits),
                    "sys": sys_hits, "packages": {k: sorted(v) for k, v in pkg_hits.items()}}
    return out


def impact_line(imp):
    if not imp:
        return "platform: none of the feature's ECUs runs on a registered platform"
    parts = []
    for pid, x in imp.items():
        if x["changes"]:
            comps = sorted({c for v in x["packages"].values() for c in v})
            parts.append(f"changes platform {pid} v{x['base']} → candidate (SYS {', '.join(x['sys']) or '-'}; "
                         f"components {', '.join(comps) or 'from the SYS, packages not cut yet'})")
        else:
            parts.append(f"platform {pid} unchanged (v{x['base']})")
    return "; ".join(parts)


# ───────────── pin / propose

def pin(req, pid=None, ver=None, why="pin"):
    rs, ws = req_ws(req)
    p = pins(ws)
    targets = [pid] if pid else [k for k, x in impact(req).items() if x["uses"] or x["changes"]]
    for t in targets:
        v = ver or (latest_usable(t) or {}).get("version")
        if not v:
            print(f"{t}: no released or baseline version to pin (status of its versions: "
                  f"{', '.join(str(x['version']) + ' ' + x['status'] for x in versions(t)) or 'none'})")
            continue
        vv = version(t, v)
        p[t] = {"version": str(v), "status": vv["status"], "pinned": now(), "why": why}
        cons = vv.setdefault("consumers", [])
        if req not in [c["req"] for c in cons]:
            cons.append({"req": req, "feature": rs["feature"], "since": now()})
            save_version(t, vv)
        print(f"{req}: pinned {t} v{v} ({vv['status']})")
    save_pins(ws, p)
    return p


def next_version(pid, base):
    vs = [str(v["version"]) for v in versions(pid)]
    major, minor = (base.split(".") + ["0"])[:2]
    n = int(minor) + 1
    while f"{major}.{n}" in vs:
        n += 1
    return f"{major}.{n}"


def propose(req):
    rs, ws = req_ws(req)
    imp = impact(req)
    made = []
    for pid, x in imp.items():
        if not x["changes"]:
            continue
        mine = [v for v in versions(pid) if v["status"] == "candidate" and v.get("by_request") == req]
        if mine:
            cand = mine[-1]
        else:
            base = x["base"]
            d = platforms()[pid]
            cand = {"version": next_version(pid, base), "status": "candidate", "created": now(), "from": base,
                    "by_request": req, "feature": rs["feature"],
                    "image_tag": f"{d.get('image', {}).get('name', 'xverse-platform/' + pid)}:"
                                 f"{next_version(pid, base)}",
                    "refs": {}, "changes": [], "certification": {"status": "not run"}, "consumers": []}
        cand["changes"] = [{"sys": x["sys"], "packages": x["packages"]}]
        save_version(pid, cand)
        p = pins(ws)
        p[pid] = {"version": cand["version"], "status": "candidate", "pinned": now(),
                  "why": f"platform change by {req}", "from": cand["from"]}
        save_pins(ws, p)
        made.append(f"{pid} v{cand['from']} → v{cand['version']} (candidate)")
    print("\n".join(made) or "no platform change: nothing to propose")
    return made


# ───────────── certification and release

def fill(cmd, **kw):
    for k, v in kw.items():
        cmd = cmd.replace("{" + k + "}", str(v))
    return cmd


def run_cmd(cmd, log, timeout=7200):
    with open(log, "w") as fh:
        p = subprocess.run(cmd, shell=True, stdout=fh, stderr=subprocess.STDOUT, timeout=timeout)
    return p.returncode


def certify(pid, ver, dry=False):
    d = platforms()[pid]
    v = version(pid, ver)
    if v["status"] not in ("candidate", "certified", "baseline"):
        sys.exit(f"{pid} v{ver} is {v['status']}: only a candidate (or a baseline, to certify it) is certified")
    out = PLAT / pid / "versions" / str(ver)
    out.mkdir(parents=True, exist_ok=True)
    cert = d.get("certification") or {}
    ref = v.get("ref") or (f"nivi/{v['feature']}" if v.get("feature") else "HEAD")
    steps = [("suite", c.get("name", f"suite-{i}"), fill(c["cmd"], scripts=SCRIPTS, ref=ref, out=out, version=ver,
                                                          req=v.get("by_request", ""), platform=pid))
             for i, c in enumerate(cert.get("suite", []))]
    consumers = {c["req"] for vv in versions(pid) for c in vv.get("consumers", []) if vv["status"] != "retired"}
    consumers.discard(v.get("by_request"))
    for creq in sorted(consumers):
        try:
            _, cws = req_ws(creq)
        except FileNotFoundError:
            continue
        for i, c in enumerate(cert.get("consumer", [])):
            steps.append(("consumer", f"{creq}:{c.get('name', i)}",
                          fill(c["cmd"], scripts=SCRIPTS, ref=ref, out=out / creq, version=ver, req=creq, ws=cws,
                               platform=pid)))
    if dry:
        for kind, name, cmd in steps:
            print(f"[{kind}] {name}: {cmd}")
        print(f"{len(steps)} steps ({len(consumers)} consumer features re-certified)")
        return 0
    res = []
    for kind, name, cmd in steps:
        log = out / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', name)}.log"
        (out / name.split(":")[0]).mkdir(parents=True, exist_ok=True) if kind == "consumer" else None
        rc = run_cmd(cmd, log)
        res.append({"kind": kind, "name": name, "cmd": cmd, "rc": rc, "log": str(log)})
        print(f"[{kind}] {name}: {'PASS' if rc == 0 else 'FAIL'} ({log})")
    ok = bool(res) and all(r["rc"] == 0 for r in res)
    v["certification"] = {"status": "PASS" if ok else "FAIL", "at": now(), "steps": res,
                          "consumers": sorted(consumers)}
    if ok and v["status"] == "candidate":
        v["status"] = "certified"
    save_version(pid, v)
    print(f"CERTIFY {pid} v{ver}: {'PASS' if ok else 'FAIL'} ({len(res)} steps)")
    return 0 if ok else 1


def release(pid, ver, by):
    if AUTONOMOUS.search(by):
        sys.exit("a platform release is a PO decision: the autonomous policy may not release a platform version")
    v = version(pid, ver)
    if v["status"] != "certified":
        sys.exit(f"{pid} v{ver} is {v['status']}: certify it first (nivi_platform.py certify {pid} {ver})")
    v.update(status="released", released=now(), released_by=by)
    save_version(pid, v)
    (PLAT / pid / "LATEST").write_text(str(ver) + "\n")
    print(f"{pid} v{ver} released by {by}")


def check(req):
    """Phase B (B2): a package that changes platform components needs a candidate version of this request."""
    _, ws = req_ws(req)
    p = pins(ws)
    errs = []
    if not p:
        return errs       # a request from before v0.19 (no pins): not enforced
    for pid, x in impact(req).items():
        if not x["packages"]:
            continue
        pv = p.get(pid) or {}
        ok = pv.get("status") == "candidate" and any(
            v.get("by_request") == req and str(v["version"]) == str(pv.get("version")) for v in versions(pid))
        if not ok:
            for k, comps in x["packages"].items():
                errs.append(f"package {k} changes platform {pid} ({', '.join(comps)}) but the feature is pinned to "
                            f"v{pv.get('version', '?')} without a platform change: `nivi_platform.py propose {req}` (PO "
                            "decision at H1), or move the change into an app package")
    return errs


# ───────────── CLI

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("list")
    p = sp.add_parser("show"); p.add_argument("id"); p.add_argument("--version")
    p = sp.add_parser("impact"); p.add_argument("req"); p.add_argument("--json", action="store_true")
    p = sp.add_parser("pin"); p.add_argument("req"); p.add_argument("--platform"); p.add_argument("--version")
    p = sp.add_parser("propose"); p.add_argument("req")
    p = sp.add_parser("certify"); p.add_argument("id"); p.add_argument("version"); p.add_argument("--dry-run", action="store_true")
    p = sp.add_parser("release"); p.add_argument("id"); p.add_argument("version"); p.add_argument("--by", required=True)
    p = sp.add_parser("check"); p.add_argument("req")
    a = ap.parse_args()
    if a.cmd == "list":
        for pid, d in platforms().items():
            print(f"{pid}: {d.get('title', '')}")
            for v in versions(pid):
                cons = ", ".join(c["req"] for c in v.get("consumers", [])) or "-"
                print(f"  v{v['version']:<6} {v['status']:<10} image {v.get('image_tag', '-')}  consumers {cons}")
    elif a.cmd == "show":
        print(yaml.safe_dump(platforms()[a.id], sort_keys=False, allow_unicode=True))
        if a.version:
            print(yaml.safe_dump(version(a.id, a.version), sort_keys=False, allow_unicode=True))
    elif a.cmd == "impact":
        imp = impact(a.req)
        if a.json:
            print(json.dumps(imp, indent=1))
        else:
            print(impact_line(imp))
            for pid, x in imp.items():
                for k, c in x["packages"].items():
                    print(f"  {pid}: package {k} -> {', '.join(c)}")
    elif a.cmd == "pin":
        pin(a.req, a.platform, a.version)
    elif a.cmd == "propose":
        propose(a.req)
    elif a.cmd == "certify":
        sys.exit(certify(a.id, a.version, a.dry_run))
    elif a.cmd == "release":
        release(a.id, a.version, a.by)
    elif a.cmd == "check":
        errs = check(a.req)
        print("\n".join(f"ERR  {e}" for e in errs) + f"\nPLATFORM CHECK {'PASS' if not errs else 'FAIL'}")
        sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
