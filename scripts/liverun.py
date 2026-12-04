#!/usr/bin/env python3
"""NIVI Factory live run (v0.15: modular, per-UC plan by the sim agent, automatic checks): attended end-to-end verification of a feature on the LOCAL X-Verse (stack + CARLA),
the PO drives, the factory records. No LLM, no factory sessions. Evidence goes to the H2 pack.

  liverun.py init      REQ [--force]      live-run.yaml from UC §3 (ECU -> containers/processes/adb, config.yaml
                                          liverun.ecu_runtime) and §4 (keys, enum status); scenarios: the sim agent
  liverun.py validate  REQ                the plan vs the UC: keys, enum values, §13 scenario IDs, check vocabulary
  liverun.py stim      REQ ID | --end     mark scenario ID in the armed run and apply its stimulus (po|zenoh|carla)
  liverun.py preflight REQ [--auto-drive] Pi unreachable, stack containers, CARLA, adb, delivery applied, disk;
                                          --auto-drive (used by `drive`): FAIL on a Studio card the factory cannot
                                          drive (native pygame driver)
  liverun.py arm       REQ [--name N]     start recorder, keep-alive publishers, screenshot-while-active, logcat
  liverun.py stop      REQ                stop what `arm` started
  liverun.py report    REQ [--run DIR]    per-key stats, status episodes, screenshots, cluster log -> report.md
  liverun.py health    REQ                ECU health (config liverun.ecu_runtime.<ecu>.health): processes alive, no crash log
  liverun.py status    REQ                is a run armed, where, how many samples so far
  liverun.py drive     REQ [--only IDs]   v0.16: the factory drives the whole run itself (preflight, arm, per scenario:
                                          place ego, AEB on, cruise, stim, brake rule, end; stop, report)

P-005 (2026-11-14) X-Verse Studio mode: when Studio runs (config liverun.studio_stack.detect), preflight / health use
the stack of the card in use (Studio's zenohd process, the card's containers, the card ECUs' own health probes), not
the old launcher's; the auto-driver publishes Studio's driver contract (liverun_drive.py), screenshots are taken per
cuttlefish display (`screencap -d <id>`, file names carry the display name). Legacy mode is unchanged.

Rules (constitution v1.3/v1.4): runs only while the external board (Pi) is unreachable; never starts, stops or
rebuilds the deployed stack (the PO does); Android only on the X-Verse cuttlefish (adb localhost:6520); nothing in
~/autoverse is changed here (the delivery is applied before with deploy.sh, with undo).
"""
import argparse
import collections
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import datetime as dt
from datetime import datetime
from pathlib import Path

import yaml
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402  (v0.20: portable paths)
from liverun_drive import zenoh_open  # noqa: E402,F401  (P-005: the one Zenoh client config)

HOME = Path(__file__).resolve().parent.parent
PI = ("172.31.42.22", 22)


def sh(*cmd, timeout=20):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def workspace(req):
    st = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text())
    return Path(st["workspace"]).expanduser(), st


def cfg_path(ws):
    return ws / "30-system-verification" / "live-run.yaml"


def live_dir(ws):
    return ws / "30-system-verification" / "live"


def load_cfg(ws, expand=True):
    p = cfg_path(ws)
    if not p.exists():
        sys.exit(f"no {p}: run `liverun.py init` first")
    c = yaml.safe_load(p.read_text())
    if expand:                 # v0.19: `sweep:` scenarios -> concrete variants (scenarios.py)
        import scenarios
        try:
            c["scenarios"] = scenarios.expand(c.get("scenarios", []))
        except ValueError as e:
            sys.exit(str(e))
    return c


# ───────────── init: a config from the UC (signals) and §13 (scenarios); the conductor reviews and edits it

# v0.19: one judge for the UC §13 criteria, the live run and offline trace replays (criteria.py)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from criteria import CHECKS, OPS, _cmp, _eq, _norm, describe, evaluate, num  # noqa: E402,F401
STIMULI = {"po", "zenoh", "carla"}
CARLA_TEMPLATES = {"spawn_ahead": {"vehicle", "two_wheeler", "static", "walker"}}


def factory_cfg():
    return (yaml.safe_load((HOME / "config.yaml").read_text()) or {}).get("liverun", {})


def uc_facts(ws):
    """Deterministic UC facts: §3 ECUs, §4 signal keys, enum signals (from 'Range / resolution'), §13 scenario IDs."""
    reqs = yaml.safe_load((ws / "90-traceability" / "generated" / "requirements.yaml").read_text())
    sigs, enums = [], {}
    for s in reqs.get("signals", []):
        m = re.search(r"([a-z0-9_]+(?:/[a-z0-9_]+){1,})", str(s.get("Zenoh key", "")))
        if not m:
            continue
        sigs.append({"key": m.group(1), "sig": s["id"], "name": s.get("title", "").strip("`"),
                     "producer": s.get("Producer", "")})
        pairs = re.findall(r"(?:^|,)\s*(\d+)\s+([A-Z][A-Z0-9_]+)", str(s.get("Range / resolution", "")))
        if len(pairs) >= 3:
            enums[m.group(1)] = {int(k): v for k, v in pairs}
    uc = next((f for f in sorted(ws.glob("UC-*.md"))), None)
    txt = uc.read_text() if uc else ""
    sec13 = txt[txt.find("## 13."):txt.find("## 14.")] if "## 13." in txt else ""
    scen = sorted(set(re.findall(r"\*\*(S\d+[a-z]?|ST-\d+)\b", sec13))
                  # v0.25.13 (REQ-002): §13 test rows `| SYS-T-nn |` and nivi-criteria `scenario: SYS-T-nn` are scenarios too
                  | set(re.findall(r"^\|\s*(SYS-T-\d+)\s*\|", sec13, re.M))
                  | set(re.findall(r"scenario:\s*(SYS-T-\d+)\b", sec13)))
    return {"ecus": reqs.get("ecus", []), "signals": sigs, "enums": enums, "scenarios": scen,
            "uc": uc.name if uc else None, "uc_version": (re.search(r"Version\s*\|\s*([\d.]+)", txt) or [None, None])[1]}


def cmd_init(a):
    ws, st = workspace(a.req)
    p = cfg_path(ws)
    if p.exists() and not a.force:
        sys.exit(f"{p} exists (use --force to regenerate)")
    f, fc = uc_facts(ws), factory_cfg()
    rt = fc.get("ecu_runtime", {})
    cont, proc, adb, unknown = [], [], None, []
    for e in f["ecus"]:
        m = rt.get(e)
        if m is None:
            unknown.append(e)
            continue
        cont += [c for c in m.get("containers", []) if c not in cont]
        proc += [x for x in m.get("processes", []) if x not in proc]
        adb = adb or m.get("adb")
    # status: an enum signal produced by an ECU of this UC (the planner sets the active states)
    stat_key = next((s["key"] for s in f["signals"] if s["key"] in f["enums"]), None)
    cfg = {
        "feature": st.get("feature"), "req": a.req, "uc": f["uc"], "uc_version": f["uc_version"],
        "planned_for": None,              # the sim agent sets this to uc_version when it has planned the scenarios
        "record": [s["key"] for s in f["signals"]],
        "extra_keys": [],                 # keys outside UC §4 (e.g. legacy keys that must stay unchanged): {key, why}
        "signals": [{k: s[k] for k in ("key", "sig", "name")} for s in f["signals"]],
        "status": {"key": stat_key, "active": [], "names": f["enums"].get(stat_key, {})},
        "keepalive": [],
        "screenshot": {"adb": adb, "display": "auto"} if adb else {},
        "logcat": {"adb": adb, "filter": ""} if adb else {},
        "stack": {"containers": cont, "processes": proc,
                  "studio": studio_stack(f["ecus"], fc) if fc.get("studio_stack") else None},
        "delivery": next((str(d) for d in sorted((HOME / "patches" / str(st.get("feature"))).glob("delivery-*/deploy.sh"),
                                                 key=lambda d: d.stat().st_mtime, reverse=True)), None),
        "scenarios": [],
    }
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# live-run config: liverun.py init (UC §3/§4, deterministic). The sim agent fills status.active, "
                 "keepalive, logcat.filter, extra_keys, scenarios (nivi-live-run-plan).\n"
                 + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True, width=120))
    print(f"wrote {p}: {len(cfg['record'])} keys, status {stat_key}, {len(cont)} containers, {len(proc)} processes, "
          f"HMI adb {adb or '-'}; §13 scenarios in the UC: {', '.join(f['scenarios']) or '-'}")
    if cfg["stack"]["studio"]:
        ss = cfg["stack"]["studio"]
        print(f"Studio stack (card {ss['card'] or '-'}): {', '.join(ss['containers'])}; {', '.join(ss['processes'])}")
    if unknown:
        print(f"WARN ECUs without a runtime entry in config.yaml liverun.ecu_runtime: {', '.join(unknown)}")


# ───────────── validate: the plan against the UC (keys, enum values, scenario IDs, vocabulary)

def cmd_validate(a):
    ws, _ = workspace(a.req)
    c, f = load_cfg(ws), uc_facts(ws)
    uc_keys = {s["key"] for s in f["signals"]}
    extra = {e["key"] for e in c.get("extra_keys", []) if e.get("why")}
    known = uc_keys | extra
    errs, warns = [], []
    for k in c.get("record", []):
        if k not in known:
            errs.append(f"record key {k} is not in UC §4 nor in extra_keys (with a why)")
    stt = c.get("status") or {}
    names = {str(k): v for k, v in (stt.get("names") or {}).items()}
    for v in stt.get("active", []):
        if names and str(v) not in names and str(v) not in names.values():
            errs.append(f"status.active {v} is not a value of {stt.get('key')}")

    def val_ok(key, v):
        if key == stt.get("key") and names:
            vs = v if isinstance(v, list) else [v]
            bad = [x for x in vs if str(x) not in names and str(x) not in names.values()]
            if bad:
                errs.append(f"{key}: {bad} not in {names}")
    for k in c.get("keepalive", []):
        if k.get("key") not in known:
            errs.append(f"keepalive key {k.get('key')} not in the UC")
    ids = set()
    if not c.get("scenarios"):
        errs.append("no scenarios: run the sim agent (nivi-live-run-plan)")
    for s in c.get("scenarios", []):
        sid = s.get("id")
        if sid in ids:
            errs.append(f"duplicate scenario id {sid}")
        ids.add(sid)
        base = re.match(r"(SYS-T-\d+|S\d+[a-z]?|ST-\d+)", str(sid))
        if not base or (base.group(1) not in f["scenarios"] and base.group(1)[:-1] not in f["scenarios"]
                        and re.sub(r"[a-z]$", "", base.group(1)) not in f["scenarios"]):
            errs.append(f"scenario {sid}: not a §13 scenario of the UC ({', '.join(f['scenarios'])})")
        if not s.get("refs"):
            warns.append(f"scenario {sid}: no refs (SYS IDs it verifies)")
        stim = s.get("stimulus") or {}
        if stim.get("type") not in STIMULI:
            errs.append(f"scenario {sid}: stimulus.type must be one of {sorted(STIMULI)}")
        if stim.get("type") == "carla":
            t = CARLA_TEMPLATES.get(stim.get("template"))
            if t is None or stim.get("target") not in t:
                errs.append(f"scenario {sid}: carla template/target must be one of {CARLA_TEMPLATES}")
        for put in stim.get("puts", []) if stim.get("type") == "zenoh" else []:
            if put.get("key") not in known:
                errs.append(f"scenario {sid}: zenoh put key {put.get('key')} not in the UC")
        if not stim.get("say"):
            warns.append(f"scenario {sid}: no stimulus.say (what the PO does / sees)")
        if not s.get("expect"):
            errs.append(f"scenario {sid}: no expect checks")
        for e in s.get("expect", []):
            if e.get("check") not in CHECKS:
                errs.append(f"scenario {sid}: check {e.get('check')} not in {sorted(CHECKS)}")
            if e.get("key") not in known:
                errs.append(f"scenario {sid}: expect key {e.get('key')} not recorded / not in the UC")
            elif e.get("key") not in c.get("record", []):
                errs.append(f"scenario {sid}: expect key {e.get('key')} is not in record")
            if e.get("check") == "step" and e.get("by") not in c.get("record", []):
                errs.append(f"scenario {sid}: step needs `by:` = a recorded key (the event key)")
            if e.get("check") in ("max", "min", "all") and e.get("op") not in OPS:
                errs.append(f"scenario {sid}: {e.get('check')} needs op in {sorted(OPS)}")
            val_ok(e.get("key"), e.get("value") if e.get("check") != "sequence" else e.get("values"))
    if c.get("planned_for") != f["uc_version"]:
        warns.append(f"planned_for {c.get('planned_for')} != UC version {f['uc_version']}: re-plan")
    for w in warns:
        print("WARN", w)
    for e in errs:
        print("ERR ", e)
    print(f"VALIDATE {'PASS' if not errs else 'FAIL'}: {len(c.get('scenarios', []))} scenarios, {len(errs)} errors, "
          f"{len(warns)} warnings")
    sys.exit(1 if errs else 0)


# ───────────── preflight

CRASH = re.compile(r"Segmentation fault|core dumped|Aborted|terminate called|Bus error|Killed\b")


def studio_mode(fc=None):
    """P-005: X-Verse Studio is running (its API process), so the live stack is Studio's."""
    ss = (fc if fc is not None else factory_cfg()).get("studio_stack") or {}
    return bool(ss) and process_running(ss.get("detect", "/.venv/bin/xverse-studio"))


def studio_stack(ecus, fc, running=()):
    """Pure (P-005): the Studio live stack for the UC's ECUs. The card is the first one whose containers all run (the
    UC's cards first), else the UC's card. Returns {card, ecus, containers, processes, router, health_ecus}."""
    ss, rt = fc.get("studio_stack") or {}, fc.get("ecu_runtime") or {}
    cards = ss.get("cards") or {}
    mine = [n for n, cd in cards.items() if set(cd.get("ecus") or []) & set(ecus)]
    order = mine + [n for n in cards if n not in mine]
    live = [n for n in order if running and all(x in running for x in cards[n].get("containers") or [])]
    card = (live or mine or [None])[0]
    cd = cards.get(card) or {}
    skip = set(ss.get("launcher_ecus") or []) | {e for c in cards.values() for e in c.get("ecus") or []}
    cont = list(cd.get("containers") or [])
    proc = [ss.get("router_process", "zenohd")] + list(ss.get("processes") or [])
    for e in ecus:
        if e in skip:
            continue
        cont += [x for x in (rt.get(e) or {}).get("containers") or [] if x not in cont]
        proc += [x for x in (rt.get(e) or {}).get("processes") or [] if x not in proc]
    # P-005 review: the card's ECUs AND the UC's other (non-launcher, non-card) ECUs; ecu_health keeps those with a
    # `health` block, and FAILs in Studio mode when none was checked
    health = list(cd.get("ecus") or []) + [e for e in ecus if e not in skip and e not in (cd.get("ecus") or [])]
    return {"card": card, "card_name": cd.get("name", card), "ecus": list(ecus), "containers": cont, "processes": proc,
            "router": ss.get("router_process", "zenohd"), "health_ecus": health, "driver": cd.get("driver")}


NATIVE_PYGAME = "native-pygame"


def auto_drive_unsupported(st):
    """Pure (P-005 review): '' or why the factory cannot auto-drive the Studio card `st` (studio_stack). A card whose
    input surface is Studio's native pygame window publishes acc_pedal_sts all the time (0.0 idle) and never yields,
    and Studio offers no driver API for it: every scenario would end BENCH."""
    if st and st.get("driver") == NATIVE_PYGAME:
        return (f"auto-drive not supported: card {st.get('card_name') or st.get('card')} uses the native pygame driver "
                "(Studio offers no driver API for it)")
    return ""


def live_stack(c, ws=None, fc=None):
    """The stack preflight/health check: Studio's (card in use) when Studio runs, else live-run.yaml's (legacy)."""
    fc = fc if fc is not None else factory_cfg()
    if not studio_mode(fc):
        return None
    ecus = ((c or {}).get("stack") or {}).get("studio", {}) or {}
    ecus = ecus.get("ecus") or (uc_facts(ws)["ecus"] if ws else [])
    running = set(sh("docker", "ps", "--format", "{{.Names}}").stdout.split())
    return studio_stack(ecus, fc, running)


def pidin_names(text):
    """Pure: process names (basename of the 3rd column) of a QNX `pidin` listing, header skipped (healthcheck.sh)."""
    out = []
    for ln in (text or "").splitlines()[1:]:
        f = ln.split()
        if len(f) >= 3:
            out.append(f[2].rsplit("/", 1)[-1])
    return out


def health_probe_rows(ecu, hl, docker_health, pidin_text):
    """Pure (P-005): rows of an ECU's own health probe: docker health status, and the PVM processes in its pidin."""
    rows = []
    cont = hl.get("container")
    if hl.get("docker_health"):
        want = hl["docker_health"]
        rows.append((docker_health == want, f"ECU {ecu}: {cont} docker health {want}",
                     f"health is {docker_health or 'none'}"))
    if hl.get("pvm_processes"):
        names = set(pidin_names(pidin_text))
        dead = [x for x in hl["pvm_processes"] if x not in names]
        rows.append((not dead and bool(names), f"ECU {ecu}: PVM processes {', '.join(hl['pvm_processes'])} "
                     f"({hl.get('pidin', '/run/hpc/pidin')})",
                     "no pidin data" if not names else f"NOT RUNNING: {', '.join(dead)}"))
    return rows


def ecu_health(min_up=20, replaced=(), ecus=None, studio=False):
    """v0.19.15 (PO 2026-11-10, PR-005): every ECU with a `health` entry in config.yaml liverun.ecu_runtime is checked
    before (and after) a drive: its container has run >= min_up s, every process its entrypoint must keep running is
    alive, and its log since the start has no crash line. Returns [(ok, what, detail)]. Read-only (ps, docker logs).
    P-005: `ecus` limits it to those ECUs (Studio: the card's); legacy mode skips `studio_only` entries; an entry may
    add its own probe (`docker_health`, `pidin` + `pvm_processes`)."""
    rows = []
    for ecu, v in (factory_cfg().get("ecu_runtime") or {}).items():
        hl = (v or {}).get("health") or {}
        cont = hl.get("container")
        if not cont or (ecus is not None and ecu not in ecus and cont not in replaced) \
                or (hl.get("studio_only") and not studio):
            continue
        if cont in replaced:
            # L-24 (REQ-002 2026-11-14): the card under test REPLACES this container and refuses to start while it
            # runs, so it must be stopped, not healthy.
            up = sh("docker", "inspect", "-f", "{{.State.Running}}", cont).stdout.strip() == "true"
            rows.append((not up, f"ECU {ecu}: container {cont} stopped (replaced by the card under test)",
                         "running: stop it, the card refuses to start while it runs" if up else ""))
            continue
        st = sh("docker", "inspect", "-f", "{{.State.Running}} {{.State.StartedAt}}", cont).stdout.split()
        if not st or st[0] != "true":
            rows.append((False, f"ECU {ecu}: container {cont} running", "not running"))
            continue
        try:
            up = time.time() - dt.datetime.fromisoformat(st[1][:26].rstrip("Z")).replace(tzinfo=dt.timezone.utc).timestamp()
        except ValueError:
            up = min_up
        if up < min_up:
            time.sleep(min_up - up)
        if hl.get("processes"):
            ps = sh("docker", "exec", cont, "sh", "-c", "ps -eo args 2>/dev/null || cat /proc/[0-9]*/cmdline | tr '\\0' ' '").stdout
            exe = {Path(ln.split()[0]).name for ln in ps.splitlines() if ln.split()}   # argv0 only (not the arguments)
            dead = [x for x in hl.get("processes") or [] if not any(re.match(rf"{x}(\.exe)?$", e) for e in exe)]
            rows.append((not dead, f"ECU {ecu}: processes {', '.join(hl.get('processes') or [])}",
                         f"NOT RUNNING: {', '.join(dead)}" if dead else ""))
        if hl.get("docker_health") or hl.get("pvm_processes"):
            dh = sh("docker", "inspect", "-f", "{{if .State.Health}}{{.State.Health.Status}}{{end}}", cont).stdout.strip()
            pid = sh("docker", "exec", cont, "cat", hl.get("pidin", "/run/hpc/pidin")).stdout if hl.get("pvm_processes") else ""
            rows += health_probe_rows(ecu, hl, dh, pid)
        lg = sh("sh", "-c", f"timeout 60 docker logs --since {st[1]} {cont} 2>&1 | grep -m 5 -E "
                f"'{CRASH.pattern}'", timeout=90).stdout.strip()
        rows.append((not lg, f"ECU {ecu}: no crash in its log since the start ({st[1][:19]})", lg[:600]))
    if studio and not rows:       # P-005 review: an empty ECU list must never pass by checking nothing
        rows.append((False, "ECU health: at least one ECU checked",
                     f"no ECU with a liverun.ecu_runtime.<ecu>.health block among {', '.join(ecus or []) or 'none'}"))
    return rows


def cmd_health(a):
    rep_ = tuple(x for x in (getattr(a, "replaced", "") or "").split(",") if x)
    ws, _ = workspace(a.req)
    cp = cfg_path(ws)
    st = live_stack(yaml.safe_load(cp.read_text()) if cp.exists() else {}, ws)
    if st:
        print(f"Studio mode: card {st['card'] or '-'}, health of {', '.join(st['health_ecus']) or '-'}")
    rows = ecu_health(replaced=rep_, ecus=st["health_ecus"] if st else None, studio=bool(st))
    for ok, what, det in rows:
        print(f"{'OK  ' if ok else 'FAIL'} {what}" + (f"  → {det}" if det and not ok else ""))
    bad = [w for ok, w, _ in rows if not ok]
    print("ECU HEALTH " + ("PASS" if not bad else "FAIL"))
    sys.exit(1 if bad else 0)


def pi_reachable():
    try:
        with socket.create_connection(PI, timeout=3):
            return True
    except OSError:
        return False


def process_running(pat):
    """v0.19.25: pgrep -f, else cwd + args (the launcher starts e.g. the VCU as `python3 main.py` in
    vecu/vcu_zenoh/src: its command line has no path, so `vcu_zenoh/src/main.py` is matched on cwd + argument)."""
    if sh("pgrep", "-f", pat).returncode == 0:
        return True
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            cwd = os.readlink(d / "cwd")
            args = (d / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if any(a and pat in f"{cwd}/{a.decode(errors='replace')}" for a in args[1:]):
            return True
    return False


def cmd_preflight(a):
    ws, _ = workspace(a.req)
    c = load_cfg(ws)
    ok = True

    def row(good, what, hint=""):
        nonlocal ok
        ok &= bool(good)
        print(f"{'OK  ' if good else 'FAIL'} {what}" + (f"  → {hint}" if hint and not good else ""))

    row(not pi_reachable(), "external board (Pi 172.31.42.22) unreachable",
        "constitution v1.3: no factory runtime work while the Pi is on the network")
    running = set(sh("docker", "ps", "--format", "{{.Names}}").stdout.split())
    st = live_stack(c, ws)
    if st:       # P-005: X-Verse Studio runs: its card's stack, not the old launcher's
        print(f"     Studio mode: card {st['card_name'] or '-'} (UC ECUs {', '.join(st['ecus'])})")
        why = auto_drive_unsupported(st) if getattr(a, "auto_drive", False) else ""
        if why:      # P-005 review: one clear row; the drive then goes to the attended live run (B14-live)
            row(False, why, "the PO drives it attended (/nivi-live-run)")
        for n in st["containers"]:
            row(n in running, f"container {n} running", f"start the card '{st['card_name']}' in X-Verse Studio")
        for p in st["processes"]:
            row(process_running(p), f"{'Zenoh router ' if p == st['router'] else ''}process {p} running",
                f"start the card '{st['card_name']}' in X-Verse Studio")
    else:
        for n in c.get("stack", {}).get("containers", []):
            row(n in running, f"container {n} running", "the PO starts the stack (python3 run_autoverse.py …)")
        for p in c.get("stack", {}).get("processes", []):
            row(process_running(p), f"process {p} running", "start CARLA / the launcher")
    adb = c.get("screenshot", {}).get("adb")
    if adb:
        sh("adb", "connect", adb)
        row(sh("adb", "-s", adb, "get-state").stdout.strip() == "device", f"adb {adb} (X-Verse cuttlefish)",
            "cuttlefish not up yet (constitution v1.4: never a phone emulator)")
    d = c.get("delivery")
    rc = ws / "30-system-verification" / "deployed-rc.json"
    if rc.exists() and json.loads(rc.read_text()).get("ok"):
        # v0.19.14: the factory deployed the release candidate (rcdeploy.py): check that, not an older delivery
        pl = sh(sys.executable, str(Path(__file__).resolve().parent / "rcdeploy.py"), "plan", a.req, "--no-build",
                "--json", timeout=300).stdout
        try:
            pl = json.loads(pl[pl.index("{"):])
        except ValueError:
            pl = {}
        row(pl.get("deployed_rc"), "release candidate deployed (rcdeploy.py)", "phaseb B14-deploy (PO decision)")
        for k, v in (pl.get("repos") or {}).items():
            print(f"     {k}: {v['state']} ({v['at_rc']}/{v['files']} files at the release candidate)")
        d = None
    if d:
        s = sh(str(Path(d).expanduser()), "status", timeout=60).stdout
        row(s and "not applied" not in s and "changed" not in s, f"delivery applied ({d})",
            f"{d} apply (working tree only, with undo)")
        print("     " + s.strip().replace("\n", "\n     "))
    for good, what, det in ecu_health(ecus=st["health_ecus"] if st else None, studio=bool(st)):   # v0.19.15, PR-005
        row(good, what, (det + " → ECU HEALTH FAIL: restart the stack") if det else "")
    free = shutil.disk_usage(Path.home()).free / 1e9
    row(free > 5, f"disk free {free:.1f} GB", "diskguard.py clean")
    print("PREFLIGHT " + ("PASS" if ok else "FAIL"))
    sys.exit(0 if ok else 1)


# ───────────── arm / stop: background helpers, pids in <run>/pids.json

ZHEAD = "import sys; sys.path.insert(0, %r); from liverun_drive import zenoh_open\n" % str(Path(__file__).resolve().parent)
RECORDER = ZHEAD + r'''
import json, sys, time
out = open(sys.argv[1], "a"); keys = sys.argv[2:]
s = zenoh_open()
subs = [s.declare_subscriber(k, lambda smp, k=k: (out.write(json.dumps({"t": time.time(), "k": k,
        "v": smp.payload.to_string()}) + "\n"), out.flush())) for k in keys]
while True: time.sleep(1)
'''
KEEPALIVE = ZHEAD + r'''
import sys, time
key, val, per = sys.argv[1], sys.argv[2], float(sys.argv[3])
s = zenoh_open(); p = s.declare_publisher(key)
while True: p.put(val); time.sleep(per)
'''
SNAPPER = ZHEAD + r'''
import subprocess, sys, time
out, adb, disps, key = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]; active = set(sys.argv[5:]); cur = ["?"]
disps = [d.split(":", 1) for d in disps.split(",") if d] or [["", "screen"]]   # id:name per cuttlefish display
s = zenoh_open(); sub = s.declare_subscriber(key, lambda smp: cur.__setitem__(0, smp.payload.to_string()))
while True:
    v = cur[0]
    if v in active:   # capture back to back while the state is active; the file name is the state at capture start
        t = time.time()
        for did, name in disps:
            cmd = ["adb", "-s", adb, "exec-out", "screencap"] + (["-d", did] if did else []) + ["-p"]
            with open(f"{out}/s{v}-{int(t*1000)}-{name}.png", "wb") as fh: subprocess.run(cmd, stdout=fh, timeout=15)
        print(time.strftime("%H:%M:%S"), "state", v, "->", cur[0], f"{(time.time()-t)*1000:.0f} ms", flush=True)
    else:
        time.sleep(0.02)
'''


def parse_displays(text):
    """Pure (P-005): [(id, name)] of `dumpsys SurfaceFlinger --display-id` on the X-Verse cuttlefish (several displays:
    `screencap -p` without -d fails). HWC display n -> name `hwc<n>` (main = hwc0); a virtual display -> its
    displayName (e.g. Cluster-App-VD), made file-name safe."""
    out = []
    for m in re.finditer(r"^Display (\d+) \(([^)]*)\)[^\n]*", text or "", re.M):
        hwc = re.match(r"HWC display (\d+)", m.group(2))
        dn = re.search(r'displayName="([^"]*)"', m.group(0))
        name = f"hwc{hwc.group(1)}" if hwc else (dn.group(1) if dn and dn.group(1) else f"display{m.group(1)}")
        out.append((m.group(1), re.sub(r"[^A-Za-z0-9_.-]+", "_", name)))
    return out


def displays(adb, want="auto"):
    """The displays to capture: `auto` = every display the cuttlefish lists, else an explicit id (or list of ids)."""
    found = parse_displays(sh("adb", "-s", adb, "shell", "dumpsys", "SurfaceFlinger", "--display-id").stdout)
    if want in (None, "auto"):
        return found
    ids = [str(x) for x in (want if isinstance(want, list) else [want])]
    names = dict(found)
    return [(i, names.get(i, f"display{i}")) for i in ids]


def screencap(adb, run_snaps, prefix, disps):
    for did, name in disps or [("", "screen")]:
        with open(run_snaps / f"{prefix}-{name}.png", "wb") as fh:
            subprocess.run(["adb", "-s", adb, "exec-out", "screencap"] + (["-d", did] if did else []) + ["-p"],
                           stdout=fh, timeout=15)


def spawn(run, name, args, log):
    f = open(run / log, "a")
    p = subprocess.Popen(args, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
    return {"name": name, "pid": p.pid}


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, ValueError, TypeError):
        return False
    except PermissionError:
        return True
    return True


def stale_current(ws):
    """v0.27.1 (audit #12): CURRENT is stale when every helper pid its run recorded is dead (a drive killed by a
    timeout never ran `stop`): clear it so the next arm works. Returns True when it was cleared."""
    cur = live_dir(ws) / "CURRENT"
    run = Path(cur.read_text().strip())
    try:
        pids = [p.get("pid") for p in json.loads((run / "pids.json").read_text())]
    except (OSError, ValueError):
        pids = []
    if any(pid_alive(p) for p in pids):
        return False
    cur.unlink(missing_ok=True)
    carla_cleanup(run) if run.exists() else None
    print(f"cleared a stale CURRENT ({run}: no helper process alive)")
    return True


def write_rc(ws, run):
    """v0.27.1 (audit #7): the release candidate this run is made on (deployed-rc.json when the factory deployed it),
    kept in the run folder, so phaseb.py never stamps an old run with a newer release candidate."""
    f = ws / "30-system-verification" / "deployed-rc.json"
    try:
        d = json.loads(f.read_text()) if f.exists() else {}
    except ValueError:
        d = {}
    (run / "rc.json").write_text(json.dumps({"release_candidate": d.get("release_candidate") if d.get("ok") else None,
                                             "deployed_at": d.get("at"), "armed": datetime.now().isoformat(
                                                 timespec="seconds")}, indent=1))


def cmd_arm(a):
    ws, _ = workspace(a.req)
    c = load_cfg(ws)
    if (live_dir(ws) / "CURRENT").exists():
        if not stale_current(ws):
            sys.exit(f"a run is armed: {(live_dir(ws) / 'CURRENT').read_text().strip()} (liverun.py stop first)")
    if pi_reachable():
        sys.exit("the Pi is reachable: no factory runtime work (constitution v1.3)")
    run = live_dir(ws) / f"{datetime.now():%Y%m%d-%H%M%S}-{a.name}"
    (run / "snaps").mkdir(parents=True)
    tmp = run / ".helpers"
    tmp.mkdir()
    for n, src in (("recorder.py", RECORDER), ("keepalive.py", KEEPALIVE), ("snapper.py", SNAPPER)):
        (tmp / n).write_text(src)
    procs = [spawn(run, "recorder", [sys.executable, str(tmp / "recorder.py"), str(run / "zenoh.jsonl"), *c["record"]],
                   "recorder.log")]
    for k in c.get("keepalive", []):
        procs.append(spawn(run, f"keepalive {k['key']}", [sys.executable, str(tmp / "keepalive.py"), k["key"],
                                                            str(k["value"]), str(k.get("period_s", 1))], "keepalive.log"))
    sc, stt = c.get("screenshot", {}), c.get("status", {})
    if sc.get("adb") and stt.get("key") and stt.get("active"):
        ds = displays(sc["adb"], sc.get("display", "auto"))       # P-005: every cuttlefish display, named
        inv = {str(v): str(k) for k, v in (stt.get("names") or {}).items()}      # names or numbers -> wire values
        procs.append(spawn(run, "snapper", [sys.executable, str(tmp / "snapper.py"), str(run / "snaps"), sc["adb"],
                                            ",".join(f"{i}:{n}" for i, n in ds), stt["key"],
                                            *[inv.get(str(x), str(x)) for x in stt["active"]]], "snapper.log"))
        screencap(sc["adb"], run / "snaps", "start", ds)
    lc = c.get("logcat", {})
    if lc.get("adb") and lc.get("filter"):
        procs.append(spawn(run, "logcat", ["adb", "-s", lc["adb"], "logcat", "-v", "time", "-T", "1",
                                           *lc["filter"].split(), "*:S"], "cluster-logcat.txt"))
    (run / "pids.json").write_text(json.dumps(procs, indent=1))
    write_rc(ws, run)
    (run / "scenarios.yaml").write_text(yaml.safe_dump(c.get("scenarios", []), sort_keys=False, allow_unicode=True))
    (live_dir(ws) / "CURRENT").write_text(str(run))
    print(f"ARMED {run}")
    for p in procs:
        print(f"  {p['name']} pid {p['pid']}")
    for s in c.get("scenarios", []):
        st = s.get("stimulus") or {}
        print(f"  scenario {s.get('id')} [{st.get('type')}{' ' + st.get('target', '') if st.get('type') == 'carla' else ''}]: "
              f"{st.get('say', '')}  → liverun.py stim {a.req} {s.get('id')}")


def cmd_stop(a):
    ws, _ = workspace(a.req)
    cur = live_dir(ws) / "CURRENT"
    if not cur.exists():
        sys.exit("no armed run")
    run = Path(cur.read_text().strip())
    for p in json.loads((run / "pids.json").read_text()):
        try:
            os.killpg(p["pid"], signal.SIGTERM)
            print(f"stopped {p['name']} ({p['pid']})")
        except ProcessLookupError:
            print(f"{p['name']} ({p['pid']}) already gone")
    cur.unlink()
    carla_cleanup(run)
    shutil.rmtree(run / ".helpers", ignore_errors=True)
    print(f"STOPPED {run}; next: liverun.py report {a.req} --run {run}")


def cmd_status(a):
    ws, _ = workspace(a.req)
    cur = live_dir(ws) / "CURRENT"
    if not cur.exists():
        print("no armed run; runs:", *sorted(p.name for p in live_dir(ws).glob("2*")) if live_dir(ws).exists() else ["-"])
        return
    run = Path(cur.read_text().strip())
    n = sum(1 for _ in open(run / "zenoh.jsonl")) if (run / "zenoh.jsonl").exists() else 0
    print(f"ARMED {run}: {n} samples, {len(list((run / 'snaps').glob('*.png')))} screenshots")


# ───────────── stim: mark a scenario start in the armed run and apply its stimulus (po | zenoh | carla)

def armed_run(ws):
    cur = live_dir(ws) / "CURRENT"
    if not cur.exists():
        sys.exit("no armed run: liverun.py arm first")
    return Path(cur.read_text().strip())


def carla_cleanup(run):
    ids = run / "carla-actors.json"
    if ids.exists():
        r = sh(sys.executable, str(Path(__file__).with_name("carla_stim.py")), "destroy", "--ids", str(ids), timeout=30)
        print((r.stdout + r.stderr).strip())


def cmd_stim(a):
    ws, _ = workspace(a.req)
    c, run = load_cfg(ws), armed_run(ws)
    with open(run / "marks.jsonl", "a") as fh:
        fh.write(json.dumps({"t": time.time(), "id": "__end__" if a.end else a.scenario}) + "\n")
    if a.end:
        carla_cleanup(run)
        print(f"END marked in {run.name}")
        return
    s = next((x for x in c.get("scenarios", []) if x.get("id") == a.scenario), None)
    if s is None:
        sys.exit(f"no scenario {a.scenario}; known: {[x.get('id') for x in c.get('scenarios', [])]}")
    st = s.get("stimulus") or {}
    if st.get("type") == "carla":
        carla_cleanup(run)          # one target at a time
        args = [sys.executable, str(Path(__file__).with_name("carla_stim.py")), st.get("template", "spawn_ahead"),
                "--target", st["target"], "--distance", str(st.get("distance_m", 60)), "--out", str(run / "carla-actors.json")]
        if st.get("blueprint"):
            args += ["--blueprint", st["blueprint"]]
        if st.get("ego_speed_kmh"):
            args += ["--ego-speed-kmh", str(st["ego_speed_kmh"])]
        if getattr(a, "along", None):
            args += ["--along", a.along]
        r = sh(*args, timeout=40)
        print((r.stdout + r.stderr).strip())
        if r.returncode:
            sys.exit(f"CARLA stimulus failed for {a.scenario}")
    elif st.get("type") == "zenoh":
        z = zenoh_open()
        for put in st.get("puts", []):
            time.sleep(float(put.get("after_s", 0)))
            z.put(put["key"], str(put["value"]))
            print(f"put {put['key']} = {put['value']}")
        z.close()
    print(f"SCENARIO {a.scenario} started at {datetime.now():%H:%M:%S}")
    if st.get("say"):
        print(f"  PO: {st['say']}")
    for e in s.get("expect", []):
        print(f"  expect: {describe(e)}")


# ───────────── checks (deterministic PASS / FAIL per scenario window)

def uc_criteria(c, ws):
    """v0.19: the UC's executable §13 criteria per scenario (criteria.py); empty when the UC has none."""
    try:
        import criteria
        uc = ws / c["uc"] if ws and c.get("uc") else None
        if not uc or not uc.exists():
            return None, []
        f = criteria.uc_facts(uc)
        return f, [x for x in f["criteria"] if isinstance(x, dict)]
    except Exception:  # noqa: BLE001
        return None, []


def scenario_verdicts(c, run, by, t_end, ws=None):
    marks = []
    if (run / "marks.jsonl").exists():
        marks = [json.loads(x) for x in (run / "marks.jsonl").read_text().splitlines() if x.strip()]
    stt = c.get("status") or {}
    names = {str(k): v for k, v in (stt.get("names") or {}).items()}
    names["__key__"] = stt.get("key")
    scen = {s["id"]: s for s in c.get("scenarios", [])}
    f, crit = uc_criteria(c, ws)
    import criteria
    out = []
    for i, m in enumerate(marks):
        if m["id"] == "__end__" or m["id"] not in scen:
            continue
        t0, t1 = m["t"], marks[i + 1]["t"] if i + 1 < len(marks) else t_end
        checks = []
        for e in scen[m["id"]].get("expect", []):
            v, ev = evaluate(e, by.get(e["key"], []), t0, t1, names, by.get(e.get("by"), []))
            checks.append({"check": describe(e), "verdict": v, "evidence": ev, "ref": e.get("ref")})
        # v0.19: the UC's own executable §13 criteria of this scenario are always judged too (source: UC)
        sid = criteria.scenario_of(m["id"], f["scenarios"]) if f else None
        for x in crit:
            if x.get("scenario") != sid or (x.get("marks") and m["id"] not in x["marks"]):
                continue
            e = criteria.to_expect(f, x)
            if not e["key"]:
                continue
            v, ev = evaluate(e, by.get(e["key"], []), t0, t1, {**f["signals"][e["key"]]["enum"], "__key__": e["key"]},
                             by.get(e.get("by"), []))
            checks.append({"check": describe(e), "verdict": v, "evidence": ev, "ref": e.get("ref"),
                           "source": f"UC §13 {x.get('id')}"})
        verdict = "PASS" if checks and all(x["verdict"] == "PASS" for x in checks) else \
            "FAIL" if any(x["verdict"] == "FAIL" for x in checks) else "NO DATA"
        out.append({"scenario": m["id"], "attempt_at": datetime.fromtimestamp(t0).strftime("%H:%M:%S"),
                    "duration_s": round(t1 - t0, 1), "verdict": verdict, "checks": checks,
                    "refs": scen[m["id"]].get("refs", [])})
    return out


# ───────────── drive (v0.16): the factory runs the whole live run itself (auto-driver, no PO at the wheel)

def cmd_drive(a):
    from argparse import Namespace
    from liverun_drive import Driver, SetupError, drive_params
    ws, _ = workspace(a.req)
    c = load_cfg(ws)
    hold = nivi_paths.HOME / "PO-DRIVING"
    if hold.exists():      # the PO is driving the X-Verse by hand: never take the wheel (remove the file to allow)
        sys.exit(f"auto-drive held: {hold} exists (the PO is driving)")
    try:
        cmd_preflight(Namespace(req=a.req, auto_drive=True))
    except SystemExit as e:
        if e.code:
            sys.exit("preflight FAIL: no auto-drive")
    scen = [s for s in c.get("scenarios", []) if not a.only or s["id"] in a.only.split(",")]
    if not scen:
        sys.exit("no scenarios to drive")
    mode = "studio" if studio_mode() else "legacy"     # P-005: Studio's driver contract on Zenoh (liverun_drive.py)
    cmd_arm(Namespace(req=a.req, name=a.name))
    run = armed_run(ws)
    cc = factory_cfg().get("carla", {})
    extra = {(drive_params(s).get("brake_at") or {}).get("key") for s in scen} - {None}
    log = open(run / "drive.log", "a")
    drv, results = None, []
    try:
        try:
            drv = Driver(log, cc.get("host", "127.0.0.1"), cc.get("port", 2000), extra_keys=extra, mode=mode)
        except SetupError as e:
            log.write(f"SETUP FAIL: {e}\n")
            sys.exit(f"no auto-drive: {e}")
        drv.wait("vehicle speed samples on Zenoh", lambda: drv.age("vehicle/status/velocity_status") < 1.0, 15)
        for s in scen:
            d = drive_params(s)
            st = s.get("stimulus") or {}
            r = {"scenario": s["id"], "drive": d}
            drv.log(f"== {s['id']}: {st.get('say', '')}")
            try:
                drv.cruise_off()
                drv.place_on_straight(need_m=float(st.get("distance_m", 60)) + d["speed_kmh"] * 1.5 + 20)
                if d.get("aeb", "on") == "on":
                    drv.aeb_on()
                # the target is placed on the lane before the start (no teleport while moving): scenario distance
                # plus the run-up to cruise speed (~v^2/2a, a ~ 3 m/s^2, + 1.5 s settle); real gap logged at start
                v = float(d["speed_kmh"]) / 3.6
                lead = round(float(st.get("distance_m", 60)) + v * v / 6.0 + 1.5 * v)
                tid = None
                if st.get("type") == "carla":
                    sa = [sys.executable, str(Path(__file__).with_name("carla_stim.py")), st.get("template", "spawn_ahead"),
                          "--target", st["target"], "--distance", str(lead), "--out", str(run / "carla-actors.json")]
                    if st.get("blueprint"):
                        sa += ["--blueprint", st["blueprint"]]
                    rr = sh(*sa, timeout=40)
                    drv.log((rr.stdout + rr.stderr).strip())
                    if rr.returncode:
                        raise SetupError(f"CARLA spawn failed: {(rr.stdout + rr.stderr).strip()[-200:]}")
                    tid = json.loads((run / "carla-actors.json").read_text())[-1]["id"]
                elif st.get("type") == "zenoh":
                    raise SetupError("zenoh stimuli are not auto-driven yet (liverun.py stim by hand)")
                r["set_speed"] = drv.to_speed_and_cruise(float(d["speed_kmh"]))
                g = drv.target_geometry(tid) if tid else None
                r["speed_at_start"] = round(drv.speed(), 1)
                r["target_at_start"] = {"ahead_m": round(g[0], 1), "lateral_m": round(g[1], 2)} if g else None
                with open(run / "marks.jsonl", "a") as fh:      # the scenario window opens at cruise engaged
                    fh.write(json.dumps({"t": time.time(), "id": s["id"]}) + "\n")
                drv.log(f"SCENARIO {s['id']} start: {r['speed_at_start']} km/h, target {r['target_at_start']}")
                r.update(drv.run_until_end(d, tid))
                if r.get("target_max_lateral_m") is not None and r["target_max_lateral_m"] > 1.2:
                    r["bench_note"] = "target left the ego path corridor (+-1.2 m): bench, not a feature verdict"
                    drv.log(f"BENCH {s['id']}: {r['bench_note']}")
                cmd_stim(Namespace(req=a.req, scenario=None, end=True))
                r["driven"] = True
            except SetupError as e:
                drv.log(f"SETUP FAIL {s['id']}: {e} (bench: scenario not run)")
                drv.release()
                r.update(driven=False, setup_error=str(e))
                mk = run / "marks.jsonl"       # a failure after the start mark: close the window
                last = mk.read_text().strip().splitlines()[-1:] if mk.exists() else []
                if last and json.loads(last[0])["id"] == s["id"]:
                    cmd_stim(Namespace(req=a.req, scenario=None, end=True))
                else:
                    carla_cleanup(run)
            results.append(r)
            (run / "drive.json").write_text(json.dumps(results, indent=1))
        try:
            drv.cruise_off()
        except SetupError as e:       # P-005 review: a foreign source mid-run must not cost the report
            drv.log(f"final cruise off not done: {e} (bench)")
    finally:
        if drv:
            drv.close()
        log.close()
        cmd_stop(Namespace(req=a.req))
    cmd_report(Namespace(req=a.req, run=str(run)))
    bench = {r["scenario"]: r for r in results if r.get("bench_note") or not r.get("driven")}
    _coverage_section(run, c)
    if bench:      # a bench miss is not a feature verdict: BENCH in report.json (B14 then does not take it as PASS)
        rj = run / "report.json"
        rep = json.loads(rj.read_text())
        for sid, r in bench.items():
            rep.setdefault("scenarios", {})[sid] = "BENCH"
        rep["drive"] = results
        rj.write_text(json.dumps(rep, indent=1))
        with open(run / "report.md", "a") as fh:
            fh.write("\n## Auto-drive bench notes (liverun.py drive)\n")
            for sid, r in bench.items():
                fh.write(f"- **{sid}: BENCH**, {r.get('bench_note') or r.get('setup_error')} "
                         f"(target max lateral {r.get('target_max_lateral_m')} m, max steer_sts {r.get('max_steer_sts')})\n")
    print(f"\nDRIVE DONE {run}: {sum(r.get('driven', False) for r in results)}/{len(results)} scenarios driven "
          f"(drive.log, drive.json, report.md, report.json)")


def _coverage_section(run, c):
    """v0.19: parameter × verdict table of the swept scenarios (scenarios.py) at the end of report.md."""
    import scenarios
    rj = run / "report.json"
    if not rj.exists() or not any(s.get("variant_of") for s in c.get("scenarios", [])):
        return
    with open(run / "report.md", "a") as fh:
        fh.write("\n## Operating-domain coverage (swept scenarios)\n\n"
                 + scenarios.coverage(json.loads(rj.read_text()).get("scenarios", {}), c["scenarios"]) + "\n")


# ───────────── report

def cmd_report(a):
    ws, _ = workspace(a.req)
    c = load_cfg(ws)
    run = Path(a.run) if a.run else max(live_dir(ws).glob("2*"), key=lambda p: p.name)
    rows = []
    for ln in open(run / "zenoh.jsonl"):
        try:
            rows.append(json.loads(ln))
        except ValueError:
            pass
    if not rows:
        sys.exit(f"{run}: no samples recorded")
    t0, t1 = rows[0]["t"], rows[-1]["t"]
    by = collections.defaultdict(list)
    for r in rows:
        by[r["k"]].append(r)
    out = [f"# Live run {run.name} ({a.req}, feature {c.get('feature')})", "",
           f"- recorded {datetime.fromtimestamp(t0):%Y-%m-%d %H:%M:%S} → {datetime.fromtimestamp(t1):%H:%M:%S} "
           f"({t1 - t0:.0f} s), {len(rows)} samples", "", "## Signals", "",
           "| key | samples | rate Hz | min | max | distinct (≤8) |", "|---|---|---|---|---|---|"]
    for k in c["record"]:
        v = by.get(k, [])
        ns = [n for n in (num(r["v"]) for r in v) if n is not None]
        dist = sorted({str(r["v"]) for r in v})
        out.append(f"| `{k}` | {len(v)} | {len(v) / max(t1 - t0, 1):.1f} | {min(ns) if ns else '-'} | "
                   f"{max(ns) if ns else '-'} | {', '.join(dist) if len(dist) <= 8 else 'many'} |")
    missing = [k for k in c["record"] if not by.get(k)]
    stt = c.get("status") or {}
    if stt.get("key") and by.get(stt["key"]):
        names = {str(k): v for k, v in (stt.get("names") or {}).items()}
        inv = {v: k for k, v in names.items()}
        act = {inv.get(str(x), str(x)) for x in stt.get("active", [])}
        eps, start, seq = [], None, []
        for r in by[stt["key"]]:
            v = str(r["v"])
            if v in act:
                if start is None:
                    start, seq = r["t"], [v]
                elif seq[-1] != v:
                    seq.append(v)
            elif start is not None:
                eps.append((start, r["t"], seq, v))
                start = None
        cnt = collections.Counter(str(r["v"]) for r in by[stt["key"]])
        out += ["", f"## `{stt['key']}`: states and active episodes", "",
                "states: " + ", ".join(f"{names.get(k, k)} ×{n}" for k, n in sorted(cnt.items())), "",
                "| # | at | duration ms | states | ended in | context at start |", "|---|---|---|---|---|---|"]
        ctx_keys = [k for k in c["record"] if k != stt["key"]][:4]
        for i, (s0, s1, seq, end) in enumerate(eps, 1):
            ctx = []
            for k in ctx_keys:
                before = [r for r in by.get(k, []) if r["t"] <= s0]
                if before:
                    ctx.append(f"{k.split('/')[-1]}={before[-1]['v'][:8]}")
            out.append(f"| {i} | {datetime.fromtimestamp(s0):%H:%M:%S} | {(s1 - s0) * 1000:.0f} | "
                       f"{' → '.join(names.get(x, x) for x in seq)} | {names.get(end, end)} | {', '.join(ctx)} |")
        if not eps:
            out.append("| – | – | – | no active episode | – | – |")
    shots = sorted((run / "snaps").glob("*.png"))
    out += ["", "## Screenshots", "", f"{len(shots)} in `{run / 'snaps'}`" + (
        ": first per state: " + ", ".join(sorted({p.name.split('-')[0]: p.name for p in shots}.values())) if shots else "")]
    lg = run / "cluster-logcat.txt"
    if lg.exists() and lg.stat().st_size:
        txt = lg.read_text(errors="replace")
        rec = collections.Counter(re.findall(r"status=([A-Z_]+)", txt))
        out += ["", "## What the Android app received (logcat)", "", ", ".join(f"{k} ×{n}" for k, n in rec.most_common())]
    verd = scenario_verdicts(c, run, by, t1, ws)
    out += ["", "## Scenario verdicts (automatic, liverun.py checks)", "",
            "| scenario | at | s | verdict | refs | check | result | evidence |", "|---|---|---|---|---|---|---|---|"]
    for v in verd:
        for j, ck in enumerate(v["checks"]):
            head = f"| {v['scenario']} | {v['attempt_at']} | {v['duration_s']} | **{v['verdict']}** | {', '.join(v['refs'])} " \
                if j == 0 else "| | | | | "
            out.append(head + f"| {ck['check']} | {ck['verdict']} | {ck['evidence']} |")
    done = {v["scenario"] for v in verd}
    for s in c.get("scenarios", []):
        if s.get("id") not in done:
            out.append(f"| {s.get('id')} | – | – | **NOT RUN** | {', '.join(s.get('refs', []))} | – | – | – |")
    final = {}
    for v in verd:
        final[v["scenario"]] = "PASS" if final.get(v["scenario"]) == "PASS" or v["verdict"] == "PASS" else v["verdict"]
    summary = {s.get("id"): final.get(s.get("id"), "NOT RUN") for s in c.get("scenarios", [])}
    (run / "report.json").write_text(json.dumps({"run": str(run), "uc_version": c.get("uc_version"),
                                                 "scenarios": summary, "attempts": verd}, indent=1))
    out += ["", "Summary: " + ", ".join(f"{k} {v}" for k, v in summary.items()), "",
            "## PO observations", ""] + [f"- **{s.get('id')}**: _…_" for s in c.get("scenarios", [])]
    if missing:
        out += ["", "## Not received", "", ", ".join(f"`{k}`" for k in missing)]
    (run / "report.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))
    print(f"\nwrote {run / 'report.md'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("init", "validate", "preflight", "arm", "stim", "stop", "report", "status", "drive", "health"):
        p = sp.add_parser(n)
        p.add_argument("req")
        if n == "init":
            p.add_argument("--force", action="store_true")
        if n == "arm":
            p.add_argument("--name", default="drive")
        if n == "stim":
            p.add_argument("scenario", nargs="?")
            p.add_argument("--end", action="store_true")
        if n == "report":
            p.add_argument("--run")
        if n == "preflight":
            p.add_argument("--auto-drive", action="store_true", help="also check the card can be auto-driven")
        if n == "health":
            p.add_argument("--replaced", default="", help="comma-separated containers the card under test replaces")
        if n == "drive":
            p.add_argument("--name", default="auto")
            p.add_argument("--only", help="comma-separated scenario IDs")
    a = ap.parse_args()
    {"init": cmd_init, "validate": cmd_validate, "preflight": cmd_preflight, "arm": cmd_arm, "stim": cmd_stim,
     "stop": cmd_stop, "report": cmd_report, "status": cmd_status,
     "drive": cmd_drive, "health": cmd_health}[a.cmd](a)


if __name__ == "__main__":
    main()
