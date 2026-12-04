#!/usr/bin/env python3
"""NIVI Factory v0.21: verification through X-Verse Studio (the factory's B14 route for vNext features).

Drives Studio like the PO does, through its public HTTP API, and the owned native "Vehicle Manual Control" window
through X11 XTest (the method of the maintainer's scripts/verify_platform_keyboard.py); a passive Zenoh monitor
(studio_monitor.py) records every hop. Nothing here edits Studio, the enrolled installation or a running component.

  [--studio DIR --autoverse-root DIR --native-bridge DIR --data-dir DIR --port N --env FILE]   v0.22: a Studio from any
                                         checkout (e.g. the factory's try-out clones); defaults: config vnext.studio_run
  launcher start|stop|status             the foreground Studio owner with those paths
  run [--blueprint ID] [--scenario F] [--out DIR] [--duration S]
                                         sign in, project, validate, preflight (autoverse.platform), start, drive, stop,
                                         wait for cleanup; then `analyze` the monitor data; exit 0 = every criterion PASS
  analyze MONITOR.jsonl [--engage-after S]   metrics and verdicts from a monitor file (also for runs the PO drove)

Human steps it cannot do: `sudo rm -rf /tmp/mw_com_lola /tmp/score-xverse` (root-owned S-CORE scratch that blocks a fresh
enrollment) is reported as HUMAN_ACTION and the command stops.
"""
import argparse
import bisect
import ctypes as C
import ctypes.util
import http.cookiejar
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402

CRITERIA = {                     # default PASS thresholds (reference laptop i7-10875H / RTX 2070 Max-Q, 2026-11-11);
                                 # override per machine in config vnext.studio_run.criteria
    "simSpeedMin": 0.85,         # simulated s per wall s, worst 10 s window
    "bridgeP95Ms": 60,           # outside <-> VCU router, per direction
    "vcuReactionP95Ms": 100,     # S-CORE request at the VCU -> VCU throttle command
    "vcuFreezes": 0,             # periods >= 0.3 s with inputs at the VCU and no VCU output
    "cruiseStatusMaxMs": 300,    # cruise request -> cruise status back on the main router
    "cruiseTrackingKmh": 5.0,    # median |speed - target| from 8 s after engage while engaged
}
DEFAULT_SCENARIO = [             # keys of the native manual window (W throttle, S brake, C cruise, Z/X target -/+5 km/h)
    {"hold": "w", "s": 6}, {"wait": 3}, {"hold": "w", "s": 5}, {"tap": "c"}, {"wait": 20},
    {"tap": "x"}, {"wait": 12}, {"tap": "z"}, {"wait": 12}, {"tap": "c"}, {"wait": 2}, {"hold": "s", "s": 4},
]


OVERRIDES = {}                   # v0.22: --studio/--autoverse-root/--native-bridge/--data-dir/--port/--env (try-out clones)


def port_open(port, host="127.0.0.1"):
    """v0.25.6: True when something accepts TCP connections on host:port."""
    import socket
    with socket.socket() as so:
        so.settimeout(0.5)
        return so.connect_ex((host, int(port))) == 0


def cfg():
    v = nivi_paths.merged("vnext") or {}
    s = {**(v.get("studio_run") or {}), **{k: v_ for k, v_ in OVERRIDES.items() if v_ is not None}}
    ws = nivi_paths.VNEXT_WS
    rel = lambda k, d: Path(s.get(k, d)) if Path(s.get(k, d)).is_absolute() else ws / s.get(k, d)  # noqa: E731
    return {"ws": ws, "studio": rel("studio", "xverse-studio"), "env": rel("env", v.get("env", "env.sh")),
            "autoverse": rel("autoverse_root", "autoverse"), "bridge": rel("native_bridge", "private/native-bridge-release"),
            # v0.25.5: a factory (try-out) run passes its own data folder and log; the workspace defaults are for the PO
            "data": Path(os.environ["NIVI_STUDIO_DATA_DIR"]) if os.environ.get("NIVI_STUDIO_DATA_DIR") and OVERRIDES.get("data_dir") is None
                    else rel("data_dir", "private/studio-data"), "port": int(s.get("port", 8881)),
            "log": Path(os.environ["NIVI_STUDIO_LOG"]) if os.environ.get("NIVI_STUDIO_LOG") else rel("launcher_log", "studio.log"),
            "python": s.get("component_python", "/usr/bin/python3"),   # the enrolled component interpreter
            "criteria": {**CRITERIA, **(s.get("criteria") or {})}}


# ───────────────────────────── launcher

def launcher_pids():
    """PIDs of running Studio launchers: argv[1] is the `xverse-studio` entry point and the arguments carry
    --autoverse-root (exact argv, not a text search: a shell whose command line mentions it never matches)."""
    pids = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            argv = (d / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if len(argv) > 2 and argv[1].endswith(b"/bin/xverse-studio") and b"--autoverse-root" in argv:
            pids.append(int(d.name))
    return pids





def launcher(action):
    c = cfg()
    pids = launcher_pids()
    if action == "status":
        print(json.dumps({"running": bool(pids), "pids": pids, "dataDir": str(c["data"]), "port": c["port"]}))
        return 0
    if action == "stop":
        for p in pids:
            os.kill(p, signal.SIGINT)                  # the guide's Ctrl+C: owned cancellation and shutdown
        for _ in range(40):
            if not launcher_pids():
                break
            time.sleep(1)
        print("stopped" if not launcher_pids() else "STILL RUNNING")
        return 0 if not launcher_pids() else 1
    if pids:
        print("already running")
        return 0
    if (not (c["data"] / "autoverse-installation.private.json").exists()
            and any(Path(p).exists() for p in ("/tmp/mw_com_lola", "/tmp/score-xverse"))):
        print("HUMAN_ACTION: sudo rm -rf /tmp/mw_com_lola /tmp/score-xverse   (root-owned S-CORE scratch blocks a fresh enrollment)")
        return 3
    cmd = (f'source "{c["env"]}" && cd "{c["studio"]}" && exec uv run xverse-studio --autoverse-root "{c["autoverse"]}" '
           f'--autoverse-native-bridge "{c["bridge"]}" --data-dir "{c["data"]}" --port {c["port"]} '
           f'--static-dir apps/studio-web/dist')
    t0 = time.time()
    with open(c["log"], "ab") as log:
        subprocess.Popen(["bash", "-c", cmd], stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    bj = c["data"] / "bootstrap.json"
    for _ in range(120):
        # v0.25.6 (REQ-002 B13 15:32): a bootstrap.json left by an earlier Studio made this return before the new one
        # listened ("Connection refused" at login): wait for a FRESH file and an open port
        if bj.exists() and bj.stat().st_mtime >= t0 - 1 and port_open(c["port"]):
            print(f"started; data {c['data']}")
            return 0
        time.sleep(1)
    print(f"launcher did not publish bootstrap.json; see {c['log']}")
    return 1


# ───────────────────────────── HTTP API

class Studio:
    def __init__(self, c):
        self.base = f"http://127.0.0.1:{c['port']}"
        self.jar = http.cookiejar.CookieJar()
        self.http = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = None
        self.data = c["data"]

    def call(self, method, path, body=None, idempotent=False):
        headers = {"Content-Type": "application/json", "x-studio-contract-version": "1.0", "Origin": self.base}
        if self.csrf:
            headers["x-csrf-token"] = self.csrf
        if idempotent:
            headers["idempotency-key"] = str(uuid.uuid4())
        req = urllib.request.Request(self.base + path, method=method, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with self.http.open(req, timeout=120) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{method} {path}: HTTP {e.code} {e.read()[:600].decode(errors='replace')}") from None

    def login(self):
        token = json.loads((self.data / "bootstrap.json").read_text())["bootstrapToken"]   # never printed
        self.csrf = self.call("POST", "/api/v1/session", {"bootstrapToken": token})["csrfToken"]


# ───────────────────────────── native window (XTest)

class Keys:
    def __init__(self, run_dir):
        self.ready = json.loads((run_dir / "manual-window.private.json").read_text())
        x = C.CDLL(ctypes.util.find_library("X11"))
        xt = C.CDLL(ctypes.util.find_library("Xtst"))
        x.XOpenDisplay.restype = C.c_void_p
        x.XOpenDisplay.argtypes = [C.c_char_p]
        for f, a in (("XSetInputFocus", [C.c_void_p, C.c_ulong, C.c_int, C.c_ulong]), ("XRaiseWindow", [C.c_void_p, C.c_ulong]),
                     ("XFlush", [C.c_void_p]), ("XCloseDisplay", [C.c_void_p])):
            getattr(x, f).argtypes = a
        x.XStringToKeysym.argtypes, x.XStringToKeysym.restype = [C.c_char_p], C.c_ulong
        x.XKeysymToKeycode.argtypes, x.XKeysymToKeycode.restype = [C.c_void_p, C.c_ulong], C.c_uint
        xt.XTestFakeKeyEvent.argtypes = [C.c_void_p, C.c_uint, C.c_int, C.c_ulong]
        self.x, self.xt, self.display = x, xt, x.XOpenDisplay(None)
        if not self.display:
            raise RuntimeError("no X display (run in the PO's graphical session)")

    def key(self, name, pressed):
        x, d, w = self.x, self.display, self.ready["windowId"]
        x.XRaiseWindow(d, w)
        x.XSetInputFocus(d, w, 2, 0)
        x.XFlush(d)
        code = x.XKeysymToKeycode(d, x.XStringToKeysym(name.encode()))
        self.xt.XTestFakeKeyEvent(d, code, int(pressed), 0)
        x.XFlush(d)

    def play(self, steps, log):
        for st in steps:
            log.append({"t": round(time.time(), 3), **st})
            if "wait" in st:
                time.sleep(st["wait"])
            elif "tap" in st:
                self.key(st["tap"], True); time.sleep(0.15); self.key(st["tap"], False)
            elif "hold" in st:
                self.key(st["hold"], True)
                try:
                    time.sleep(st["s"])
                finally:
                    self.key(st["hold"], False)

    def close(self):
        self.x.XCloseDisplay(self.display)


# ───────────────────────────── analysis

def analyze(path, engage_after=8.0, criteria=None):
    rows = [json.loads(ln) for ln in open(path)]
    ch = [r["chg"] for r in rows if "chg" in r]
    ms = [r for r in rows if "msgs" in r]
    ser = lambda rt, k: [(c["t"], c["v"]) for c in ch if c["r"] == rt and c["k"] == k]  # noqa: E731
    q = lambda s, f: round(sorted(s)[int(f * (len(s) - 1))] * 1000) if s else None  # noqa: E731
    m = {}
    clk = [(t, float(v)) for t, v in ser("outside", "vehicle/status/clock_status")]
    w, i = [], 0
    while i < len(clk) - 1:
        j = i
        while j < len(clk) - 1 and clk[j][0] - clk[i][0] < 10:
            j += 1
        if clk[j][0] - clk[i][0] > 5:
            w.append((clk[j][1] - clk[i][1]) / (clk[j][0] - clk[i][0]))
        i = j
    m["simSpeedMin"] = round(min(w), 2) if w else None
    m["simSpeedMedian"] = round(sorted(w)[len(w) // 2], 2) if w else None

    def hop(src, dst, keys):
        lat = []
        for k in keys:
            a, b = ser(src, k), ser(dst, k)
            bt = [t for t, _ in b]
            for t, v in a:
                for j in range(bisect.bisect_left(bt, t - 0.0005), min(bisect.bisect_left(bt, t - 0.0005) + 50, len(b))):
                    if b[j][1] == v:
                        lat.append(b[j][0] - t)
                        break
        return q(lat, .95)
    m["bridgeToVcuP95Ms"] = hop("outside", "vcu", ["vehicle/command/acc_pedal_sts", "vehicle/status/velocity_status",
                                                     "adas/cruise_control/thruttle_req", "vehicle/control/cc_engage_req"])
    m["bridgeFromVcuP95Ms"] = hop("vcu", "outside", ["vcu/control/throttle_cmd", "vcu/control/brake_cmd",
                                                       "vcu/control/cc_engage_sts"])
    both = [x for x in (m["bridgeToVcuP95Ms"], m["bridgeFromVcuP95Ms"]) if x is not None]
    m["bridgeP95Ms"] = max(both) if both else None
    req, cmd = ser("vcu", "adas/cruise_control/thruttle_req"), ser("vcu", "vcu/control/throttle_cmd")
    ct, lat = [t for t, _ in cmd], []
    for t, v in req:
        try:
            f = float(v)
        except ValueError:
            continue
        if f < 0:
            continue
        for j in range(bisect.bisect_left(ct, t - 0.0005), min(bisect.bisect_left(ct, t - 0.0005) + 80, len(cmd))):
            if abs(float(cmd[j][1]) - min(1.0, f)) < 1e-6:
                lat.append(cmd[j][0] - t)
                break
    m["vcuReactionP95Ms"] = q(lat, .95)
    freezes, cur = [], None
    for r in ms:
        v = r["msgs"].get("vcu", {})
        inp = sum(v.get(k, 0) for k in ("vehicle/command/acc_pedal_sts", "vehicle/command/brake_pedal_sts",
                                         "adas/cruise_control/thruttle_req"))
        out = sum(v.get(k, 0) for k in ("vcu/control/throttle_cmd", "vcu/control/brake_cmd"))
        if inp >= 3 and out == 0:
            cur = cur if cur is not None else r["t"]
        elif cur is not None:
            if r["t"] - cur >= 0.3:
                freezes.append(round(r["t"] - cur, 1))
            cur = None
    m["vcuFreezes"], m["vcuFreezeLongestS"] = len(freezes), max(freezes, default=0)
    sts = ser("outside", "vcu/control/cc_engage_sts")
    lat = []
    for t, v in ser("outside", "vehicle/control/cc_engage_req"):
        want = "true" if v in ("1", "true") else "false"
        nxt = [tt for tt, vv in sts if tt >= t and vv == want]
        if nxt:
            lat.append(nxt[0] - t)
    m["cruiseStatusMaxMs"] = round(max(lat) * 1000) if lat else None
    spd, tgt = ser("outside", "vehicle/status/velocity_status"), ser("outside", "adas/cruise_control/target_speed")
    on = [(t, v == "true") for t, v in sts]
    err = []
    for t, v in spd:
        state = [e for tt, e in on if tt <= t]
        start = max((tt for tt, e in on if tt <= t and e), default=None)
        tv = [float(x) for tt, x in tgt if tt <= t]
        if state and state[-1] and start and t - start >= engage_after and tv:
            err.append(abs(float(v) - tv[-1]))
    m["cruiseTrackingKmh"] = round(sorted(err)[len(err) // 2], 1) if err else None
    m["cruiseSamples"] = len(err)
    verdicts, criteria = {}, criteria or CRITERIA
    for k, lim in criteria.items():
        val = m.get(k)
        if val is None:
            verdicts[k] = "NOT_MEASURED"
        elif k == "simSpeedMin":
            verdicts[k] = "PASS" if val >= lim else "FAIL"
        else:
            verdicts[k] = "PASS" if val <= lim else "FAIL"
    return {"metrics": m, "criteria": criteria, "verdicts": verdicts}


# ───────────────────────────── run

def wait_state(st, run_id, done, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        r = st.call("GET", f"/api/v1/runs/{run_id}")
        if done(r):
            return r
        time.sleep(2)
    raise RuntimeError(f"run {run_id}: state wait timed out ({r.get('state')})")


def run(a):
    c = cfg()
    out = Path(a.out or (c["ws"] / "verification" / time.strftime("%Y%m%d-%H%M%S")))
    out.mkdir(parents=True, exist_ok=True)
    scenario = json.loads(Path(a.scenario).read_text()) if a.scenario else DEFAULT_SCENARIO
    started_here = False
    if not launcher_pids():
        rc = launcher("start")
        if rc:
            return rc
        started_here = True
    elif not (c["data"] / "bootstrap.json").exists():
        # v0.25.7: Studio's sign-in token is one-use (bootstrap.json is removed after the first login)
        print("Studio is already running and its one-use sign-in token was used: stop it (launcher stop) and run again")
        return 2
    try:
        return _run(a, c, out, scenario)
    finally:
        if started_here:      # v0.25.7 (REQ-002 B13 15:37): each run starts and stops its own Studio (fresh token)
            launcher("stop")


def _run(a, c, out, scenario):
    st = Studio(c)
    st.login()
    report = {"blueprint": a.blueprint, "out": str(out), "steps": []}
    mon = subprocess.Popen([c["python"], "-E", str(Path(__file__).with_name("studio_monitor.py")),
                            str(out / "monitor.jsonl")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run_id = None
    try:
        proj = st.call("POST", "/api/v1/projects", {"name": f"NIVI verification {time.strftime('%H:%M:%S')}",
                                                    "blueprintRef": a.blueprint})
        pid, rev = proj.get("projectId") or proj.get("id"), proj["revision"]
        val = st.call("POST", f"/api/v1/projects/{pid}/validations", {"revision": rev, "providerId": "autoverse.platform"})
        report["validation"] = {k: val.get(k) for k in ("valid", "status", "planDigest", "semanticDigest") if k in val}
        pf = st.call("POST", f"/api/v1/projects/{pid}/preflights", {"revision": rev, "providerId": "autoverse.platform"})
        report["preflight"] = {"status": pf.get("status"), "diagnostics": pf.get("diagnostics")}
        if pf.get("status") != "ready":
            raise RuntimeError(f"preflight {pf.get('status')}: {json.dumps(pf.get('diagnostics'))[:600]}")
        started = st.call("POST", "/api/v1/runs", {"snapshotId": pf["snapshotId"], "preflightId": pf["preflightId"]},
                          idempotent=True)
        run_id = started.get("runId") or (started.get("result") or {}).get("runId")
        report["runId"] = run_id
        run_dir = c["data"] / "runs" / run_id
        wait_state(st, run_id, lambda r: r.get("state") in ("running", "failed", "stopped"), 600)
        for _ in range(120):
            if (run_dir / "manual-window.private.json").exists():
                break
            time.sleep(1)
        time.sleep(a.settle)
        keys = Keys(run_dir)
        try:
            keys.play(scenario, report["steps"])
        finally:
            keys.close()
        st.call("POST", f"/api/v1/runs/{run_id}/commands", {"kind": "stop"}, idempotent=True)
        final = wait_state(st, run_id, lambda r: r.get("cleanup") == "complete" or r.get("state") in ("failed",), 300)
        report["final"] = {k: final.get(k) for k in ("state", "cleanup", "evidence")}
    finally:
        try:
            mon.wait(timeout=60)
        except subprocess.TimeoutExpired:
            mon.terminate()
        if run_id:
            d = c["data"] / "runs" / run_id / "native-bridge-diagnostic.private.log"
            report["nativeBridgeDiagnostic"] = d.read_text().strip() if d.exists() else None
        (out / "report.json").write_text(json.dumps(report, indent=1))
    res = analyze(out / "monitor.jsonl", criteria=c["criteria"])
    res["run"] = report
    res["verdicts"]["noBackpressure"] = "PASS" if not report.get("nativeBridgeDiagnostic") else "FAIL"
    res["verdicts"]["cleanupComplete"] = "PASS" if (report.get("final") or {}).get("cleanup") == "complete" else "FAIL"
    (out / "verdict.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({"out": str(out), "metrics": res["metrics"], "verdicts": res["verdicts"]}, indent=1))
    return 0 if all(v == "PASS" for v in res["verdicts"].values()) else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for k in ("--studio", "--autoverse-root", "--native-bridge", "--data-dir", "--env"):   # absolute, or workspace-relative
        ap.add_argument(k)
    ap.add_argument("--port", type=int)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("launcher"); p.add_argument("action", choices=["start", "stop", "status"])
    p = sp.add_parser("run"); p.add_argument("--blueprint", default="autoverse-platform"); p.add_argument("--scenario")
    p.add_argument("--out"); p.add_argument("--settle", type=float, default=20.0)
    p = sp.add_parser("analyze"); p.add_argument("monitor"); p.add_argument("--engage-after", type=float, default=8.0)
    a = ap.parse_args()
    OVERRIDES.update(studio=a.studio, autoverse_root=a.autoverse_root, native_bridge=a.native_bridge,
                     data_dir=a.data_dir, port=a.port, env=a.env)
    if a.cmd == "launcher":
        return launcher(a.action)
    if a.cmd == "analyze":
        r = analyze(a.monitor, a.engage_after, cfg()["criteria"])
        print(json.dumps(r, indent=1))
        return 0 if all(v == "PASS" for v in r["verdicts"].values()) else 1
    return run(a)


if __name__ == "__main__":
    sys.exit(main())
