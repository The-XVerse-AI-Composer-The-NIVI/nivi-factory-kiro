#!/usr/bin/env python3
"""NIVI Factory v0.19: the isolated verification twin — a factory-owned copy of the X-Verse ECU layer.

The PO's X-Verse stays untouched: the twin runs as compose project `xvb-<feature>` on its own Docker network and
subnet (config.yaml twin.subnet, live 172.31.42.0/24 is rewritten in config copies), with its own Zenoh router (its
own Zenoh domain; reachable from the host only on 127.0.0.1:twin.router_host_port), from a snapshot (git archive) of
the committed try-out code — never a checkout, never the clone's working tree. Everything in it may be stopped,
killed, restarted or run as a throw-away container: the teams' lifecycle tests run here, not on the live stack.

  plan   REQ [--with SVC …] [--ref REF]   write <tryout>/<feature>/twin/{compose.yaml, src/<svc>/…} (default ref:
                                          nivi/<feature>); optional services (score-adas) only with --with
  up     REQ [--with SVC …] [--ref REF] [--prepare]   plan + `docker compose up -d`; --prepare runs the service's
                                          build step once (score-adas: bazel build into xvt-<feature>-twin-bazel)
  down   REQ                              stop and remove the twin (containers, network; the bazel volume is kept)
  status REQ                              containers of the twin, router port, snapshot refs
  env    REQ                              the environment for team tests: COMPOSE=xv-compose in twin mode (JSON)
  zenoh  REQ                              the twin router endpoint (tcp/127.0.0.1:<port>) for liverun/traces tools

Existing-first (v0.19.5 PO rule): tests run on the vECUs that already exist; `up` refuses to copy an ECU that exists
unless --reason says why the existing one cannot run the tests AND the PO accepted it (--po-approved; never the
autonomous policy). Both are recorded in twin.json.
Refusals: Pi reachable (constitution v1.3); a subnet that overlaps an existing Docker network; a project name that
is not xvb-*; images that are neither the user's (run as-is) nor the factory's nor ALLOWED (no build, no tag, no push).
"""
import argparse
import fnmatch
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import tarfile
import io
from pathlib import Path

import yaml
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402  (v0.20: portable paths)

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1])
CFG = yaml.safe_load((HOME / "config.yaml").read_text())
TW = CFG.get("twin") or {}
PI = ("172.31.42.22", 22)


def sh(*cmd, check=False, timeout=None, cwd=None):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=timeout, cwd=cwd)
    if check and p.returncode:
        sys.exit(f"command failed: {' '.join(map(str, cmd))}\n{p.stderr[-1500:]}")
    return p


def req_info(req):
    rs = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text())
    feat = rs["feature"]
    root = nivi_paths.TRYOUT / feat
    return feat, root


def project(feat):
    return f"xvb-{feat}"


def net_of():
    return ipaddress.ip_network(TW.get("subnet", "172.31.142.0/24"))


def ip(n):
    return str(net_of().network_address + int(n))


def pi_reachable():
    try:
        with socket.create_connection(PI, timeout=3):
            return True
    except OSError:
        return False


def overlaps(proj):
    mine = net_of()
    for nid in sh("docker", "network", "ls", "-q").stdout.split():
        info = json.loads(sh("docker", "network", "inspect", nid).stdout or "[]")
        for n in info:
            if n.get("Labels", {}).get("com.docker.compose.project") == proj:
                continue
            for c in (n.get("IPAM") or {}).get("Config") or []:
                try:
                    if c.get("Subnet") and ipaddress.ip_network(c["Subnet"]).overlaps(mine):
                        return f"{n['Name']} ({c['Subnet']})"
                except ValueError:
                    pass
    return None


def snapshot(root, svc, s, ref, dest):
    """git archive <ref>:<subdir> of the try-out clone -> dest (never touches the clone); config copies rewritten."""
    repo = root / s["repo"]
    sub = s.get("subdir", "")
    rev = sh("git", "-C", repo, "rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()
    if not rev:
        sys.exit(f"{svc}: ref {ref} not found in {repo}")
    data = sh_bytes(["git", "-C", str(repo), "archive", "--format=tar", rev, *([sub] if sub else [])])
    if dest.exists():
        subprocess.run(["rm", "-rf", str(dest)], check=True)
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        for m in t.getmembers():
            if sub and m.name.startswith(sub + "/"):
                m.name = m.name[len(sub) + 1:]
            elif sub:
                continue
            if m.name and not m.name.startswith(("/", "..")):
                t.extract(m, dest)
    live = TW.get("live_prefix", "172.31.42.")
    twin = str(net_of().network_address).rsplit(".", 1)[0] + "."
    changed = []
    for pat in s.get("rewrite", []):
        for f in dest.rglob("*"):
            if f.is_file() and fnmatch.fnmatch(str(f.relative_to(dest)), pat):
                t_ = f.read_text()
                if live in t_:
                    f.write_text(t_.replace(live, twin))
                    changed.append(str(f.relative_to(dest)))
    return rev, changed


def sh_bytes(cmd):
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode:
        sys.exit(f"command failed: {' '.join(cmd)}\n{p.stderr.decode()[-1500:]}")
    return p.stdout


def plan(req, with_=(), ref=None):
    feat, root = req_info(req)
    proj = project(feat)
    tdir = root / "twin"
    tdir.mkdir(parents=True, exist_ok=True)
    ref = ref or f"nivi/{feat}"
    router = ip(TW["services"]["zenoh-router"]["ip"])
    svcs, meta = {}, {"project": proj, "ref": ref, "subnet": str(net_of()), "router": f"tcp/{router}:7447",
                      "host_router": f"tcp/127.0.0.1:{TW.get('router_host_port', 17447)}", "services": {}}
    vols = {}
    for name, s in TW["services"].items():
        if s.get("optional") and name not in with_:
            continue
        d = {"image": s["image"], "container_name": f"{proj}-{name}", "init": True,
             "networks": {"twin": {"ipv4_address": ip(s["ip"])}},
             "labels": {"nivi.twin": "1", "nivi.feature": feat}}
        if name == "zenoh-router":
            d["ports"] = [f"127.0.0.1:{TW.get('router_host_port', 17447)}:7447"]
        env = dict(s.get("env") or {})
        if s.get("zenoh_env"):
            env[s["zenoh_env"]] = f"tcp/{router}:7447"
        if env:
            d["environment"] = env
        for k in ("cap_add", "shm_size", "security_opt", "command", "entrypoint", "working_dir"):
            if s.get(k):
                d[k] = s[k]
        for k in ("command", "entrypoint"):          # the container's shell expands $VARS, not compose
            if isinstance(d.get(k), list):
                d[k] = [x.replace("$", "$$") for x in d[k]]
            elif isinstance(d.get(k), str):
                d[k] = d[k].replace("$", "$$")
        if s.get("repo"):
            rev, changed = snapshot(root, name, s, ref, tdir / "src" / name)
            d["volumes"] = [f"{tdir / 'src' / name}:{s['mount']}"]
            meta["services"][name] = {"repo": s["repo"], "rev": rev, "rewritten": changed}
        if s.get("bazel_volume"):
            vn = f"xvt-{feat}-twin-bazel"
            vols[vn] = {"name": vn}
            d.setdefault("volumes", []).append(f"{vn}:{s['bazel_volume']}")
        svcs[name] = d
    compose = {"name": proj, "services": svcs,
               "networks": {"twin": {"name": proj, "labels": {"nivi.twin": "1"},
                                     "ipam": {"config": [{"subnet": str(net_of())}]}}}}
    if vols:
        compose["volumes"] = vols
    (tdir / "compose.yaml").write_text("# generated by xvtwin.py (v0.19): do not edit\n" +
                                       yaml.safe_dump(compose, sort_keys=False))
    (tdir / "twin.json").write_text(json.dumps(meta, indent=1))
    print(f"twin plan {proj}: {', '.join(svcs)} on {net_of()} from {ref} -> {tdir / 'compose.yaml'}")
    for n, m in meta["services"].items():
        print(f"  {n}: {m['repo']} @ {m['rev'][:10]}, rewritten: {', '.join(m['rewritten']) or '-'}")
    return tdir, proj


def dc(tdir, proj, *args, timeout=900):
    return sh("docker", "compose", "-p", proj, "-f", tdir / "compose.yaml", *args, timeout=timeout)


def existing_vecus(with_=()):
    """v0.19.5 existing-first: the live X-Verse containers that already provide the ECUs this twin would copy."""
    bench = (CFG.get("liverun") or {}).get("bench_services") or {}
    names = set(sh("docker", "ps", "-a", "--format", "{{.Names}}").stdout.split())
    out = {}
    for name, s in TW["services"].items():
        if s.get("optional") and name not in with_:
            continue
        live = bench.get(name)
        if live and live in names:
            out[name] = live
    return out


def up(req, with_=(), ref=None, prepare=False, reason=None, po=None):
    # v0.19.5 PO rule (existing-first): new vECUs are allowed, but a copy of an ECU that already exists is created only
    # when the existing one cannot run the tests; the reason is recorded
    have = existing_vecus(with_)
    if have and (not reason or not po or re.search(r"autonomous", po, re.I)):
        sys.exit("refused: these ECUs already exist in X-Verse: " + ", ".join(f"{k} ({v})" for k, v in have.items()) +
                 ". Run the tests on them (phaseb.py ecu-bench REQ [--lifecycle]). Create the twin only if they cannot "
                 "run the tests, and only after the PO accepted it (never the autonomous policy): `xvtwin.py up REQ --reason "
                 "\"<why the existing vECUs cannot>\" --po-approved \"<PO name>\"`")
    if pi_reachable():
        sys.exit("the Pi (172.31.42.22) is reachable: no factory runtime work (constitution v1.3)")
    feat, _ = req_info(req)
    ov = overlaps(project(feat))
    if ov:
        sys.exit(f"twin subnet {net_of()} overlaps the Docker network {ov}: change config.yaml twin.subnet")
    tdir, proj = plan(req, with_, ref)
    assert proj.startswith("xvb-")
    if reason:
        meta = json.loads((tdir / "twin.json").read_text())
        meta["reason"], meta["po_approved"] = reason, po
        (tdir / "twin.json").write_text(json.dumps(meta, indent=1))
    if prepare:
        for name, s in TW["services"].items():
            if s.get("prepare") and (not s.get("optional") or name in with_):
                print(f"prepare {name}: {s['prepare']}")
                p = dc(tdir, proj, "run", "--rm", "--no-deps", "--entrypoint", "bash", name, "-c", s["prepare"],
                       timeout=7200)
                print(p.stdout[-2000:] + p.stderr[-1000:])
                if p.returncode:
                    sys.exit(f"prepare {name} failed")
    p = dc(tdir, proj, "up", "-d")
    print(p.stdout[-1500:] + p.stderr[-1500:])
    sys.exit(p.returncode)


def down(req):
    feat, root = req_info(req)
    tdir = root / "twin"
    if not (tdir / "compose.yaml").exists():
        sys.exit("no twin planned")
    p = dc(tdir, project(feat), "down", "--remove-orphans", "-t", "5")
    print(p.stdout[-800:] + p.stderr[-800:])


def status(req):
    feat, root = req_info(req)
    proj = project(feat)
    meta = json.loads((root / "twin" / "twin.json").read_text()) if (root / "twin" / "twin.json").exists() else {}
    ps = sh("docker", "ps", "-a", "--filter", f"label=com.docker.compose.project={proj}",
            "--format", "{{.Names}}\t{{.Status}}").stdout.strip()
    print(f"twin {proj} · subnet {meta.get('subnet', '-')} · ref {meta.get('ref', '-')} · router {meta.get('host_router', '-')}")
    print(ps or "  (no containers)")
    for n, m in (meta.get("services") or {}).items():
        print(f"  {n}: {m['repo']} @ {m['rev'][:10]}")


def env(req):
    feat, root = req_info(req)
    return {"COMPOSE": str(HOME / "scripts" / "xv-compose"), "XV_TWIN_PROJECT": project(feat),
            "XV_TWIN_COMPOSE": str(root / "twin" / "compose.yaml"), "PROJECT": project(feat),
            "ZENOH_CONNECT": f"tcp/127.0.0.1:{TW.get('router_host_port', 17447)}"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for c in ("plan", "up"):
        p = sp.add_parser(c); p.add_argument("req"); p.add_argument("--with", nargs="*", default=[], dest="with_")
        p.add_argument("--ref")
        if c == "up":
            p.add_argument("--prepare", action="store_true")
            p.add_argument("--reason", help="why the existing X-Verse vECUs cannot run these tests (recorded)")
            p.add_argument("--po-approved", help="the PO who accepted the copy (asked first; never the autonomous policy)")
    for c in ("down", "status", "env", "zenoh"):
        p = sp.add_parser(c); p.add_argument("req")
    a = ap.parse_args()
    if a.cmd == "plan":
        plan(a.req, a.with_, a.ref)
    elif a.cmd == "up":
        up(a.req, a.with_, a.ref, a.prepare, a.reason, a.po_approved)
    elif a.cmd == "down":
        down(a.req)
    elif a.cmd == "status":
        status(a.req)
    elif a.cmd == "env":
        print(json.dumps(env(a.req)))
    elif a.cmd == "zenoh":
        print(env(a.req)["ZENOH_CONNECT"])


if __name__ == "__main__":
    main()
