#!/usr/bin/env python3
"""NIVI real-environment smoke of the hpc card (P-005 §3, 2026-11-14): the real QNX ECU and the card's bridge, no Studio.

  hpc_smoke.py [REQ] [--ws <workspace>] [--keep] [--out DIR] [--json]

Starts the ENROLLED runner `hpc-qnx-runner` and then the card's bridge `hpc-someip-bridge` with exactly the card's
`docker run` arguments (built by importing `hpc_host.runner_argv` / `bridge_argv` in the workspace's Studio env, so the
smoke always matches the deployed card; no run claim, no Studio), waits for the runner health (180 s) and the SOME/IP
SD exchange (60 s), judges the logs, copies every log to the out folder and removes both containers (unless --keep).

Rows (OK / FAIL / SKIP):  enrolled folder complete (D1) · runner health · bridge is the vsomeip routing host (D2) ·
SD multicast joined (D3) · ECU offer 0x0BB8 seen by the bridge · bridge subscription to 0x0BB8 accepted (D4: no
`does not match with services major version` in the ECU logs) · ECU subscription to 0x1234 accepted by the bridge ·
Zenoh -> SOME/IP (only with a private `zenohd` on a free 127.0.0.1:7447; else SKIP) · SOME/IP -> Zenoh (info).

One total deadline (TOTAL_S 1200 s) bounds every step; the container cleanup after it is bounded too (CLEANUP_S), so
the caller's timeout (phaseb.py SMOKE_TIMEOUT_S 1500 s) is never reached by a working smoke. The private zenohd's pid
is written to `<out>/zenohd.pid` (so a caller that had to kill the smoke can stop it).

Refuses (exit 3, `HPC SMOKE NOT RUN`) when Studio runs or a container of either name exists. Prints
`HPC SMOKE PASS|FAIL`; exit 1 on FAIL. Out folder default: `<spec ws of REQ>/30-system-verification/smoke/<stamp>/`.
No LLM.
"""
import argparse
import datetime as dt
import json
import re
import shlex
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hpc_release  # noqa: E402
import nivi_paths  # noqa: E402

RUNNER = "hpc-qnx-runner"
BRIDGE = "hpc-someip-bridge"
ECU_IP = "172.31.42.20"
ECU_LOGS = ("cruise_control", "vsomeip", "gatewayd", "someipd", "ecu-start")
HEALTH_S, SD_S, ZENOH_S = 180, 60, 15
# P-005 review: one total deadline for the whole smoke (refusal checks .. log collection); the cleanup after it has its
# own bounded reserve (2 x docker rm 90 s + zenohd stop 10 s). phaseb.py's timeout (SMOKE_TIMEOUT_S 1500) is above both.
TOTAL_S = 1200
CLEANUP_S = 2 * 90 + 10
ZENOHD_PID = "zenohd.pid"      # the private router's pid in the out folder (phaseb kills it after a timeout)
_END = None
ZENOH_KEY, ZENOH_VALUE = "vcu/control/cc_engage_sts", "true"

M_HOST = "Instantiating routing manager [Host]"
M_JOIN = "set_multicast_option: join successful"
M_OFFER = "S2Z Service 0xbb8 (3000).1 is available"
M_SUB = "SUBSCRIBE(0101): [0bb8.0001.0001"
M_LOOP = "Couldn't connect to: /tmp/vsomeip-0"
M_MAJOR = "does not match with services major version"
RE_ECU_SUB = re.compile(r"REMOTE SUBSCRIBE[^\n]*\[1234\.[^\n]*from " + re.escape(ECU_IP) + r"[^\n]*", re.I)
RE_REJECT = re.compile(r"reject|not accepted|nack", re.I)
RE_Z2S = re.compile(r"Forwarding Zenoh \S+ -> SOME/IP")
M_S2Z = "Forwarding SOME/IP -> Zenoh"


# ───────────────────────────── pure evaluation (unit-tested)

def sd_seen(bridge_log):
    """True once the bridge saw the ECU's offer and subscribed (the SD wait ends)."""
    return M_OFFER in bridge_log and M_SUB in bridge_log


def evaluate(bridge_log, ecu_logs, health_ok, health_detail="", zenoh=None):
    """Rows (status, what, detail) from the collected texts. `ecu_logs` = {name: text}; `zenoh` = None (no private
    router: SKIP) or {"published": bool, "detail": str}."""
    rows = [("OK" if health_ok else "FAIL", "runner health (/opt/hpc/healthcheck.sh)", "" if health_ok else
             health_detail or f"not healthy within {HEALTH_S} s")]
    loops = bridge_log.count(M_LOOP)
    host = M_HOST in bridge_log
    rows.append(("OK" if host and not loops else "FAIL", "bridge is the vsomeip routing host (D2)",
                 "" if host and not loops else f"{loops} reconnects to /tmp/vsomeip-0" if loops else f"no '{M_HOST}'"))
    rows.append(("OK" if M_JOIN in bridge_log else "FAIL", "bridge joined the SD multicast group (D3)",
                 "" if M_JOIN in bridge_log else "no join: check the host route of 224.244.224.245 (guide 12 S-1)"))
    rows.append(("OK" if M_OFFER in bridge_log else "FAIL", "ECU offer 0x0BB8 seen by the bridge (SOME/IP -> bridge)",
                 "" if M_OFFER in bridge_log else f"no '{M_OFFER}' within {SD_S} s"))
    rejected = sorted(n for n, t in ecu_logs.items() if M_MAJOR in t)
    sub = M_SUB in bridge_log
    rows.append(("OK" if sub and not rejected else "FAIL", "bridge subscription to 0x0BB8 accepted by the ECU (D4)",
                 "" if sub and not rejected else (f"ECU rejects it ('{M_MAJOR}' in {', '.join(rejected)})" if rejected
                                                  else f"no '{M_SUB}'")))
    ecu_sub = [m.group(0) for m in RE_ECU_SUB.finditer(bridge_log)]
    acc = [x for x in ecu_sub if not RE_REJECT.search(x)]
    rows.append(("OK" if acc else "FAIL", f"ECU subscription to 0x1234 from {ECU_IP} accepted (bridge -> SOME/IP)",
                 "" if acc else (ecu_sub[-1][:160] if ecu_sub else "no REMOTE SUBSCRIBE of 1234 from the ECU")))
    if zenoh is None:
        rows.append(("SKIP", "Zenoh -> SOME/IP", "no private zenohd (not on PATH or 127.0.0.1:7447 taken)"))
    elif not zenoh.get("published"):
        rows.append(("SKIP", "Zenoh -> SOME/IP", zenoh.get("detail") or "publish failed"))
    else:
        z2s = bool(RE_Z2S.search(bridge_log))
        rows.append(("OK" if z2s else "FAIL", f"Zenoh -> SOME/IP ({ZENOH_KEY}={ZENOH_VALUE})",
                     "" if z2s else f"no 'Forwarding Zenoh {ZENOH_KEY} -> SOME/IP'"))
        rows.append(("OK" if M_S2Z in bridge_log else "SKIP", "SOME/IP -> Zenoh (an ECU event reached the bus)",
                     "" if M_S2Z in bridge_log else "no ECU event forwarded in the window (informational)"))
    return rows


def verdict(rows):
    return "FAIL" if any(r[0] == "FAIL" for r in rows) else "PASS"


# ───────────────────────────── docker / environment

def left():
    """Seconds left before the total deadline (inf before main() set it)."""
    return float("inf") if _END is None else _END - time.time()


def docker(*args, timeout=60, final=False):
    """docker CLI; every call except the final cleanup (`final=True`) is clipped to the total deadline."""
    if not final:
        if left() <= 0:
            return subprocess.CompletedProcess(["docker", *args], 124, "", f"smoke deadline of {TOTAL_S} s passed")
        timeout = max(1, min(timeout, left()))
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(e.cmd, 124, "", f"timeout after {timeout} s")


def exists(name):
    return docker("inspect", "--type", "container", "--format", "{{.Id}}", name).returncode == 0


def running(name):
    return docker("inspect", "--type", "container", "--format", "{{.State.Running}}", name).stdout.strip() == "true"


INNER = r'''
import json, sys
from pathlib import Path
from xverse_studio.providers.autoverse import hpc_host, hpc_runner as hpc
data = Path(sys.argv[1])
rec = hpc.load_record(data)
if rec is None:
    print(json.dumps({"error": "hpc is not enrolled in " + str(data)}))
    raise SystemExit(0)
cfg = hpc_host.write_bridge_config(data)
print(json.dumps({"record": rec, "runner_name": hpc.RUNNER_CONTAINER, "bridge_name": hpc_host.HPC_BRIDGE_CONTAINER,
    "runner": hpc_host.runner_argv(hpc.RUNNER_CONTAINER, rec["runner_image"], rec["cpus"], rec["memory"], rec["qnx_image"]),
    "bridge": hpc_host.bridge_argv(hpc_host.HPC_BRIDGE_CONTAINER, rec["bridge_digest"], cfg)}))
'''


def card_argv(ws):
    """The card's own argv (imported from the deployed hpc_host in the workspace env)."""
    data = hpc_release.data_dir(ws)
    try:
        p = hpc_release.in_env(ws, f"timeout 120 uv run python -I -c {shlex.quote(INNER)} {shlex.quote(str(data))}",
                               max(1, min(180, left())))
    except subprocess.TimeoutExpired:
        return {"error": "card argv: timed out (smoke deadline)"}
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"error": "card argv: " + (p.stderr or p.stdout).strip()[-400:]}


def ssh_cat(path):
    return docker("exec", RUNNER, "ssh", "-q", "-i", "/qnx/id_ed25519", "-o", "StrictHostKeyChecking=no", "-o",
                  "UserKnownHostsFile=/dev/null", f"root@{ECU_IP}", "cat", path, timeout=30)


def port_free(port, host="127.0.0.1"):
    with socket.socket() as s:
        return s.connect_ex((host, port)) != 0


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_zenohd(ws, out):
    """A private zenohd on 127.0.0.1:7447 (with the REST plugin for one put) when on PATH under env.sh and the port is
    free; (proc, rest_port) or (None, reason)."""
    if not port_free(7447):
        return None, "127.0.0.1:7447 is taken (a router is running): not touched"
    z = hpc_release.in_env(ws, "command -v zenohd", 30).stdout.strip()
    if not z:
        return None, "zenohd not on PATH under env.sh"
    rest = free_port()
    log = open(out / "zenohd.log", "w")
    proc = subprocess.Popen([z, "-l", "tcp/127.0.0.1:7447", "--no-multicast-scouting", "--rest-http-port",
                             f"127.0.0.1:{rest}", "--plugin-search-dir", str(Path(z).parent)],
                            stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    (out / ZENOHD_PID).write_text(f"{proc.pid}\n")
    for _ in range(20):
        if not port_free(7447) and not port_free(rest):
            return proc, rest
        time.sleep(0.5)
    proc.terminate()
    return None, "private zenohd did not open 7447 and its REST port (zenohd.log)"


def zenoh_put(rest):
    try:
        for _ in range(5):
            req = urllib.request.Request(f"http://127.0.0.1:{rest}/{ZENOH_KEY}", data=ZENOH_VALUE.encode(),
                                         method="PUT", headers={"Content-Type": "text/plain"})
            urllib.request.urlopen(req, timeout=5).read()
            time.sleep(0.5)
        return {"published": True, "detail": ""}
    except Exception as e:  # noqa: BLE001
        return {"published": False, "detail": f"REST put failed: {e}"}


def wait(pred, seconds, every=3):
    end = time.time() + max(0, min(seconds, left()))
    while time.time() < end:
        if pred():
            return True
        time.sleep(every)
    return pred()


# ───────────────────────────── main

def default_out(req):
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    if req:
        import yaml
        st = yaml.safe_load((nivi_paths.HOME / "requests" / req / "state.yaml").read_text())
        return Path(st["workspace"]) / "30-system-verification" / "smoke" / stamp
    return nivi_paths.HOME / "cache" / "hpc-smoke" / stamp


def refusal(ws):
    if hpc_release.studio_running():
        return "Studio is running: the smoke never runs beside Studio (stop it first)"
    taken = [n for n in (RUNNER, BRIDGE) if exists(n)]
    if taken:
        return f"container(s) {', '.join(taken)} exist (a card run or a leftover): not touched"
    return ""


def smoke(ws, out, keep=False):
    rows, zproc = [], None
    argv = card_argv(ws)
    if argv.get("error"):
        return [("FAIL", "card argv from the deployed hpc_host", argv["error"])]
    rec = argv["record"]
    (out / "card-argv.json").write_text(json.dumps(argv, indent=2))
    folder = Path(rec["qnx_image"]).parent
    probs = hpc_release.release_problems(folder)
    rows.append(("FAIL" if probs else "OK", f"enrolled folder complete ({folder}) (D1)", "; ".join(probs)))
    if probs:
        return rows
    health_ok, hdetail, zenoh = False, "", None
    try:
        p = docker(*argv["runner"], timeout=120)
        if p.returncode:
            return rows + [("FAIL", "runner start (card argv)", p.stderr.strip()[-300:])]

        def healthy():
            nonlocal hdetail
            if not running(RUNNER):
                hdetail = "runner exited"
                return True
            h = docker("exec", RUNNER, "/opt/hpc/healthcheck.sh", timeout=60)
            hdetail = (h.stdout + h.stderr).strip()[-300:]
            return h.returncode == 0
        wait(healthy, HEALTH_S, every=5)
        health_ok = running(RUNNER) and docker("exec", RUNNER, "/opt/hpc/healthcheck.sh", timeout=60).returncode == 0
        zproc, zinfo = start_zenohd(ws, out)
        if zproc is None:
            (out / "zenohd.txt").write_text(zinfo + "\n")
        p = docker(*argv["bridge"], timeout=60)
        if p.returncode:
            rows.append(("FAIL", "bridge start (card argv)", p.stderr.strip()[-300:]))
        else:
            wait(lambda: sd_seen(blog()), SD_S)
            if zproc is not None:
                zenoh = zenoh_put(zinfo)
                if zenoh["published"]:
                    wait(lambda: bool(RE_Z2S.search(blog())), ZENOH_S)
        bridge_log = blog()
        ecu = {}
        for n in ECU_LOGS:
            r = ssh_cat(f"/data/log/{n}.log")
            ecu[n] = r.stdout
            (out / f"ecu-{n}.log").write_text(r.stdout + (f"\n[ssh exit {r.returncode}] {r.stderr}" if r.returncode else ""))
        (out / "console.log").write_text(docker("exec", RUNNER, "cat", "/run/hpc/console.log").stdout)
        (out / "bridge.log").write_text(bridge_log)
        (out / "runner.log").write_text(dlog(RUNNER))
        (out / "healthcheck.txt").write_text(hdetail + "\n")
        rows += evaluate(bridge_log, ecu, health_ok, hdetail, zenoh)
        if left() <= 0:
            rows.append(("FAIL", f"smoke finished within its total deadline ({TOTAL_S} s)", "deadline passed: "
                         "later steps were cut short"))
    finally:
        if zproc is not None:
            zproc.terminate()
            try:
                zproc.wait(10)
            except subprocess.TimeoutExpired:
                zproc.kill()
        if not keep:
            for n in (BRIDGE, RUNNER):
                docker("rm", "-f", n, timeout=90, final=True)
    return rows


def dlog(name):
    p = docker("logs", name, timeout=60)
    return p.stdout + p.stderr


def blog():
    return dlog(BRIDGE)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("req", nargs="?", help="REQ-… (out folder in its spec workspace)")
    ap.add_argument("--ws", default=str(hpc_release.default_ws()), help="X-Verse workspace (default: the configured one)")
    ap.add_argument("--keep", action="store_true", help="leave both containers running (you remove them)")
    ap.add_argument("--out", help="out folder (default: <spec ws>/30-system-verification/smoke/<stamp>/)")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    a = ap.parse_args(argv)
    global _END
    _END = time.time() + TOTAL_S
    out = Path(a.out) if a.out else default_out(a.req)
    why = refusal(a.ws)
    if why:
        res = {"verdict": "NOT RUN", "reason": why, "out": None, "rows": []}
        print(json.dumps(res) if a.json else f"HPC SMOKE NOT RUN: {why}")
        return 3
    out.mkdir(parents=True, exist_ok=True)
    rows = smoke(a.ws, out, a.keep)
    v = verdict(rows)
    res = {"verdict": v, "out": str(out), "rows": [list(r) for r in rows], "kept": a.keep}
    (out / "smoke.json").write_text(json.dumps(res, indent=2))
    if a.json:
        print(json.dumps(res))
    else:
        for st, what, det in rows:
            print(f"{st:4} {what}" + (f"  → {det}" if det else ""))
        print(f"logs: {out}" + (f"  (containers kept: docker rm -f {BRIDGE} {RUNNER})" if a.keep else ""))
        print(f"HPC SMOKE {v}")
    return 1 if v == "FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())
