#!/usr/bin/env python3
"""NIVI Factory v0.19.8: deploy the RELEASE CANDIDATE onto the existing X-Verse vECUs before the system tests (B14).

Why (PO, 2026-11-10): the live run must test what H2 approves. Before v0.19.8 B14 drove whatever happened to be
deployed in the X-Verse workspace (v0.26, constitution v1.12 rule 0). Constitution 3a/3b/3c: everything stays local (Pi unreachable), the deploy is a working-tree
patch with undo (no commit, no stash), ECUs are built with the user's own tooling (binaries, not images) and
restarted; an image change (a platform component) is never done here: that is a platform candidate and a PO decision.

  plan   REQ [--json]     rebuild 50-delivery (delivery.py build), then per repo: is the X-Verse workspace at the release
                          candidate (rc), at its base (base), or something else (other: an older delivery or own
                          edits); the factory deliveries still applied (from patches/<feature>/APPLIED) and their undo
                          commands; the ECUs to rebuild/restart with their recipes (config.yaml
                          liverun.ecu_runtime.<ecu>.deploy); image changes and ECUs without a recipe (PO)
  apply  REQ --by NAME [--manual ECU…]  the PO's decision: undo the older factory deliveries (newest first, their own undo
                          scripts), deploy.sh apply of the release candidate, then each changed ECU's recipe;
                          writes <ws>/30-system-verification/deployed-rc.json (release candidate commits, ECUs, log)
  status REQ              deployed-rc.json + the per-repo state now
  undo   REQ              deploy.sh undo of the release candidate (the older deliveries are not re-applied)

Exit codes: 0 ok · 2 refused (Pi reachable, own edits, image change, no recipe) · 3 applied, the PO must restart
ECUs by hand (run_autoverse.py supervises the stack; then `rcdeploy.py restarted REQ --by NAME`) · 1 failed.
"""
import argparse
import datetime as dt
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import yaml
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402  (v0.20: portable paths)

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1])
CFG = yaml.safe_load((HOME / "config.yaml").read_text())
SCRIPTS = Path(__file__).resolve().parent
AUTOVERSE = nivi_paths.AUTOVERSE
PI = ("172.31.42.22", 22)
IMAGE_PATHS = re.compile(r"(^|/)(Dockerfile|docker-compose\.ya?ml|deployment/[^/]+/docker_setup/(Dockerfile|BUILD\.bazel|"
                         r"docker-compose\.ya?ml))$")


def sh(cmd, cwd=None, timeout=1800, check=False):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                       shell=isinstance(cmd, str))
    if check and p.returncode:
        raise SystemExit(f"failed: {cmd}\n{(p.stdout + p.stderr)[-1500:]}")
    return p


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def pi_reachable():
    try:
        with socket.create_connection(PI, timeout=3):
            return True
    except OSError:
        return False


def req(r):
    rs = yaml.safe_load((HOME / "requests" / r / "state.yaml").read_text())
    return rs["feature"], Path(rs["workspace"]).expanduser()


def blob(repo_dir, rev, path):
    p = subprocess.run(["git", "-C", str(repo_dir), "show", f"{rev}:{path}"], capture_output=True)
    return p.stdout if p.returncode == 0 else None


def target_dir(man, m):
    """v0.26 (P-003): a repo's deploy folder = manifest deploy_root (the new X-Verse workspace) / target; an older
    manifest (no deploy_root) has targets relative to an autoverse checkout."""
    root = Path(man["deploy_root"]) if man.get("deploy_root") else AUTOVERSE
    return root if m["target"] in ("autoverse-root", ".") and not man.get("deploy_root") else root / m["target"]


def local_patches(man, repos_files):
    """v0.26: the PO's own local fixes kept as patch files in the workspace (config vnext.local_patches) that are applied
    in a repo of this delivery and touch its files: offered for take-off at B14-deploy, put back by undo.
    -> [{"patch", "repo", "dir", "files"}]"""
    if not man.get("deploy_root"):
        return []
    root, out = Path(man["deploy_root"]), []
    globs = ((CFG.get("vnext") or {}).get("local_patches")) or []
    for f in sorted({x for g in globs for x in root.glob(g) if x.is_file()}):
        touched = {ln[6:].strip() for ln in f.read_text(errors="replace").splitlines() if ln.startswith("+++ b/")}
        for name, (d, files) in repos_files.items():
            hit = sorted(touched & set(files))
            if hit and (d / ".git").exists() and subprocess.run(
                    ["git", "-C", str(d), "apply", "-R", "--check", str(f)], capture_output=True).returncode == 0:
                out.append({"patch": str(f), "repo": name, "dir": str(d), "files": hit})
    return out


def repo_state(m, name, files, man=None):
    """rc / base / other for one repo of the delivery, file by file against the deploy folder's working tree."""
    tgt = target_dir(man or {}, m)
    clone = Path(m["clone"])
    n = {"rc": 0, "base": 0, "other": []}
    for f in files:
        live = (tgt / f).read_bytes() if (tgt / f).is_file() else None
        rc, base = blob(clone, m["tested_tip"], f), blob(clone, m["fork_point"], f)
        if live == rc:
            n["rc"] += 1
        elif live == base:
            n["base"] += 1
        else:
            n["other"].append(f)
    state = "rc" if n["rc"] == len(files) else "base" if n["base"] == len(files) else "other"
    return state, n


def applied_stack(feature):
    """Factory deliveries still applied in the X-Verse, newest first, with their undo command (from APPLIED)."""
    f = HOME / "patches" / feature / "APPLIED"
    if not f.exists():
        return []
    stack = []
    for ln in f.read_text().splitlines():
        if re.search(r"undo of .*reverse-applied|ROLLED BACK|rc-deploy undo", ln):
            stack = []
            continue
        m = re.search(r"undo: (\S+/(?:deploy\.sh undo|rollback\.sh))", ln) or \
            re.search(r"undo: (\S+/deploy\.sh) undo", ln)
        if m and ("applied" in ln or ln.split(" ", 1)[1].startswith("+")):
            cmd = m.group(1) if m.group(1).endswith(("undo", "rollback.sh")) else m.group(1) + " undo"
            if all(x["undo"] != cmd for x in stack):     # one apply may be logged on two lines: one undo
                stack.append({"line": ln[:200], "undo": cmd})
    return list(reversed(stack))


def recipes():
    """ECU deploy recipes; v0.26: {scripts} and {autoverse} expand to this factory's scripts and the X-Verse tree."""
    sub = lambda c: c.replace("{scripts}", str(SCRIPTS)).replace("{autoverse}", str(AUTOVERSE))
    return {e: ([sub(c) for c in (v or {}).get("deploy")] if (v or {}).get("deploy") else None)
            for e, v in ((CFG.get("liverun") or {}).get("ecu_runtime") or {}).items()}


def installed_at(feature, tip):
    """The newest APPLIED line recording an install of `tip` (an app outside the X-Verse workspace, e.g. an APK on the
    cuttlefish), unless a later line undoes that install."""
    f = HOME / "patches" / feature / "APPLIED"
    hit = None
    for ln in (f.read_text().splitlines() if f.exists() else []):
        # v0.28.2 (REQ-002 B14): a VM image is installed by enrolment (hpc_release.py logs `RE-ENROLLED <ecu> on
        # .../hpc-release/<tip>[-suffix]`); a later enrolment of another image replaces it
        enrol = re.search(r"\bRE-ENROLLED\b", ln)
        if tip[:7] in ln and (re.search(r"\binstalled\b", ln) or enrol):
            hit = ln.strip()
        elif hit and enrol:
            hit = None
        elif hit and re.search(r"(apk|cluster).*(undo|uninstall|reverted|restored)", ln, re.I) and "undo:" not in ln:
            hit = None
    return hit


def plan(r, rebuild=True):
    feature, ws = req(r)
    if rebuild:
        sh([sys.executable, str(SCRIPTS / "delivery.py"), "build", r], check=True, timeout=1800)
    d = ws / "50-delivery"
    man = yaml.safe_load((d / "manifest.yaml").read_text())
    pk = yaml.safe_load((ws / "10-teams" / "packages.yaml").read_text())["packages"]
    ecus_of = {}
    for p in pk:
        ecus_of.setdefault(p["repo"], set()).add(p["ecu"])
    repos, ecus, image, outside, repos_files = {}, {}, [], {}, {}
    for name, m in (man.get("repos") or {}).items():
        if not (target_dir(man, m) / ".git").exists():
            # not part of the X-Verse workspace (e.g. the cluster app, shipped as an APK): deploy.sh --skip; it is at
            # the release candidate when APPLIED records an install of the tested tip, else its ECU installs it
            inst = installed_at(feature, m["tested_tip"])
            outside[name] = {"ecus": sorted(ecus_of.get(name, {name})), "installed": inst, "target": m["target"]}
            if not inst:
                for e in outside[name]["ecus"]:
                    ecus.setdefault(e, []).append(name)
            continue
        slug = Path(m["combined"]).stem
        files = [x for x in (d / ".deploy" / "files" / f"{slug}.txt").read_text().split() if x]
        st, n = repo_state(m, name, files, man)
        repos_files[name] = (target_dir(man, m), files)
        repos[name] = {"state": st, "files": len(files), "at_rc": n["rc"], "at_base": n["base"],
                       "other": n["other"][:20], "tested_tip": m["tested_tip"], "target": m["target"]}
        if st != "rc":
            for e in ecus_of.get(name, {name}):
                ecus.setdefault(e, []).append(name)
            image += [f"{name}: {f}" for f in files if IMAGE_PATHS.search(f) and
                      (target_dir(man, m) / f).is_file() and blob(Path(m["clone"]), m["tested_tip"], f) !=
                      (target_dir(man, m) / f).read_bytes()]
    rec = recipes()
    return {"req": r, "feature": feature, "delivery": str(d), "repos": repos,
            "deployed_rc": all(x["state"] == "rc" for x in repos.values())
            and all(v["installed"] for v in outside.values()), "outside": outside,
            "stack": applied_stack(feature), "ecus": {e: {"repos": v, "recipe": rec.get(e)} for e, v in ecus.items()},
            "no_recipe": sorted(e for e in ecus if not rec.get(e)), "image_changes": image,
            "release_candidate": {k: v["tested_tip"] for k, v in repos.items()},
            "deploy_root": man.get("deploy_root") or str(AUTOVERSE),
            "local_patches": local_patches(man, {k: v for k, v in repos_files.items() if repos[k]["state"] != "rc"})}


def summary(pl):
    out = [f"Release candidate deploy plan for {pl['req']} ({pl['delivery']})"]
    for k, v in pl["repos"].items():
        out.append(f"  {k}: {v['state']} ({v['at_rc']}/{v['files']} files at the release candidate)")
    for k, v in pl.get("outside", {}).items():
        out.append(f"  {k}: not in {pl.get('deploy_root', 'the X-Verse')} (left out of deploy.sh); " +
                   (f"release candidate installed: {v['installed']}" if v["installed"] else
                    f"ECU {', '.join(v['ecus'])} must install the release candidate"))
    if pl["deployed_rc"]:
        out.append(f"  {pl.get('deploy_root', 'the X-Verse')} already runs the release candidate: nothing to deploy")
        return "\n".join(out)
    for x in pl.get("local_patches", []):
        out.append(f"  your local patch {Path(x['patch']).name} ({x['repo']}: {', '.join(x['files'][:4])}): taken off "
                   "for the run, put back by `rcdeploy.py undo` (recorded)")
    out.append("  older factory deliveries to undo first: " + (", ".join(x["undo"] for x in pl["stack"]) or "none"))
    for e, v in pl["ecus"].items():
        out.append(f"  ECU {e}: rebuild/restart via " + ("; ".join(v["recipe"]) if v["recipe"] else "NO RECIPE (PO)"))
    if pl["image_changes"]:
        out.append("  IMAGE CHANGES (platform candidate, PO decision; not done by this tool): " +
                   ", ".join(pl["image_changes"][:6]))
    return "\n".join(out)


def log_applied(feature, line):
    f = HOME / "patches" / feature / "APPLIED"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a") as fh:
        fh.write(f"{now()} {line}\n")


def apply(r, by, manual=()):
    if re.search(r"autonomous", by, re.I):
        sys.exit("refused: deploying onto the PO's X-Verse is a PO decision (never the autonomous policy)")
    if pi_reachable():
        print("refused: the Pi is reachable (constitution 3a)")
        sys.exit(2)
    pl = plan(r)
    print(summary(pl))
    if pl["deployed_rc"]:
        return write_rc(r, pl, [], by)
    missing = [e for e in pl["no_recipe"] if e not in manual]
    if missing or pl["image_changes"]:
        print("refused: " + (f"ECUs without a deploy recipe: {', '.join(missing)} (the PO may take them by hand: "
                             "--manual ECU ...). " if missing else "")
              + ("the release candidate changes an ECU image: that is a platform candidate (PO decision)."
                 if pl["image_changes"] else ""))
        sys.exit(2)
    feature = pl["feature"]
    logs = []
    for x in pl["stack"]:                                       # newest first, each with its own recorded undo
        cmd = x["undo"]
        p = sh(cmd if cmd.endswith("rollback.sh") else cmd.replace(" undo", "") + " undo", timeout=600)
        logs.append({"step": f"undo {cmd}", "rc": p.returncode, "out": (p.stdout + p.stderr)[-800:]})
        if p.returncode:
            print(f"undo failed: {cmd}\n{(p.stdout + p.stderr)[-1500:]}")
            sys.exit(1)
    if pl["stack"]:
        log_applied(feature, f"rc-deploy undo of {len(pl['stack'])} older deliveries before the release candidate "
                             f"(by {by})")
        # v0.26.3: the undo changed the tree: measure again, else a repo that WAS at the release candidate (now undone)
        # would be skipped as "rc" and end up without it
        again = plan(r, rebuild=False)
        pl = {**pl, "repos": again["repos"], "local_patches": again["local_patches"]}
    off = take_off_local(feature, pl.get("local_patches", []), by)
    dep = Path(pl["delivery"]) / "deploy.sh"
    # deploy.sh matches --skip against the target column of deploy.list (v0.26.4: autoverse/<repo>, not the repo name)
    skip = [a for k, v in pl.get("outside", {}).items() for a in ("--skip", v.get("target", k))]   # never deployed into the X-Verse workspace
    # v0.25.15: a repo already at the release candidate (e.g. the PO checked out nivi/<feature>) is left out too;
    # deploy.sh would call it "already applied" and refuse the whole deploy
    skip += [a for k, v in (pl.get("repos") or {}).items() if v.get("state") == "rc" for a in ("--skip", v.get("target", k))]
    for step in ("check", "apply"):
        p = sh([str(dep), step, *skip], timeout=900)
        logs.append({"step": f"deploy.sh {step}", "rc": p.returncode, "out": (p.stdout + p.stderr)[-1500:]})
        if p.returncode:
            print(f"deploy.sh {step} failed:\n{(p.stdout + p.stderr)[-1500:]}")
            if step == "check":
                put_back_local(feature, off)
            if pl["stack"]:
                log_applied(feature, f"rc-deploy STOPPED after undoing {len(pl['stack'])} older deliveries: deploy.sh "
                                     f"{step} failed; the X-Verse is at the baseline for these files (by {by})")
            sys.exit(2 if step == "check" else 1)
    log_applied(feature, f"applied release candidate {pl['delivery']} (rc-deploy, by {by}); undo: {dep} undo")
    for e in manual:
        logs.append({"step": f"{e}: by hand (PO)", "rc": 0, "out": ""})
    manual_restart = []
    supervised = sh(["pgrep", "-f", "run_autoverse.py"]).returncode == 0
    for e, v in pl["ecus"].items():
        for cmd in v["recipe"] or []:
            if supervised and re.search(r"docker\s+(restart|stop|kill)\b", cmd):
                # 2026-11-10 incident: run_autoverse.py shuts the whole X-Verse down when a supervised container stops
                logs.append({"step": f"{e}: {cmd}", "rc": 0, "out": "NOT RUN: run_autoverse.py supervises the stack; "
                             "the PO restarts the stack (or the ECU) by hand"})
                print(f"{e}: {cmd} -> NOT RUN (run_autoverse.py supervises the stack: restart by hand)")
                manual_restart.append(e)
                continue
            p = sh(cmd, timeout=3600)
            logs.append({"step": f"{e}: {cmd}", "rc": p.returncode, "out": (p.stdout + p.stderr)[-1500:]})
            print(f"{e}: {cmd} -> rc {p.returncode}")
            if p.returncode:
                write_rc(r, pl, logs, by, ok=False)
                sys.exit(1)
    if manual_restart:
        write_rc(r, pl, logs, by, ok=False, restart=manual_restart)
        print(f"RESTART BY HAND: {', '.join(manual_restart)} (then `rcdeploy.py restarted {r}`)")
        return 3
    return write_rc(r, pl, logs, by)


def _local_file(feature):
    return HOME / "patches" / feature / "local-off.json"


def take_off_local(feature, items, by):
    """v0.26: reverse the PO's listed local patches (only after the PO's go at B14-deploy); recorded for the undo."""
    done = []
    for x in items:
        p = subprocess.run(["git", "-C", x["dir"], "apply", "-R", x["patch"]], capture_output=True, text=True)
        if p.returncode:
            print(f"local patch {x['patch']} could not be taken off in {x['dir']}: {p.stderr.strip()[-300:]}")
            put_back_local(feature, done)
            sys.exit(2)
        done.append(x)
        log_applied(feature, f"took off the PO's local patch {x['patch']} in {x['dir']} for the release candidate "
                             f"(by {by}); put back by rcdeploy.py undo")
    if done:
        _local_file(feature).write_text(json.dumps(done, indent=1))
    return done


def put_back_local(feature, items=None):
    f = _local_file(feature)
    if items is None:
        items = json.loads(f.read_text()) if f.exists() else []
    for x in reversed(items):
        p = subprocess.run(["git", "-C", x["dir"], "apply", x["patch"]], capture_output=True, text=True)
        log_applied(feature, f"put back the PO's local patch {x['patch']} in {x['dir']}: "
                             + ("ok" if p.returncode == 0 else f"FAILED ({p.stderr.strip()[-200:]}): re-apply by hand"))
    f.unlink(missing_ok=True)


def write_rc(r, pl, logs, by, ok=True, restart=()):
    _, ws = req(r)
    f = ws / "30-system-verification" / "deployed-rc.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"ok": ok, "at": now(), "by": by, "release_candidate": pl["release_candidate"],
                             "manual": [x["step"] for x in logs if x["step"].endswith("by hand (PO)")],
                             "restart_by_hand": list(restart),
                             "ecus": list(pl["ecus"]), "steps": logs}, indent=1))
    # v0.19.17: applied + built but waiting for the PO's restart is not a failure (the PO read "DEPLOY FAILED")
    word = "DEPLOYED" if ok else "APPLIED AND BUILT, WAITING FOR YOUR RESTART" if restart else "DEPLOY FAILED"
    print(f"{word}: release candidate -> {f}")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("plan"); p.add_argument("req"); p.add_argument("--json", action="store_true")
    p.add_argument("--no-build", action="store_true")
    p = sp.add_parser("apply"); p.add_argument("req"); p.add_argument("--by", required=True)
    p.add_argument("--manual", nargs="*", default=[], help="ECUs without a recipe that the PO deploys by hand")
    p = sp.add_parser("status"); p.add_argument("req")
    p = sp.add_parser("undo"); p.add_argument("req")
    p = sp.add_parser("restarted"); p.add_argument("req"); p.add_argument("--by", required=True)
    a = ap.parse_args()
    if a.cmd == "plan":
        pl = plan(a.req, rebuild=not a.no_build)
        print(json.dumps(pl, indent=1) if a.json else summary(pl))
    elif a.cmd == "apply":
        sys.exit(apply(a.req, a.by, a.manual))
    elif a.cmd == "status":
        _, ws = req(a.req)
        f = ws / "30-system-verification" / "deployed-rc.json"
        print(f.read_text() if f.exists() else "no release candidate deployed by rc-deploy")
        print(summary(plan(a.req, rebuild=False)))
    elif a.cmd == "restarted":            # the PO restarted the ECUs the tool could not restart (supervised stack)
        _, ws = req(a.req)
        f = ws / "30-system-verification" / "deployed-rc.json"
        d = json.loads(f.read_text())
        d.update(ok=True, restarted_by=a.by, restarted_at=now())
        f.write_text(json.dumps(d, indent=1))
        print(f"release candidate marked deployed ({', '.join(d.get('restart_by_hand', []))} restarted by {a.by})")
    elif a.cmd == "undo":
        feature, ws = req(a.req)
        dep = ws / "50-delivery" / "deploy.sh"
        p = sh([str(dep), "undo"], timeout=900)
        print((p.stdout + p.stderr)[-1500:])
        if p.returncode == 0:
            log_applied(feature, f"rc-deploy undo of the release candidate ({dep} undo)")
            put_back_local(feature)                       # v0.26: the PO's local patches go back on
            (ws / "30-system-verification" / "deployed-rc.json").unlink(missing_ok=True)
        sys.exit(p.returncode)


if __name__ == "__main__":
    main()
