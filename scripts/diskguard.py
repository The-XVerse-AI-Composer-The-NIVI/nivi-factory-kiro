#!/usr/bin/env python3
"""NIVI Factory disk guard (v0.13): keep enough free disk for builds; clean up what the factory owns when it is low.

  diskguard.py status                 free space and what each cleanup tier could remove
  diskguard.py clean [--dry-run] [--need GB]   clean tier by tier until the target is free (or --need GB)
  diskguard.py release FEATURE        after Phase B (H2): remove the feature's images (baseline kept) and cache volumes

Called by harness.py before every docker build / run and by phaseb.py before every agent session. Thresholds in
config.yaml `disk:` (min_free_gb: clean below this; target_free_gb: clean until this; hard_min_gb: below this after
cleaning the run pauses with the human node `disk-full`).

Tiers, in order, each only while still below the target (golden rule: the deployed use case is never touched):
  1 factory-owned: stopped containers of factory images (xverse-tryout/*, label nivi.tryout); every image and xvt-*
    cache volume of a feature without an active request; dev-*/sa images of active features older than 12 h
    (rebuilt on the next check). Baseline and base-* images of active features are kept (expensive to rebuild).
  2 rebuildable Docker leftovers: dangling (untagged) images; Docker build cache unused for 48 h.
  3 critical (only if still below hard_min_gb): all unused Docker build cache (only slows the next builds).
Never: tagged images that are not the factory's, running or user containers, volumes that are not xvt-*, ~/autoverse,
~/.gradle (the offline Android harness needs it), `docker rmi -f`, `docker system prune`, `docker volume prune`.
Every action is logged to ~/xverse-factory/journal/disk-cleanup.log."""
import time
import argparse
import fcntl
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

HOME = Path(__file__).resolve().parent.parent
LOG = HOME / "journal" / "disk-cleanup.log"
LOCK = HOME / "journal" / ".disk-cleanup.lock"
FACTORY_REPO = "xverse-tryout/"
DONE_STATES = ("done", "closed", "cancelled", "released", "stopped")
DEV_MAX_AGE_H = 12


def cfg():
    try:
        d = (yaml.safe_load((HOME / "config.yaml").read_text()) or {}).get("disk") or {}
    except Exception:  # noqa: BLE001
        d = {}
    return {"min": float(d.get("min_free_gb", 20)), "target": float(d.get("target_free_gb", 40)),
            "hard": float(d.get("hard_min_gb", 8)), "path": str(Path(d.get("path", "~")).expanduser())}


def free_gb(path=None):
    return shutil.disk_usage(path or cfg()["path"]).free / 1e9


def sh(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def log(msg, out=None):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {msg}"
    try:                              # v0.19.2: a full disk must not stop the cleanup that frees it
        with LOG.open("a") as f:
            f.write(line + "\n")
    except OSError:
        pass
    if out:
        out(msg)


def active_features():
    feats = set()
    for st in (HOME / "requests").glob("*/state.yaml"):
        try:
            s = yaml.safe_load(st.read_text()) or {}
        except Exception:  # noqa: BLE001
            continue
        if s.get("feature") and str(s.get("state", "")).lower() not in DONE_STATES:
            feats.add(s["feature"])
    return feats


def finished_features():
    """Active features whose Phase B is through B18 (waiting at H2 or later): the delivery (patches) exists, so their
    images and cache volumes are no longer needed; a later CR rebuilds them (B1)."""
    out = set()
    for st in (HOME / "requests").glob("*/state.yaml"):
        try:
            s = yaml.safe_load(st.read_text()) or {}
            ws = s.get("workspace")
            pb = yaml.safe_load((Path(ws).expanduser() / ".phaseb" / "state.yaml").read_text()) if ws else None
        except Exception:  # noqa: BLE001
            continue
        steps = (pb or {}).get("steps") or {}
        # v0.23.10: `steps` only lists the steps that started, so "all done" was true mid-run (REQ-002 in B5 counted as
        # finished: its dev/base images would have gone at the next low-disk clean). Finished = B18 guard done.
        if s.get("feature") and steps.get("B18-guard") == "done" and all(v == "done" for k, v in steps.items() if k != "H2"):
            out.add(s["feature"])
    return out


def factory_images():
    """[(ref, id, feature, tag, age_h)] of the factory's own images."""
    p = sh("docker", "images", "--format", "{{.Repository}}\t{{.Tag}}\t{{.ID}}\t{{.CreatedAt}}")
    out = []
    for ln in p.stdout.splitlines():
        repo, tag, iid, created = (ln.split("\t") + ["", "", "", ""])[:4]
        if not repo.startswith(FACTORY_REPO) or tag == "<none>":
            continue
        try:
            t = datetime.strptime(" ".join(created.split()[:3]), "%Y-%m-%d %H:%M:%S %z")
            age = (datetime.now(timezone.utc) - t).total_seconds() / 3600
        except ValueError:
            age = 0
        out.append((f"{repo}:{tag}", iid, repo.split("/")[1], tag, age))
    return out


def plan(tier):
    """The actions of one tier: [(description, command)]."""
    acts, act = [], active_features()
    if tier == 1:
        for ln in sh("docker", "ps", "-a", "--filter", "status=exited", "--filter", "status=created",
                     "--format", "{{.ID}}\t{{.Image}}\t{{.Names}}\t{{.Label \"nivi.tryout\"}}").stdout.splitlines():
            cid, img, name, lab = (ln.split("\t") + ["", "", "", ""])[:4]
            if img.startswith(FACTORY_REPO) or lab == "1":
                acts.append((f"stopped factory container {name}", ["docker", "rm", cid]))
        fin = finished_features()
        imgs = factory_images()
        newest = {}   # per image name of an active feature: the newest run/integration tag is kept for reuse
        for ref, _, feat, tag, age in imgs:
            name = ref.rsplit(":", 1)[0]
            if feat in act and not (tag == "baseline" or tag.startswith(("base-", "dev-")) or tag in ("sa", "replay")):
                if name not in newest or age < newest[name][1]:
                    newest[name] = (tag, age)
        for ref, _, feat, tag, age in imgs:
            name = ref.rsplit(":", 1)[0]
            if feat not in act:
                acts.append((f"image of inactive feature {feat}: {ref}", ["docker", "rmi", ref]))
            elif feat in fin and tag != "baseline":
                acts.append((f"image of feature {feat} after Phase B (delivery exists): {ref}", ["docker", "rmi", ref]))
            elif tag.startswith("dev-") or tag in ("sa", "replay"):
                # rebuilt on the next check / SA / replay; rmi without -f keeps an image a container still uses.
                # v0.16c: only after DEV_MAX_AGE_H, as documented; a fresh dev image is the one the harness is about
                # to `docker run` (the cleanup before the run deleted it right after the build: CR-007 test writer)
                if age < DEV_MAX_AGE_H:
                    continue
                acts.append((f"{tag} image ({age:.0f} h): {ref}", ["docker", "rmi", ref]))
            elif tag != "baseline" and not tag.startswith("base-") and newest.get(name, (None,))[0] != tag:
                acts.append((f"older run image ({age:.0f} h, newest kept): {ref}", ["docker", "rmi", ref]))
        for v in sh("docker", "volume", "ls", "-q", "--filter", "name=^xvt-").stdout.split():
            if v.startswith("xvt-") and not any(v.startswith(f"xvt-{a}-") for a in act - fin):
                acts.append((f"cache volume of an inactive or finished feature: {v}", ["docker", "volume", "rm", v]))
    elif tier == 2:
        acts.append(("dangling (untagged) images", ["docker", "image", "prune", "-f"]))
        acts.append(("Docker build cache unused for 48 h", ["docker", "builder", "prune", "-f", "--filter", "until=48h"]))
    elif tier == 3:
        acts.append(("all unused Docker build cache", ["docker", "builder", "prune", "-f"]))
    return acts


def remove_superseded(repo, keep_tag, out=None):
    """v0.19.2: before a factory harness build, older commit images of the same harness (repo xverse-tryout/...) are
    superseded: remove those not used by any container. Never base-* tags, never other repositories."""
    if not repo.startswith("xverse-tryout/"):
        return []
    used = set(sh("docker", "ps", "-a", "--format", "{{.Image}}").stdout.split())
    gone = []
    for t in sh("docker", "image", "ls", repo, "--format", "{{.Tag}}").stdout.split():
        ref = f"{repo}:{t}"
        if t != keep_tag and not t.startswith("base-") and t != "<none>" and ref not in used:
            if sh("docker", "rmi", ref).returncode == 0:
                gone.append(ref)
                log(f"superseded harness image removed: {ref}", out)
    return gone


def remove_image(ref, out=None):
    """v0.23.24: drop one throw-away factory image (e.g. the circle diagnosis on the baseline); only xverse-tryout/* or
    an SIA bench tag (xvt-<feature>-sia-<ecu>, P-006), never base-* tags, never an image a container uses."""
    repo, _, tag = ref.rpartition(":")
    sia_bench = tag.startswith("xvt-") and "-sia" in tag     # P-006: an SIA bench image (own tag, never a deployed one)
    if not (repo.startswith("xverse-tryout/") or sia_bench) or tag.startswith("base-") or \
            ref in set(sh("docker", "ps", "-a", "--format", "{{.Image}}").stdout.split()):
        return False
    ok = sh("docker", "rmi", ref).returncode == 0
    if ok:
        log(f"throw-away image removed: {ref}", out)
    return ok


def housekeeping(out=None):
    """v0.23.10 (PO rule 2026-11-12: "whenever we no longer need the dedicated images, delete them"): independent of
    free space, at most once an hour: remove the factory images of features that have no request any more (never
    used again). Images of active or delivered features stay (CRs and retests reuse them; release() after H2)."""
    stamp = LOCK.parent / "housekeeping.stamp"
    try:
        if stamp.exists() and time.time() - stamp.stat().st_mtime < 3600:
            return
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.touch()
        act = active_features()
        for ref, _, feat, tag, age in factory_images():
            if feat not in act:
                p = sh("docker", "rmi", ref)          # no -f: an image a container still uses is kept
                log(f"housekeeping: image of feature {feat} without a request: {ref}: "
                    f"{'ok' if p.returncode == 0 else 'kept'}", out)
    except Exception:  # noqa: BLE001  (housekeeping must never block a build)
        pass


def ensure(need_gb=None, out=None, dry=False):
    """Clean while free space is below the minimum. Returns (ok, report): ok is False when even after tier 3 the
    free space is below hard_min_gb (or below need_gb when given)."""
    c = cfg()
    if not dry:
        housekeeping(out)
    floor = max(c["hard"], need_gb or 0)
    f0 = free_gb(c["path"])
    if f0 >= max(c["min"], floor) and not dry:
        return True, f"{f0:.1f} GB free"
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)     # one cleanup at a time; parallel crews wait and re-check
        f0 = free_gb(c["path"])
        if f0 >= max(c["min"], floor) and not dry:
            return True, f"{f0:.1f} GB free"
        target = max(c["target"], floor)
        rep = [f"{f0:.1f} GB free < {c['min']:.0f} GB: cleaning up to {target:.0f} GB" + (" (dry run)" if dry else "")]
        log(rep[0], out)
        for tier in (1, 2, 3):
            if not dry and free_gb(c["path"]) >= (target if tier < 3 else floor):
                break
            for desc, cmd in plan(tier):
                if dry:
                    rep.append(f"  tier {tier}: would remove {desc}")
                    continue
                p = sh(*cmd)
                res = "ok" if p.returncode == 0 else f"kept ({(p.stderr or p.stdout).strip().splitlines()[-1:]})"
                rep.append(f"  tier {tier}: {desc}: {res}")
                log(rep[-1].strip(), out)
                if free_gb(c["path"]) >= target:
                    break
        f1 = free_gb(c["path"])
        rep.append(f"{f1:.1f} GB free after cleanup (freed {f1 - f0:.1f} GB)")
        log(rep[-1], out)
        ok = dry or f1 >= floor
        if not ok:
            log(f"STILL LOW: {f1:.1f} GB < {floor:.0f} GB; the factory pauses (disk-full)", out)
        return ok, "\n".join(rep)


def release(feature, out=None):
    """After Phase B (H2 reached): remove the feature's factory images except `baseline`, and its xvt-<feature>-*
    cache volumes. Factory-owned only; images/volumes still in use are kept (no -f)."""
    f0 = free_gb()
    log(f"release {feature}: Phase B finished, removing its images (baseline kept) and cache volumes", out)
    for ref, _, feat, tag, _ in factory_images():
        if feat == feature and tag != "baseline":
            p = sh("docker", "rmi", ref)
            log(f"  release: {ref}: {'ok' if p.returncode == 0 else 'kept (in use)'}", out)
    for v in sh("docker", "volume", "ls", "-q", "--filter", f"name=^xvt-{feature}-").stdout.split():
        p = sh("docker", "volume", "rm", v)
        log(f"  release: volume {v}: {'ok' if p.returncode == 0 else 'kept (in use)'}", out)
    log(f"release {feature}: {free_gb() - f0:.1f} GB freed, {free_gb():.1f} GB free", out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("status")
    c = sp.add_parser("clean")
    c.add_argument("--dry-run", action="store_true")
    c.add_argument("--need", type=float)
    rl = sp.add_parser("release")
    rl.add_argument("feature")
    a = ap.parse_args()
    if a.cmd == "release":
        release(a.feature, out=print)
        return
    k = cfg()
    if a.cmd == "status":
        print(f"{free_gb(k['path']):.1f} GB free on {k['path']} (clean below {k['min']:.0f}, up to {k['target']:.0f}; "
              f"pause below {k['hard']:.0f}); active features: {', '.join(sorted(active_features())) or '-'}")
        for t in (1, 2, 3):
            for d, _ in plan(t):
                print(f"  tier {t}: {d}")
        return
    ok, rep = ensure(a.need, dry=a.dry_run)
    print(rep)
    sys.exit(0 if ok else 5)


if __name__ == "__main__":
    main()
