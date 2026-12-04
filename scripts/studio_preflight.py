#!/usr/bin/env python3
"""NIVI dry pre-start check of the PO's X-Verse Studio (2026-11-14; lessons L-23, L-25, PR-006).

Run it before asking the PO for any attended live run, and again during the run with `--live`. Read-only: it never
starts, stops or retires anything (retiring needs the PO's go; the FAIL lines print the command).

  studio_preflight.py [--ws <workspace>]            Studio STOPPED: fence, receipts of every claim, card checks
  studio_preflight.py --live [--ws ...]                 during a run: bridge SOME/IP registered + both directions

Checks (each prints OK / FAIL / SKIP; exit 1 on any FAIL):
  fence      the owner marker `.studio-owner.json` is absent, or every run it lists has a verified receipt; a listed
             run without a claim can never be retired (PR-006: archive the marker, PO go)
  receipts   every `*.claim.json` run has a receipt verified under the CURRENT binding: every Studio deploy invalidates
             all earlier receipts, readiness stays green and Start is refused (`MPX-ORIGINAL-OWNERSHIP-UNAVAILABLE`)
  card       optional card hooks found in the deployed Studio (today: `hpc_host` → enrolment in the Studio data
             folder, image digests, start-refusal conflicts) (PR-004/PR-005)
  card hpc   (P-005) the SD multicast group routes via the SOME/IP interface (`ip route get <group>`; group and
             unicast from the card's bridge config `hpc-bridge/vsomeip.gateway-hpc.json`, else 224.244.224.245 and the
             interface holding 172.31.42.1); FAIL prints `sudo ip route add <group>/32 dev <if>` (guide 12 S-1, D3).
             The enrolled QNX image folder holds `disk-qemu.vmdk`, `disk-qemu`, `id_ed25519` beside the image (D1)
  --live     the running card's bridge (`hpc-someip-bridge` if it runs, else `bridge-e2e`): vsomeip side registered
             (no `/tmp/vsomeip-0` reconnect loop) and traffic both ways (`Forwarding Zenoh … -> SOME/IP` and
             `Forwarding SOME/IP -> Zenoh`) in the last 60 s (PR-007, L-25); the card's bridge is its own routing host
             (`routing manager [Host]` in its log, D2); with `hpc-qnx-runner` running, the ECU's
             `/data/log/vsomeip.log` has no `does not match` subscription rejection (guide 12 S-3, D4)
No LLM. The inner part runs in the workspace's own Python (`env.sh` + `uv run` in xverse-studio), because the
receipt binding depends on that exact environment.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

RECOVER = ("uv run python scripts/recover_platform_registration.py --data-dir {ws}/private/studio-data "
           "--autoverse-root {ws}/autoverse --autoverse-native-bridge {ws}/private/native-bridge-release")


def studio_running():
    ps = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    return any("/.venv/bin/xverse-studio" in ln for ln in ps.splitlines())


HPC_BRIDGE = "hpc-someip-bridge"
LEGACY_BRIDGE = "bridge-e2e"
QNX_RUNNER = "hpc-qnx-runner"
QNX_PVM = "172.31.42.20"
QNX_SSH = ["ssh", "-q", "-i", "/qnx/id_ed25519", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null"]
ECU_VSOMEIP_LOG = "/data/log/vsomeip.log"
SD_GROUP = "224.244.224.245"
SOMEIP_UNICAST = "172.31.42.1"
BRIDGE_CONFIG = "hpc-bridge/vsomeip.gateway-hpc.json"        # in the Studio data folder (hpc_host.write_bridge_config)
ENROLMENT = "hpc-enrolment.json"
IMAGE_COMPANIONS = ("disk-qemu.vmdk", "disk-qemu", "id_ed25519")   # the runner mounts the whole folder (D1)
RECONNECT = "Couldn't connect to: /tmp/vsomeip-0"
HOST_RE = re.compile(r"routing manager \[host\]", re.I)
MISMATCH_RE = re.compile(r"^.*does not match.*$", re.M)


def sh(*cmd):
    p = subprocess.run(list(cmd), capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


# --- pure parsing (text in, rows out; unit-tested without docker) ---

def route_dev(route_text):
    """`ip route get <addr>` output → the outgoing device, or None."""
    m = re.search(r"\bdev\s+(\S+)", route_text or "")
    return m.group(1) if m else None


def iface_with_addr(addr_text, address):
    """`ip -o -4 addr` output → the interface holding `address`, or None."""
    for ln in (addr_text or "").splitlines():
        m = re.match(r"\s*\d+:\s+(\S+)\s+inet\s+([\d.]+)/", ln)
        if m and m.group(2) == address:
            return m.group(1)
    return None


def sd_params(bridge_config):
    """The card's bridge vsomeip config (dict or None) → (SD group, unicast), defaults where it is silent."""
    c = bridge_config or {}
    return (c.get("service-discovery", {}).get("multicast") or SD_GROUP), (c.get("unicast") or SOMEIP_UNICAST)


def sd_route_row(route_text, group, iface, unicast=SOMEIP_UNICAST):
    what = "card hpc: SD group routes via the SOME/IP interface"
    if not iface:
        return ("FAIL", what, f"no interface holds {unicast}: the `xverse-someip` network is missing "
                              f"(recreate it, then add the SD route)")
    dev = route_dev(route_text)
    if dev == iface:
        return ("OK", what, f"{group} dev {iface}")
    return ("FAIL", what, f"{group} goes dev {dev or '?'}: vsomeip SD never starts (guide 12 S-1); "
                          f"fix: sudo ip route add {group}/32 dev {iface}")


def image_folder_row(qnx_image):
    """The enrolled QNX image path → row: its folder holds every file the runner reads (D1)."""
    what = "card hpc: enrolled QNX image folder is complete"
    if not qnx_image:
        return ("SKIP", what, "no qnx_image in the enrolment record")
    folder = Path(qnx_image).parent
    missing = [n for n in (Path(qnx_image).name, *IMAGE_COMPANIONS) if not (folder / n).exists()]
    return ("FAIL" if missing else "OK", what,
            f"{folder} lacks {', '.join(missing)}: release the whole build folder and re-enrol" if missing else "")


def pick_bridge(names_text):
    """`docker ps --format {{.Names}}` output → the bridge of the running card."""
    names = set((names_text or "").split())
    return HPC_BRIDGE if HPC_BRIDGE in names else LEGACY_BRIDGE


def reconnect_row(window_text, window="60s"):
    loop = (window_text or "").count(RECONNECT)
    return ("FAIL" if loop else "OK", "live: bridge vsomeip registered with a routing host",
            f"{loop} reconnects to /tmp/vsomeip-0 in {window}: no routing host (L-25, D2)" if loop else "")


def routing_host_row(full_log, bridge=HPC_BRIDGE):
    ok = bool(HOST_RE.search(full_log or ""))
    return ("OK" if ok else "FAIL", f"live: {bridge} is its own vsomeip routing host",
            "" if ok else "no `routing manager [Host]` in its log: the card's config was not read (D2)")


def forwarding_rows(window_text, window="60s"):
    z2s = window_text.count("-> SOME/IP")
    s2z = window_text.count("Forwarding SOME/IP -> Zenoh")
    return [("OK" if z2s else "FAIL", "live: Zenoh -> SOME/IP forwarding", "" if z2s else "none in " + window),
            ("OK" if s2z else "FAIL", "live: SOME/IP -> Zenoh forwarding (ECU events reach the bus)",
             "" if s2z else f"none in {window}: the ECU's events never reach Zenoh")]


def ecu_mismatch_row(ecu_log):
    lines = MISMATCH_RE.findall(ecu_log or "")
    return ("FAIL" if lines else "OK", "live: ECU accepts the bridge's subscriptions (no major mismatch)",
            f"{len(lines)}x, last: {lines[-1].strip()[:240]} (guide 12 S-3: run someip_lint.py)" if lines else "")


# --- collectors (docker / ip, read-only) ---

def card_rows(ws):
    """Dry hpc card rows beyond the inner check: SD route (D3) and image folder (D1)."""
    data = Path(ws) / "private/studio-data"
    try:
        cfg = json.loads((data / BRIDGE_CONFIG).read_text())
    except (OSError, ValueError):
        cfg = None
    group, unicast = sd_params(cfg)
    iface = iface_with_addr(sh("ip", "-o", "-4", "addr")[1], unicast)
    rows = [sd_route_row(sh("ip", "route", "get", group)[1], group, iface, unicast)]
    try:
        rec = json.loads((data / ENROLMENT).read_text())
    except (OSError, ValueError):
        rec = {}
    rows.append(image_folder_row(rec.get("qnx_image")))
    return rows


def live(window="60s"):
    rows = []
    names = sh("docker", "ps", "--format", "{{.Names}}")[1]
    bridge = pick_bridge(names)
    rc, text = sh("docker", "logs", "--since", window, bridge)
    if rc != 0:
        return [("FAIL", f"live: {bridge} logs", text.strip()[:200])]
    up = sh("docker", "inspect", "-f", "{{.State.Running}}", bridge)[1].strip() == "true"
    if not up or not text.strip():
        return [("SKIP", f"live: no run active ({bridge} not running or silent)", "start the run, then --live")]
    rows.append(reconnect_row(text, window))
    if bridge == HPC_BRIDGE:            # bridge-e2e of the old stack used a separate routing host
        rows.append(routing_host_row(sh("docker", "logs", bridge)[1], bridge))
    rows += forwarding_rows(text, window)
    if QNX_RUNNER in names.split():
        rc, log = sh("docker", "exec", QNX_RUNNER, *QNX_SSH, f"root@{QNX_PVM}", "cat", ECU_VSOMEIP_LOG)
        rows.append(ecu_mismatch_row(log) if rc == 0 else
                    ("FAIL", "live: ECU vsomeip log readable", f"{ECU_VSOMEIP_LOG} on {QNX_PVM}: {log.strip()[:200]}"))
    return rows


INNER = r'''
import json, sys
from pathlib import Path
ws = Path(sys.argv[1]); data = ws / "private/studio-data"; root = data / "platform-runtime/autoverse"
rows = []
from xverse_studio.providers.autoverse.platform_installation import enroll_platform
from xverse_studio.providers.autoverse.platform_owner import PlatformOwner, inspection_host, owner_record
from xverse_studio.providers.autoverse.platform_adapter import PlatformProvider
inst = enroll_platform(ws / "autoverse", ws / "private/native-bridge-release", root)
p = PlatformProvider(inst)
o = PlatformOwner(inst, p) if owner_record(inst) else None
svc = None
try:
    tmp = o if o is not None else PlatformOwner(inst, p)
    svc = tmp.service or tmp._new_service(inspection_host(tmp.router, inst["nativeBridge"]["hostId"]))
    from xverse.maestro.execution.recovery import root_claims, verified
    claims = set(root_claims(svc))
    bad = []
    for c in sorted(claims):
        try:
            ok = verified(svc, c)
        except Exception as e:
            ok = False
        if not ok:
            bad.append(c)
    rows.append(("FAIL" if bad else "OK", f"receipts: {len(claims)} claim(s) verified under the current binding",
                 ("re-retire (PO go): " + " ".join("--run-id " + b for b in bad)) if bad else ""))
    if o is None:
        rows.append(("OK", "fence: no owner marker", ""))
    else:
        rec, _ = owner_record(inst)
        listed = rec["runIds"]
        noclaim = [r for r in listed if r not in claims]
        unret = [r for r in listed if r in claims and r in bad]
        if not o.fenced:
            rows.append(("OK", "fence: owner marker recognised (all its runs retired)", ""))
        else:
            why = []
            if unret:
                why.append("retire: " + ", ".join(unret))
            if noclaim:
                why.append("runs without a claim can never be retired (PR-006): archive .studio-owner.json "
                           "unchanged as .studio-owner-<sha256>.json (PO go): " + ", ".join(noclaim))
            rows.append(("FAIL", "fence: owner marker lists unretired runs", "; ".join(why) or "unknown"))
finally:
    try:
        if svc is not None: svc.close()
    except Exception: pass
    try: p.close_backend_owner()
    except Exception: pass
try:
    from xverse_studio.providers.autoverse import hpc_host, hpc_runner
except ImportError:
    rows.append(("SKIP", "card: no hpc card in this Studio", ""))
else:
    prob = hpc_host.enrolment_problem(inst)
    rows.append(("FAIL" if prob else "OK", "card hpc: enrolment in the Studio data folder", prob or ""))
    if not prob:
        r = hpc_host.build_runner(hpc_host.data_root(inst))
        for k in ("runner", "qnx", "bridge"):
            try:
                d = r.docker.image_digest(r.record[k + "_image"])
            except Exception as e:
                d = "ERR " + str(e)
            rows.append(("OK" if d == r.record[k + "_digest"] else "FAIL", f"card hpc: {k} image = enrolled digest",
                         "" if d == r.record[k + "_digest"] else f"now {str(d)[:20]}"))
        c = r._static_conflict()
        rows.append(("FAIL" if c else "OK", "card hpc: no start-refusal conflict", c or ""))
print(json.dumps(rows))
'''


def inner(ws):
    cmd = (f"source {ws}/env.sh >/dev/null 2>&1 && cd {ws}/xverse-studio && "
           f"timeout 300 uv run python -I -c {sh_quote(INNER)} {ws}")
    p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True)
    try:
        return [tuple(x) for x in json.loads(p.stdout.strip().splitlines()[-1])]
    except (ValueError, IndexError):
        return [("FAIL", "inner check", (p.stderr or p.stdout).strip()[-400:])]


def sh_quote(s):
    return "'" + s.replace("'", "'\"'\"'") + "'"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import nivi_paths
    ap.add_argument("--ws", default=str(Path(nivi_paths._vnext_ws()).resolve()))
    ap.add_argument("--live", action="store_true")
    a = ap.parse_args()
    if a.live:
        rows = live()
    elif studio_running():
        rows = [("FAIL", "Studio is running", "stop Studio (after stopping any run) before the dry check; "
                 "use --live during a run")]
    else:
        rows = inner(a.ws)
        if any(w.startswith("card hpc:") for _, w, _ in rows):
            rows += card_rows(a.ws)
    for st, what, det in rows:
        print(f"{st:4} {what}" + (f"  → {det}" if det else ""))
    bad = [r for r in rows if r[0] == "FAIL"]
    if bad and not a.live:
        print("recovery command base (under env.sh, in xverse-studio): " + RECOVER.format(ws=a.ws))
    print("STUDIO PREFLIGHT " + ("FAIL" if bad else "PASS"))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
