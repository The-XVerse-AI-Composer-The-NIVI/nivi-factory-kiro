#!/usr/bin/env python3
"""NIVI Factory external watchdog (audit 2026-11-14 #24): a separate process, no LLM, that reads what Phase B leaves on
disk and raises an alert when a run is hung, dead or moving in circles. The in-process watchdog (phaseb.py
`watchdog()`) only sees a held state lock; this one also sees a dead pid, a silent session and repeated work.

  nivi_watchdog.py scan REQ|--ws <workspace> [--json] [--alert] [--all] [--now ISO]
        one pass; prints the open alerts. --alert also raises them (events.log line + desktop notification), deduped
        in <ws>/.phaseb/watchdog.json. --all: also old (> --since-h) and resolved alerts.
  nivi_watchdog.py watch [--interval 60]
        every interval: scan --alert every request whose Phase B is running or ran in the last --since-h hours.

Inputs (read only): <ws>/.phaseb/events.log, run.lock, state.yaml, heartbeat.json (if present), config.yaml limits.
Detectors:
  STALL      run.lock alive but no event for N min: 45 idle; while an LLM session runs: the role's cap
             (limits.llm_timeout_min_by_role / llm_timeout_min, + 15 min grace) else 60; while a harness check /
             scripted step runs: limits.check_stall_min (default 90; a Studio full suite takes ~55 min).
  DEAD       run.lock present, its pid dead, last event not a HUMAN NODE / ERROR / H2: Phase B died silently.
  REPEAT     same role + package with near-identical summaries (normalised, ratio >= 0.85) twice in a row, or >= 2
             blocked / "no new input" / "no code change" results for one package with no C7 / REOPEN / decision between.
  CHECKS-NO-PROGRESS  >= 2 full harness checks (C4 check results; a C3 tests-phase check starts afresh) of one
             package with only sessions between that changed nothing ("no new input"/"no code change"; reviewers never
             change code). Conservative: a session that ended `done`/`continue` without such words, ended blocked
             without them, or has no end line counts as a change.
  QUESTION-PARKED  a HUMAN NODE / team question unanswered for more than --parked-h hours (info).
Each alert: kind, severity, request, package, evidence (event lines with timestamps), suggested action.

Run it unattended (nothing is installed by this script):
  nohup ~/xverse-factory/scripts/nivi_watchdog.py watch --interval 60 >> ~/xverse-factory/journal/watchdog.log 2>&1 &
or as a systemd --user unit (~/.config/systemd/user/nivi-watchdog.service):
  [Service]
  ExecStart=%h/xverse-factory/scripts/nivi_watchdog.py watch --interval 60
  Restart=on-failure
  [Install]
  WantedBy=default.target
"""
import argparse
import datetime as dt
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1]).expanduser()

TS_RE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:[+-]\d\d:\d\d|Z)?) (.*)$")
START_RE = re.compile(r"^LLM (\d+) ([\w-]+) \(([\w.-]+)\)\s*(\S*)\s+attempt (\d+)")
END_RE = re.compile(r"^LLM (\d+) ([\w-]+) -> (\w+)(?: \[[^\]]*\])?:?\s*(.*)$")
PKG = r"([\w.-]+/[\w./#-]+)"
CHECK_RE = re.compile(r"^C4 " + PKG + r": (?:only tests that are red|\d+ failing test|FLAKY|CIRCLE|"
                      r"attempt failed -> [^:]*: harness check failed)")
C3_RE = re.compile(r"^C3 (?:red check|CR re-entry|freeze gate) " + PKG + r":")
C7_RE = re.compile(r"^C7 " + PKG + r": done")
REOPEN_RE = re.compile(r"^REOPEN " + PKG)
DECISION_RE = re.compile(r"^TEAM DECISION crew:" + PKG)
QUESTION_RE = re.compile(r"^TEAM QUESTION crew:" + PKG)
NOCHANGE_RE = re.compile(r"no new input|no (?:code )?changes?\b|nothing (?:to )?change|unchanged input|"
                         r"nothing new|same (?:input|state) as (?:the )?last", re.I)
BLOCKED_STATUSES = ("blocked",)
CHANGERS = ("builder", "test-writer", "trs-writer", "sw-architect", "config-crew")
CHECK_HINT_RE = re.compile(r"^(?:TL |B1 |B11 |B13 |B14 |C3 |C4 |== B1|== B11|== B13|== B14|LLM \d+ (?:builder|test-writer)"
                           r" -> )")
TERMINAL_RE = re.compile(r"^(?:HUMAN NODE|ERROR|CREW ERROR|== H2|AUTO H2|delivery bundle|PLATFORM candidate)")
OUTSIDE_RE = re.compile(r"^(?:WATCHDOG|CONDUCTOR )")     # lines written by watchdogs / the conductor, not by progress
SEV_RANK = {"info": 0, "warning": 1, "critical": 2}
SIMILAR = 0.85


def parse_ts(s):
    t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def events(text):
    """[(datetime, message, raw line)] of the timestamped lines (continuation lines are dropped)."""
    out = []
    for ln in text.splitlines():
        m = TS_RE.match(ln)
        if m:
            try:
                out.append((parse_ts(m.group(1)), m.group(2), ln))
            except ValueError:
                continue
    return out


def norm(s):
    """A summary without ids, numbers, hashes and punctuation: what is left is what the session says it did."""
    s = re.sub(r"\[[^\]]*\]", " ", s.lower())
    s = re.sub(r"\b[0-9a-f]{7,40}\b", " ", s)
    s = re.sub(r"[\d]+", " ", s)
    s = re.sub(r"[^a-z ]+", " ", s)
    return " ".join(s.split())


def similar(a, b):
    a, b = norm(a), norm(b)
    return bool(a) and bool(b) and difflib.SequenceMatcher(None, a, b).ratio() >= SIMILAR


def limits():
    try:
        return (yaml.safe_load((HOME / "config.yaml").read_text()) or {}).get("limits") or {}
    except (OSError, yaml.YAMLError):
        return {}


def session_cap(role, lim):
    """Minutes an LLM session may run silently: the per-role cap (+15 min grace) when config has one, else 60."""
    by = (lim.get("llm_timeout_min_by_role") or {}).get(role) or lim.get("llm_timeout_min")
    return int(by) + 15 if by else 60


def _alert(kind, sev, pkg, evidence, action, **kw):
    return {"kind": kind, "severity": sev, "package": pkg or "", "evidence": evidence[-6:], "action": action, **kw}


def analyze(text, now=None, lock=None, heartbeat=None, pending=None, lim=None, idle_min=45, parked_h=4.0):
    """Run every detector over an events.log text. lock: None (no run.lock), "alive" or "dead".
    heartbeat: the parsed heartbeat.json or None; pending: state.yaml `pending` (False: state.yaml says none, so a
    HUMAN NODE seen in the log is already answered; None: unknown, use the log).
    Returns alerts (each with `at` = time of its last evidence, `resolved` = a later reset for its package)."""
    lim = limits() if lim is None else lim
    now = now or dt.datetime.now(dt.timezone.utc)
    evs = [e for e in events(text) if e[0] <= now]          # replay: only what had happened by `now`
    alerts = []
    starts = {}                 # (n, role) -> pkg
    open_sess = {}              # (n, role) -> (ts, raw)
    last_res = {}               # (role, pkg) -> (summary, raw)
    blocked = {}                # pkg -> [raw]
    checks = {}                 # pkg -> {"n": checks with no change between, "ev": [raw], "sess": bool, "chg": bool}
    questions = {}              # pkg -> (ts, raw)
    node = None                 # (ts, raw) of a HUMAN NODE not yet followed by a step
    reset_at = {}               # pkg -> ts of the last reset

    def reset(pkg, t):
        blocked.pop(pkg, None)
        checks.pop(pkg, None)
        for k in [k for k in last_res if k[1] == pkg]:
            last_res.pop(k)
        reset_at[pkg] = t

    for t, msg, raw in evs:
        if msg.startswith("WATCHDOG"):
            continue
        m = START_RE.match(msg)
        if m:
            n, role, _, pkg = m.group(1), m.group(2), m.group(3), m.group(4)
            starts[(n, role)] = pkg
            open_sess[(n, role)] = (t, raw)
            if pkg in checks:
                checks[pkg]["sess"] = True
                if role in CHANGERS:
                    checks[pkg]["open"].add((n, role))
            node = None
            continue
        m = END_RE.match(msg)
        if m:
            n, role, status, summ = m.groups()
            open_sess.pop((n, role), None)
            pkg = starts.get((n, role), "")
            if status == "continue" or not pkg:
                continue
            nochange = status in BLOCKED_STATUSES and bool(NOCHANGE_RE.search(summ)) or \
                (status in ("done", "blocked") and bool(re.match(r"no (?:code )?change", summ, re.I)))
            if pkg in checks:
                checks[pkg]["open"].discard((n, role))
                if role in CHANGERS and not nochange:
                    checks[pkg]["chg"] = True
            if role in CHANGERS and status == "done" and not nochange:     # new input from another role
                blocked[pkg] = [b for b in blocked.get(pkg, []) if b[0] == role]
            prev = last_res.get((role, pkg))
            if prev and similar(prev[0], summ) and status != "error":
                alerts.append(_alert("REPEAT", "warning", pkg, [prev[1], raw],
                                     f"{role} gave the same answer twice for {pkg}: stop the loop; route the finding "
                                     "to a role that can fix it (capabilities.who_can_fix) or ask the PO", at=t))
            last_res[(role, pkg)] = (summ, raw)
            if status in BLOCKED_STATUSES or nochange:
                b = blocked.setdefault(pkg, [])
                b.append((role, raw))
                if len(b) == 2:
                    alerts.append(_alert("REPEAT", "warning", pkg, [x[1] for x in b],
                                         f"{pkg}: blocked / no new input twice with no commit between: no further "
                                         "attempt helps; give it new input (CR / fast lane, test writer, PO decision)",
                                         at=t))
            continue
        m = CHECK_RE.match(msg)
        if m:
            pkg = m.group(1) or m.group(2)
            c = checks.get(pkg)
            if c is None or c["chg"] or c["open"]:     # first check, or something changed (or may have)
                checks[pkg] = {"n": 1, "ev": [raw], "sess": False, "chg": False, "open": set()}
            elif c["sess"]:                 # a new check after sessions that changed nothing
                c["n"] += 1
                c["ev"].append(raw)
                c["sess"] = False
                if c["n"] == 2:
                    alerts.append(_alert("CHECKS-NO-PROGRESS", "warning", pkg, list(c["ev"]),
                                         f"{pkg}: the full harness ran again on an unchanged tree: skip the rerun and "
                                         "put the package at a node with the diagnosis", at=t))
            continue                         # same episode (scripted rerun / routing line): not a new check
        m = C3_RE.match(msg)
        if m:                                # a tests-phase check starts a new builder episode
            checks.pop(m.group(1), None)
            continue
        for rx in (C7_RE, REOPEN_RE, DECISION_RE):
            m = rx.match(msg)
            if m:
                reset(m.group(1), t)
                if rx is DECISION_RE:
                    questions.pop(m.group(1), None)
                break
        if msg.startswith("WIDEN "):
            for p in list(checks) + list(blocked):
                reset(p, t)
        m = QUESTION_RE.match(msg)
        if m:
            questions[m.group(1)] = (t, raw)
        if msg.startswith("HUMAN NODE"):
            node = (t, raw)
        elif msg.startswith("== ") or msg.startswith("AUTO DECISION"):
            node = None

    for a in alerts:
        a["resolved"] = reset_at.get(a["package"], a["at"]) > a["at"]

    own = [e for e in evs if not OUTSIDE_RE.match(e[1])]      # Phase B's own events (not the conductor's, not ours)
    last = own[-1] if own else None
    if lock == "dead" and last and not TERMINAL_RE.match(last[1]):
        alerts.append(_alert("DEAD", "critical", "", [last[2]],
                             "Phase B died without a human node or error (run.lock pid gone): check run.log and "
                             "the last session log, then restart it (`phaseb.py run REQ`)", at=now))
    if lock == "alive" and last:
        idle = (now - last[0]).total_seconds() / 60
        cap, why = idle_min, "idle"
        if open_sess:
            role_caps = [(session_cap(r_, lim), r_) for (_, r_) in open_sess]
            cap, role = max(role_caps)
            why = f"LLM session of {role}"
        elif CHECK_HINT_RE.match(last[1]):
            cap, why = int(lim.get("check_stall_min", 90)), "harness check / scripted step"
        for team in (heartbeat or {}).get("teams") or []:
            w = str(team.get("what", ""))
            mm = re.match(r"([\w-]+) session", w)
            if mm:
                c_ = session_cap(mm.group(1), lim)
            elif w.startswith("script") or "check" in w:
                c_ = int(lim.get("check_stall_min", 90))
            else:
                continue
            if c_ > cap:
                cap, why = c_, w[:80]
        if idle > cap:
            ev = [last[2]] + [o[1] for o in open_sess.values() if o[1] != last[2]][:3]
            hb_age = ""
            if heartbeat and heartbeat.get("at"):
                try:
                    hb_age = f"; heartbeat {int((now - parse_ts(heartbeat['at'])).total_seconds() / 60)} min old"
                except ValueError:
                    pass
            alerts.append(_alert("STALL", "critical" if idle > 3 * cap else "warning", "", ev,
                                 f"no event for {int(idle)} min (limit {cap} min while: {why}{hb_age}): look at the "
                                 "newest .phaseb/logs/*.out.json and `ps`; stop the hung session or restart Phase B",
                                 at=last[0], idle_min=int(idle)))
    pend = None
    if pending and pending.get("at"):
        try:
            pend = (parse_ts(str(pending["at"])), f"{pending['at']} HUMAN NODE {pending.get('node')} (state.yaml)")
        except ValueError:
            pend = None
    if pend is None and pending is None:
        pend = node
    parked = [("", pend)] if pend else []
    parked += [(p, q) for p, q in questions.items()]
    for pkg, (t, raw) in parked:
        if (now - t).total_seconds() / 3600 > parked_h:
            alerts.append(_alert("QUESTION-PARKED", "info", pkg, [raw],
                                 f"a question has waited {int((now - t).total_seconds() / 3600)} h: answer it on the "
                                 "board (or `phaseb.py decide`)", at=t, resolved=False))
    for a in alerts:
        a.setdefault("resolved", False)
        a["at"] = a["at"].isoformat()
    return alerts


# ───────────────────────────── workspaces, scan, alert

def lock_state(d):
    lk = Path(d) / "run.lock"
    if not lk.exists():
        return None
    # audit review #8: the factory's single lock check (pid alive AND a phaseb.py process); a recycled pid of another
    # program is a dead lock, not a running Phase B
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import nivi_paths
    return "alive" if nivi_paths.lock_alive(lk) else "dead"


def requests_dir():
    d = HOME / "requests"
    return d if d.is_dir() else Path.home() / "xverse-factory" / "requests"


def workspaces():
    """{REQ: workspace} from requests/*/state.yaml."""
    out = {}
    for f in sorted(requests_dir().glob("*/state.yaml")):
        try:
            ws = (yaml.safe_load(f.read_text()) or {}).get("workspace")
        except (OSError, yaml.YAMLError):
            continue
        if ws:
            out[f.parent.name] = Path(ws)
    return out


def _json(f):
    try:
        return json.loads(Path(f).read_text())
    except (OSError, ValueError):
        return None


def scan_ws(ws, req="", now=None, **kw):
    d = Path(ws) / ".phaseb"
    ev = d / "events.log"
    if not ev.exists():
        return []
    pending = None
    try:
        pending = (yaml.safe_load((d / "state.yaml").read_text()) or {}).get("pending") or False
    except (OSError, yaml.YAMLError):
        pass
    al = analyze(ev.read_text(errors="replace"), now=now, lock=lock_state(d), heartbeat=_json(d / "heartbeat.json"),
                 pending=pending, **kw)
    for a in al:
        a["request"] = req or Path(ws).name
    return al


def key(a):
    return f"{a['kind']}|{a['package']}|{a['evidence'][0][:25]}|{a['evidence'][-1][:25]}"


def notify(a):
    if shutil.which("notify-send"):
        try:
            subprocess.run(["notify-send", "-u", "critical" if a["severity"] == "critical" else "normal",
                            f"NIVI watchdog: {a['kind']} {a['request']}", f"{a['package']} {a['action']}"[:300]],
                           timeout=10, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            pass


def raise_alerts(ws, alerts, desktop=True):
    """Raise each new alert once: a `WATCHDOG2 <kind> …` line in events.log and a desktop notification."""
    d = Path(ws) / ".phaseb"
    sf = d / "watchdog.json"
    st = _json(sf) or {}
    seen = set(st.get("seen", []))
    new = [a for a in alerts if key(a) not in seen]
    stamp = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    if new:
        with (d / "events.log").open("a") as fh:
            for a in new:
                ev = " / ".join(e[:19] for e in a["evidence"])
                fh.write(f"{stamp} WATCHDOG2 {a['kind']} [{a['severity']}] {a['package'] or '-'}: {a['action']} "
                         f"(evidence {ev})\n")
        for a in new:
            if desktop:
                notify(a)
    st["seen"] = sorted(seen | {key(a) for a in new})[-500:]
    st["last_scan"] = stamp
    tmp = sf.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1))
    tmp.replace(sf)
    return new


def visible(alerts, now, since_h, show_all):
    if show_all:
        return alerts
    lim = now - dt.timedelta(hours=since_h)
    return [a for a in alerts if not a["resolved"] and parse_ts(a["at"]) >= lim or a["kind"] in ("STALL", "DEAD", "QUESTION-PARKED")]


def fmt(a):
    ev = "\n".join(f"    {e[:200]}" for e in a["evidence"])
    return (f"[{a['severity']}] {a['kind']} {a['request']} {a['package']}{' (resolved)' if a['resolved'] else ''}\n"
            f"  -> {a['action']}\n{ev}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("req", nargs="?")
    s.add_argument("--ws")
    s.add_argument("--json", action="store_true")
    s.add_argument("--alert", action="store_true", help="raise new alerts (events.log + notify-send)")
    s.add_argument("--all", action="store_true")
    s.add_argument("--now", help="evaluate at this ISO time (replay)")
    w = sub.add_parser("watch")
    w.add_argument("--interval", type=int, default=60)
    w.add_argument("--once", action="store_true")
    for p in (s, w):
        p.add_argument("--since-h", type=float, default=24.0)
        p.add_argument("--parked-h", type=float, default=4.0)
        p.add_argument("--idle-min", type=int, default=45)
    a = ap.parse_args(argv)
    kw = {"parked_h": a.parked_h, "idle_min": a.idle_min}
    if a.cmd == "scan":
        if a.ws:
            targets = {a.req or Path(a.ws).name: Path(a.ws)}
        elif a.req:
            ws = workspaces().get(a.req)
            if not ws:
                print(f"no workspace for {a.req} under {requests_dir()}", file=sys.stderr)
                return 2
            targets = {a.req: ws}
        else:
            ap.error("scan needs REQ or --ws")
        now = parse_ts(a.now) if a.now else dt.datetime.now(dt.timezone.utc)
        out = []
        for req, ws in targets.items():
            al = visible(scan_ws(ws, req, now=now, **kw), now, a.since_h, a.all)
            if a.alert:
                raise_alerts(ws, [x for x in al if not x["resolved"]])
            out += al
        if a.json:
            print(json.dumps(out, indent=1))
        else:
            print("\n".join(fmt(x) for x in out) or "watchdog: no alerts")
        return 1 if any(SEV_RANK[x["severity"]] >= 1 for x in out) else 0
    while True:
        now = dt.datetime.now(dt.timezone.utc)
        for req, ws in workspaces().items():
            d = ws / ".phaseb"
            ev = d / "events.log"
            if not ev.exists():
                continue
            recent = now.timestamp() - ev.stat().st_mtime < a.since_h * 3600
            if not (lock_state(d) or recent):
                continue
            new = raise_alerts(ws, visible(scan_ws(ws, req, now=now, **kw), now, a.since_h, False))
            for x in new:
                print(f"{now.isoformat(timespec='seconds')} {fmt(x)}", flush=True)
        if a.once:
            return 0
        time.sleep(a.interval)


if __name__ == "__main__":
    sys.exit(main())
