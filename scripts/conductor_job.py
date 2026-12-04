#!/usr/bin/env python3
"""NIVI conductor job on the board (P-005 item 9, REQ-002 2026-11-14: the PO saw a paused factory with no explanation
while the conductor diagnosed live runs and prepared CRs).

  conductor_job.py start REQ "<what>" [--next "<then>"]   board shows "Conductor: <what>" (keeper process alive)
  conductor_job.py step  REQ "<DONE|NOW|NEXT text>"        append a step (shown in order)
  conductor_job.py done  REQ                               remove the job (keeper stopped)

Writes `<ws>/.phaseb/conductor.json` {pid, start, what, steps, next, since} (read by nivi-board.py `conductor_job`, shown
only while that pid is still the keeper: cmdline `sleep 86400` and the recorded start time; never kills a reused pid)
and one CONDUCTOR line per call in events.log. The keeper is a detached `sleep` (max 24 h), so the job vanishes
by itself if it is never closed. No LLM.
"""
import argparse
import datetime as dt
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import yaml

HOME = Path(__file__).resolve().parents[1]


def ws_of(req):
    st = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text())
    return Path(st["workspace"]).expanduser()


def log(ws, text):
    with open(ws / ".phaseb" / "events.log", "a") as f:
        f.write(f"{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} CONDUCTOR {text}\n")


KEEPER = ["sleep", "86400"]
KEEPER_CMDLINE = b"sleep\x0086400\x00"


def start_ticks(pid):
    """The process start time (/proc/<pid>/stat field 22, clock ticks since boot) or None."""
    try:
        stat = Path(f"/proc/{int(pid)}/stat").read_text()
        return int(stat[stat.rindex(")") + 2:].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def keeper_alive(pid, start=None):
    """True only while `pid` is still OUR keeper: its cmdline is exactly `sleep 86400` and (when recorded) its start
    time matches. A pid reused by another process after the keeper ended is never taken for the job (and never
    signalled)."""
    try:
        if Path(f"/proc/{int(pid)}/cmdline").read_bytes() != KEEPER_CMDLINE:
            return False
    except (OSError, ValueError, TypeError):
        return False
    return start is None or start_ticks(pid) == int(start)


def alive(pid, start=None):
    return keeper_alive(pid, start)


def stop_keeper(j):
    if j.get("pid") and alive(j["pid"], j.get("start")):
        try:
            os.kill(int(j["pid"]), signal.SIGTERM)
        except ProcessLookupError:
            pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["start", "step", "done"])
    ap.add_argument("req")
    ap.add_argument("text", nargs="?", default="")
    ap.add_argument("--next", default="")
    a = ap.parse_args()
    ws = ws_of(a.req)
    f = ws / ".phaseb" / "conductor.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    j = json.loads(f.read_text()) if f.exists() else {}
    if a.cmd == "start":
        stop_keeper(j)
        keeper = subprocess.Popen(KEEPER, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  start_new_session=True)
        j = {"pid": keeper.pid, "start": start_ticks(keeper.pid), "since": time.time(), "what": a.text or "working", "steps": [], "next": a.next}
        log(ws, f"job started: {j['what']}")
    elif a.cmd == "step":
        if not j:
            sys.exit("no conductor job: start one first")
        j.setdefault("steps", []).append(a.text)
        if a.next:
            j["next"] = a.next
        log(ws, f"job step: {a.text}")
    else:
        stop_keeper(j)
        f.unlink(missing_ok=True)
        log(ws, f"job done: {j.get('what', '')}")
        print(f"{a.req}: conductor job closed")
        return
    f.write_text(json.dumps(j))
    print(f"{a.req}: conductor job '{j['what']}' ({len(j['steps'])} steps, keeper pid {j['pid']})")


if __name__ == "__main__":
    main()
